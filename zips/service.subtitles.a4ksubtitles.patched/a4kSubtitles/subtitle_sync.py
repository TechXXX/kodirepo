# -*- coding: utf-8 -*-
"""Bounded, cue-only timing alignment for external text subtitles.

The embedded subtitle tracks that came with the video are the timing
reference: English text first, then English image (PGS/VobSub) tracks, then
other languages. The worker deliberately never extracts an embedded subtitle
track, text or image.  For
Matroska sources it reads the header, track table and Cue index through small
local or HTTP range reads, then compares start times only.  That makes it safe
to run after playback begins without making subtitle selection wait.
"""

from __future__ import absolute_import

import bisect
import os
import re
import time

try:
    from urllib.request import Request, urlopen
except ImportError:  # Kodi 19 Python 2 compatibility.
    from urllib2 import Request, urlopen


# The fallback mirrors Subtitle Cycler's broad, bounded sampling strategy:
# inspect small cluster windows across the entire timeline, but never extract
# the subtitle stream or fetch the full media file. Sampling plans at most 72
# reads of CLUSTER_READ_BYTES (about 290 MiB), so the byte cap sits just above
# that plan as a safety net; the time limit and the early stop (enough starts
# after the first pass) end sampling first. Ray Donovan S01E01 (4.7 GB 1080p)
# gave about one start per read at 1.8 MB/s while Kodi was buffering.
MAX_READ_BYTES = 300 * 1024 * 1024
MAX_REQUESTS = 80
MAX_READ_SECONDS = 60
INITIAL_READ_BYTES = 768 * 1024
INDEX_READ_BYTES = 2 * 1024 * 1024
CLUSTER_READ_BYTES = 4 * 1024 * 1024
# Cluster sampling (files whose Cue index lists too few subtitle starts) stops
# once every timeline window was read and this many starts were found. Ray
# Donovan S01E01 confirmed its Dutch SRT from 22 sampled starts; each 4 MiB
# read of 1080p video yields about one start.
SAMPLE_WINDOWS = 24
SAMPLE_ENOUGH_STARTS = 30
TEXT_CODECS = set((
    'S_TEXT/UTF8', 'S_TEXT/ASS', 'S_TEXT/SSA', 'S_TEXT/WEBVTT',
    'S_TEXT/USF', 'S_KATE',
))
# Image subtitles (Blu-ray PGS, DVD VobSub, DVB) carry the same start times in
# the Cue index and block headers. Only their timestamps are read, never the
# images. A PGS track also records when each caption is cleared; the ordered
# one-to-one matcher skips those extra starts like any unmatched embedded cue.
IMAGE_CODECS = set(('S_HDMV/PGS', 'S_VOBSUB', 'S_DVBSUB'))
# Timing references in order of preference. The first tier with a track that
# has enough starts is used; English text keeps its earlier behaviour exactly.
REFERENCE_TIERS = ('english_text', 'english_image', 'other_text', 'other_image')
MIN_REFERENCE_STARTS = 16
# Matroska language values that say nothing about the language; Kodi shows them as UNK.
UNDEFINED_LANGUAGES = ('und', '', 'unk', 'unknown')
MAX_OTHER_LANGUAGE_REFERENCES = 3
TIMING_LINE = re.compile(
    r'(?P<start>\d{2}:\d{2}:\d{2}[,.]\d{3})(?P<join>\s*-->\s*)(?P<end>\d{2}:\d{2}:\d{2}[,.]\d{3})'
)


class RangeReader(object):
    """A strict byte/request budget around local and direct HTTP reads."""

    def __init__(self, source, max_bytes=MAX_READ_BYTES, max_requests=MAX_REQUESTS,
                 max_seconds=MAX_READ_SECONDS):
        self.source = source or ''
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.bytes_read = 0
        self.requests = 0
        self.started_at = time.time()
        self.deadline = self.started_at + max_seconds
        self.cache = {}
        self.is_local = os.path.isfile(self.source)

    def read(self, offset, length):
        offset, length = max(0, int(offset)), max(0, int(length))
        if not length or self.requests >= self.max_requests or time.time() >= self.deadline:
            return b''
        remaining = self.max_bytes - self.bytes_read
        if remaining <= 0:
            return b''
        length = min(length, remaining)
        key = (offset, length)
        if key in self.cache:
            return self.cache[key]
        try:
            if self.is_local:
                with open(self.source, 'rb') as handle:
                    handle.seek(offset)
                    data = handle.read(length)
            elif self.source.startswith(('http://', 'https://')):
                request = Request(self.source, headers={'Range': 'bytes=%s-%s' % (offset, offset + length - 1)})
                response = urlopen(request, timeout=5)
                try:
                    data = response.read(length)
                finally:
                    response.close()
            else:
                return b''
        except Exception:
            return b''
        self.requests += 1
        self.bytes_read += len(data)
        self.cache[key] = data
        return data


def _vint(data, offset, keep_marker=False):
    if offset >= len(data):
        return None
    first = data[offset]
    if not isinstance(first, int):
        first = ord(first)
    mask, length = 0x80, 1
    while length <= 8 and not first & mask:
        mask >>= 1
        length += 1
    if length > 8 or offset + length > len(data):
        return None
    value = first if keep_marker else first & (mask - 1)
    for position in range(offset + 1, offset + length):
        byte = data[position]
        if not isinstance(byte, int):
            byte = ord(byte)
        value = (value << 8) | byte
    unknown = not keep_marker and value == (1 << (7 * length)) - 1
    return value, length, unknown


def _elements(data, start=0, end=None):
    end = len(data) if end is None else min(len(data), end)
    offset = start
    while offset < end:
        element_id = _vint(data, offset, keep_marker=True)
        if not element_id:
            return
        size = _vint(data, offset + element_id[1])
        if not size:
            return
        value, id_length, _ = element_id
        payload_size, size_length, unknown = size
        payload_start = offset + id_length + size_length
        payload_end = end if unknown else payload_start + payload_size
        if payload_end > end:
            # The initial range normally contains only the beginning of the
            # Segment.  Preserve that partial outer element so callers can
            # inspect its immediate header and seek table; never advance past
            # it because no following element is available in this buffer.
            yield value, payload_start, end, offset
            return
        yield value, payload_start, payload_end, offset
        offset = payload_end


def _first(data, element_id, start=0, end=None):
    for current_id, payload_start, payload_end, element_start in _elements(data, start, end):
        if current_id == element_id:
            return payload_start, payload_end, element_start
    return None


def _integer(data):
    value = 0
    for byte in data:
        if not isinstance(byte, int):
            byte = ord(byte)
        value = (value << 8) | byte
    return value


def _text(data):
    try:
        return data.decode('utf-8', 'replace').strip('\x00')
    except AttributeError:
        return data.strip('\x00')


def _children(data, element_id):
    found = _first(data, element_id)
    if not found:
        return []
    start, end, _ = found
    return list(_elements(data, start, end))


def _seek_positions(segment_data, seek_head):
    positions = {}
    found = _first(seek_head, 0x114D9B74, segment_data)
    if not found:
        return positions
    start, end, _ = found
    for element_id, entry_start, entry_end, _ in _elements(seek_head, start, end):
        if element_id != 0x4DBB:
            continue
        seek_id, seek_position = None, None
        for child_id, value_start, value_end, _ in _elements(seek_head, entry_start, entry_end):
            if child_id == 0x53AB:
                seek_id = _integer(seek_head[value_start:value_end])
            elif child_id == 0x53AC:
                seek_position = _integer(seek_head[value_start:value_end])
        if seek_id is not None and seek_position is not None:
            positions[seek_id] = segment_data + seek_position
    return positions


def _read_element(reader, offset):
    data = reader.read(offset, INDEX_READ_BYTES)
    if not data:
        return b''
    return data


def _tracks(data, start=0):
    found = _first(data, 0x1654AE6B, start)
    if not found:
        return []
    start, end, _ = found
    tracks = []
    for element_id, entry_start, entry_end, _ in _elements(data, start, end):
        if element_id != 0xAE:
            continue
        track = {
            'number': None,
            'type': None,
            'codec': '',
            # Matroska's omitted Language element defaults to English.
            'language': 'eng',
            'name': '',
            'hearing_impaired': False,
            'forced': False,
        }
        ietf_language = None
        for child_id, value_start, value_end, _ in _elements(data, entry_start, entry_end):
            value = data[value_start:value_end]
            if child_id == 0xD7:
                track['number'] = _integer(value)
            elif child_id == 0x83:
                track['type'] = _integer(value)
            elif child_id == 0x86:
                track['codec'] = _text(value)
            elif child_id == 0x22B59C:
                track['language'] = _text(value).lower() or 'und'
            elif child_id == 0x22B59D:
                # LanguageIETF is the current Matroska language element. It
                # takes precedence over legacy Language regardless of order.
                ietf_language = _text(value).lower() or 'und'
            elif child_id == 0x536E:
                track['name'] = _text(value)
            elif child_id == 0x55AB:
                track['hearing_impaired'] = bool(_integer(value))
            elif child_id == 0x55AA:
                track['forced'] = bool(_integer(value))
        if ietf_language is not None:
            track['language'] = ietf_language
        if track['number'] is None or track['type'] != 17:
            continue
        if track['codec'] in TEXT_CODECS:
            track['kind'] = 'text'
        elif track['codec'] in IMAGE_CODECS:
            track['kind'] = 'image'
        else:
            continue
        tracks.append(track)
    return tracks


def _timecode_scale(data, start=0):
    found = _first(data, 0x1549A966, start)
    if not found:
        return 1000000
    start, end, _ = found
    for element_id, value_start, value_end, _ in _elements(data, start, end):
        if element_id == 0x2AD7B1:
            return _integer(data[value_start:value_end]) or 1000000
    return 1000000


def _cue_times(data, track_number, scale, start=0):
    found = _first(data, 0x1C53BB6B, start)
    if not found:
        return []
    start, end, _ = found
    result = []
    for element_id, point_start, point_end, _ in _elements(data, start, end):
        if element_id != 0xBB:
            continue
        cue_time, cue_tracks = None, []
        for child_id, value_start, value_end, _ in _elements(data, point_start, point_end):
            if child_id == 0xB3:
                cue_time = _integer(data[value_start:value_end])
            elif child_id == 0xB7:
                for position_id, position_start, position_end, _ in _elements(data, value_start, value_end):
                    if position_id == 0xF7:
                        cue_tracks.append(_integer(data[position_start:position_end]))
        if cue_time is not None and track_number in cue_tracks:
            result.append(int(round(cue_time * scale / 1000000.0)))
    return sorted(set(result))


def _cue_cluster_positions(data, start=0):
    """Return the Cue-indexed Cluster offsets, regardless of Cue track."""
    found = _first(data, 0x1C53BB6B, start)
    if not found:
        return []
    result = []
    cues_start, cues_end, _ = found
    for element_id, point_start, point_end, _ in _elements(data, cues_start, cues_end):
        if element_id != 0xBB:
            continue
        for child_id, value_start, value_end, _ in _elements(data, point_start, point_end):
            if child_id != 0xB7:
                continue
            for position_id, position_start, position_end, _ in _elements(data, value_start, value_end):
                if position_id == 0xF1:
                    result.append(_integer(data[position_start:position_end]))
    return sorted(set(result))


def _block_time(block, cluster_timecode, track_number, scale):
    track = _vint(block, 0)
    if not track or track[2] or track[0] != track_number:
        return None
    timestamp_offset = track[1]
    if len(block) < timestamp_offset + 3:
        return None
    first, second = block[timestamp_offset:timestamp_offset + 2]
    if not isinstance(first, int):
        first = ord(first)
    if not isinstance(second, int):
        second = ord(second)
    relative = (first << 8) | second
    if relative >= 32768:
        relative -= 65536
    return int(round((cluster_timecode + relative) * scale / 1000000.0))


def _one_cluster_times(data, start, end, track_number, scale):
    cluster_timecode = 0
    blocks = []
    for element_id, value_start, value_end, _ in _elements(data, start, end):
        value = data[value_start:value_end]
        if element_id == 0xE7:
            cluster_timecode = _integer(value)
        elif element_id == 0xA3:
            blocks.append(value)
        elif element_id == 0xA0:
            for nested_id, nested_start, nested_end, _ in _elements(data, value_start, value_end):
                if nested_id == 0xA1:
                    blocks.append(data[nested_start:nested_end])
    result = []
    for block in blocks:
        timestamp = _block_time(block, cluster_timecode, track_number, scale)
        if timestamp is not None:
            result.append(timestamp)
    return result


def _cluster_times(data, track_number, scale):
    """Read subtitle starts from every Cluster in a bounded range window."""
    result = []
    for element_id, start, end, _ in _elements(data):
        if element_id == 0x1F43B675:
            result.extend(_one_cluster_times(data, start, end, track_number, scale))
    return sorted(set(result))


def _spread_cluster_positions(cue_positions, windows=24, per_window=3):
    """Visit every timeline window before revisiting its nearby clusters."""
    count = len(cue_positions)
    positions, seen, runs = [], set(), []
    if not count:
        return positions
    window_count = min(windows, count)
    for window in range(window_count):
        center = int((window + 0.5) * count / float(window_count))
        start = max(0, min(count - per_window, center - per_window // 2))
        runs.append(cue_positions[start:start + per_window])
    for neighbor in range(per_window):
        for run in runs:
            if neighbor >= len(run):
                continue
            position = run[neighbor]
            if position not in seen:
                positions.append(position)
                seen.add(position)
    return positions


def _sample_cluster_times(reader, segment_data, cue_positions, track_number, scale):
    # Some Matroska writers only index a handful of subtitle cues even though
    # the actual track is complete. Spread bounded range reads across 24
    # windows. A range may contain several Clusters, including unindexed ones;
    # read all of their block headers before moving to the next window.
    remaining_requests = max(0, reader.max_requests - reader.requests)
    positions = _spread_cluster_positions(cue_positions, windows=SAMPLE_WINDOWS)[:remaining_requests]
    # Every timeline window is visited once before any is revisited; after that
    # first pass, stop as soon as there are enough starts to judge the timing.
    first_pass = min(SAMPLE_WINDOWS, len(cue_positions))
    result = []
    attempted = nonempty = 0
    sampled_fractions = []
    enough = False
    for position in positions:
        if time.time() >= reader.deadline:
            break
        cluster = reader.read(segment_data + position, CLUSTER_READ_BYTES)
        starts = _cluster_times(cluster, track_number, scale)
        result.extend(starts)
        attempted += 1
        nonempty += bool(starts)
        sampled_fractions.append(position / float(cue_positions[-1]) if cue_positions[-1] else 0.0)
        if attempted >= first_pass and len(set(result)) >= SAMPLE_ENOUGH_STARTS:
            enough = True
            break
    reader.sample_stats = {
        'indexed_clusters': len(cue_positions),
        'planned_clusters': len(positions),
        'attempted_clusters': attempted,
        'cue_clusters': nonempty,
        'coverage_percent': int(round(100 * (max(sampled_fractions) - min(sampled_fractions)))) if sampled_fractions else 0,
        'requests': reader.requests,
        'bytes_mb': round(reader.bytes_read / 1048576.0, 1),
        'elapsed_seconds': round(time.time() - reader.started_at, 1),
        'limit': 'enough' if enough else 'time' if time.time() >= reader.deadline else 'requests' if reader.requests >= reader.max_requests else 'bytes' if reader.bytes_read >= reader.max_bytes else 'positions',
    }
    return sorted(set(result))


def _is_english(track):
    language = (track.get('language') or '').lower().replace('_', '-')
    if language in ('eng', 'en') or language.startswith('en-'):
        return True
    if language not in ('und', ''):
        return False
    # Some releases mark the language undefined but label the subtitle track
    # explicitly, for example "English [CC]". Never override a specified
    # non-English language with a free-form track name.
    return bool(re.match(r'^\s*(?:english|eng)\b', track.get('name') or '', re.I))


def _is_sdh(track):
    name = (track.get('name') or '').lower()
    return bool(track.get('hearing_impaired')) or any(
        token in name for token in ('sdh', 'hearing impaired', 'closed caption', 'closed-caption', 'cc')
    )


def _is_commentary_or_forced(track):
    name = (track.get('name') or '').lower()
    return bool(track.get('forced')) or 'commentary' in name or 'forced' in name


def _reference_tier(track, assume_english=False):
    """Return the REFERENCE_TIERS name for a track, or None when it is no timing reference.

    English text tracks are accepted exactly as before. The new image and
    other-language tiers skip commentary and forced tracks: their starts do not
    follow the film's dialogue.
    """
    english = assume_english or _is_english(track)
    if english and track.get('kind') == 'text':
        return 'english_text'
    if _is_commentary_or_forced(track):
        return None
    if english:
        return 'english_image'
    return 'other_text' if track.get('kind') == 'text' else 'other_image'


def _is_lone_undefined_track(tracks):
    """One subtitle track with no language (Kodi shows UNK) is almost always the English one."""
    if len(tracks) != 1:
        return False
    language = (tracks[0].get('language') or '').lower()
    return language in UNDEFINED_LANGUAGES and not _is_commentary_or_forced(tracks[0])


def _reference_track_tiers(tracks):
    """Group timing-reference tracks by tier in preference order."""
    grouped = []
    assume_english = _is_lone_undefined_track(tracks)
    for tier in REFERENCE_TIERS:
        members = [track for track in tracks if _reference_tier(track, assume_english) == tier]
        if tier.startswith('other_'):
            members = members[:MAX_OTHER_LANGUAGE_REFERENCES]
        if members:
            grouped.append((tier, members))
    return grouped


def read_matroska_header(reader):
    """Return (header, segment_data, seek_positions) for a Matroska file, or None.

    `segment_data` is the absolute offset of the Segment payload; every Seek
    and Cue position in the file is relative to it.
    """
    header = reader.read(0, INITIAL_READ_BYTES)
    if not header or header[:4] != b'\x1aE\xdf\xa3':
        return None
    segment = _first(header, 0x18538067)
    if not segment:
        return None
    segment_data, _, _ = segment
    return header, segment_data, _seek_positions(segment_data, header)


def read_top_level_element(reader, header, segment_data, positions, element_id):
    """Return (data, start) holding a top-level element such as Tracks or Cues.

    The header range is used when it already contains the element; otherwise
    the element is read at its Seek position.
    """
    if _first(header, element_id, segment_data) or positions.get(element_id) is None:
        return header, segment_data
    return _read_element(reader, positions[element_id]), 0


def embedded_cue_candidates(source, max_seconds=MAX_READ_SECONDS):
    """Return bounded timing samples for the video's best embedded subtitle tracks.

    English text tracks come first, then English image tracks (PGS/VobSub),
    then up to three other-language text and image tracks. The first tier
    with a track of at least MIN_REFERENCE_STARTS starts is returned; when no
    tier has that many, the first tier's (short) samples are returned so the
    caller logs insufficient evidence as before.

    Unsupported containers and incomplete/non-subtitle Cue indexes deliberately
    return no result. The caller can then leave the active subtitle alone
    rather than performing an expensive fallback extraction. A caller that is
    waiting on the result (for example before AI translation) can pass a
    shorter max_seconds.
    """
    reader = RangeReader(source, max_seconds=max_seconds)
    opened = read_matroska_header(reader)
    if not opened:
        return []
    header, segment_data, positions = opened
    tracks_data, tracks_start = read_top_level_element(reader, header, segment_data, positions, 0x1654AE6B)
    tracks = _tracks(tracks_data, tracks_start)
    if not tracks:
        return []
    cues_data, cues_start = read_top_level_element(reader, header, segment_data, positions, 0x1C53BB6B)
    scale = _timecode_scale(header, segment_data)
    first_tier_candidates = None
    for tier, tier_tracks in _reference_track_tiers(tracks):
        candidates = []
        for track in tier_tracks:
            starts = _cue_times(cues_data, track['number'], scale, cues_start)
            sample_stats = {}
            if len(starts) < MIN_REFERENCE_STARTS:
                # Most release files index video/audio in Cues but omit subtitles,
                # or record too few subtitle points to validate a replacement.
                # Add bounded samples from Cue-indexed clusters across the timeline;
                # only block headers are read, never subtitle text or media streams.
                starts = sorted(set(starts + _sample_cluster_times(
                    reader,
                    segment_data,
                    _cue_cluster_positions(cues_data, cues_start),
                    track['number'],
                    scale,
                )))
                sample_stats = getattr(reader, 'sample_stats', {})
            if starts:
                candidates.append({
                    'starts': starts,
                    'track_number': track['number'],
                    'track_name': track.get('name') or '',
                    'is_sdh': _is_sdh(track),
                    'sample_stats': sample_stats,
                    'reference_tier': tier,
                    'codec': track.get('codec') or '',
                    'language': track.get('language') or '',
                })
        if any(len(candidate['starts']) >= MIN_REFERENCE_STARTS for candidate in candidates):
            return candidates
        if first_tier_candidates is None:
            first_tier_candidates = candidates
    return first_tier_candidates or []


def embedded_cue_starts(source):
    """Return the richest embedded English text timing sample, for compatibility."""
    candidates = embedded_cue_candidates(source)
    if not candidates:
        return []
    # Legacy callers only accept one timeline. Preserve the former preference
    # for the richest cue set, but avoid SDH when cue counts are identical.
    selected = max(candidates, key=lambda candidate: (len(candidate['starts']), not candidate['is_sdh']))
    return selected['starts']


def subtitle_starts(text):
    """Parse external SRT cue start times without looking at subtitle text."""
    if isinstance(text, bytes):
        text = text.decode('utf-8-sig', 'replace')
    starts = []
    for hours, minutes, seconds, milliseconds in re.findall(r'(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->', text or ''):
        starts.append(((int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000) + int(milliseconds))
    return sorted(set(starts))


def _sample(values, limit=320):
    if len(values) <= limit:
        return values
    step = float(len(values) - 1) / float(limit - 1)
    return [values[int(round(index * step))] for index in range(limit)]


def _histogram_offset(reference_starts, target_starts, maximum_offset_ms=30000):
    """Legacy exact-start vote used when ordered matching is inconclusive."""
    reference_starts, target_starts = sorted(set(reference_starts)), sorted(set(target_starts))
    if len(reference_starts) < 6 or len(target_starts) < 12:
        return None
    bins = {}
    for reference in _sample(reference_starts):
        for target in _sample(target_starts):
            offset = reference - target
            if abs(offset) <= maximum_offset_ms:
                bucket = int(round(offset / 100.0)) * 100
                bins[bucket] = bins.get(bucket, 0) + 1
    if not bins:
        return None
    ranked = sorted(bins.items(), key=lambda item: item[1], reverse=True)
    offset, votes = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0
    # Cluster sampling can yield only a handful of subtitle blocks on a sparse
    # release.  Five matching events are sufficient only when the next offset
    # peak is clearly weaker; otherwise no timing is changed.
    if votes < 5 or votes < runner_up * 1.6 + 1:
        return None
    errors = []
    for target in target_starts:
        wanted = target + offset
        index = bisect.bisect_left(reference_starts, wanted)
        nearby = reference_starts[max(0, index - 1):index + 1]
        if not nearby:
            continue
        error = min(nearby, key=lambda value: abs(value - wanted)) - wanted
        if abs(error) <= 400:
            errors.append(error)
    minimum_matches = max(5, int(min(len(reference_starts), len(target_starts)) * 0.18))
    if len(errors) < minimum_matches:
        return None
    errors.sort()
    return {
        'offset_ms': offset,
        'votes': votes,
        'runner_up_votes': runner_up,
        'matched_cues': len(errors),
        'median_residual_ms': errors[len(errors) // 2],
        'method': 'histogram',
    }


def _ordered_match_errors(reference_starts, target_starts, offset_ms, tolerance_ms=400):
    """Pair nearby cue starts in order, using every cue at most once."""
    reference_index, target_index = 0, 0
    errors = []
    while reference_index < len(reference_starts) and target_index < len(target_starts):
        error = reference_starts[reference_index] - (target_starts[target_index] + offset_ms)
        if abs(error) <= tolerance_ms:
            errors.append(error)
            reference_index += 1
            target_index += 1
        elif error < 0:
            # This embedded cue has no Dutch counterpart near this offset.
            reference_index += 1
        else:
            # This Dutch cue is an extra/split cue with no nearby counterpart.
            target_index += 1
    return errors


def _median(values):
    if not values:
        return 0
    values = sorted(values)
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return int(round((values[middle - 1] + values[middle]) / 2.0))


def _ordered_offset(reference_starts, target_starts, maximum_offset_ms=30000):
    """Find a fixed offset from ordered cue pairs despite split/merged captions."""
    reference_starts, target_starts = sorted(set(reference_starts)), sorted(set(target_starts))
    if len(reference_starts) < 6 or len(target_starts) < 12:
        return None

    tolerance_ms = 400
    step_ms = 100
    minimum_matches = max(5, int(min(len(reference_starts), len(target_starts)) * 0.18))
    candidates = {}
    scan_counts = []
    for offset_ms in range(-maximum_offset_ms, maximum_offset_ms + 1, step_ms):
        errors = _ordered_match_errors(reference_starts, target_starts, offset_ms, tolerance_ms)
        scan_counts.append(len(errors))
        if len(errors) < minimum_matches:
            continue
        # Move the coarse scan result to the median observed timing error,
        # then score the resulting one-to-one pairing again.
        refined_offset = int(round((offset_ms + _median(errors)) / float(step_ms))) * step_ms
        refined_errors = _ordered_match_errors(reference_starts, target_starts, refined_offset, tolerance_ms)
        if len(refined_errors) < minimum_matches:
            continue
        result = {
            'offset_ms': refined_offset,
            'votes': len(refined_errors),
            'matched_cues': len(refined_errors),
            'median_residual_ms': _median(refined_errors),
            'mean_abs_residual_ms': int(round(sum(abs(error) for error in refined_errors) / float(len(refined_errors)))),
            'method': 'ordered',
        }
        current = candidates.get(refined_offset)
        if current is None or (
            result['matched_cues'], -result['mean_abs_residual_ms']
        ) > (
            current['matched_cues'], -current['mean_abs_residual_ms']
        ):
            candidates[refined_offset] = result

    if not candidates:
        return None

    ranked = sorted(
        candidates.values(),
        key=lambda result: (
            -result['matched_cues'],
            result['mean_abs_residual_ms'],
            abs(result['median_residual_ms']),
        ),
    )
    winner = ranked[0]
    # Nearby offsets are the same broad alignment peak. Only an alternative
    # beyond two matching tolerances can make the winner ambiguous.
    rivals = [
        result for result in ranked[1:]
        if abs(result['offset_ms'] - winner['offset_ms']) > tolerance_ms * 2
    ]
    runner_up = rivals[0] if rivals else None
    runner_up_votes = runner_up['matched_cues'] if runner_up else 0
    if runner_up and winner['matched_cues'] < runner_up_votes * 1.15 + 1:
        return None
    winner['runner_up_votes'] = runner_up_votes
    # Dense timelines pair many cues by coincidence at any offset: the median
    # over the whole scan is that chance level. A real alignment stands far
    # above it (`timing_rules.fallback_match_is_confirmed` checks how far).
    winner['chance_matches'] = _median(scan_counts)
    zero_errors = _ordered_match_errors(reference_starts, target_starts, 0, tolerance_ms)
    winner['zero_offset_matches'] = len(zero_errors)
    winner['zero_offset_mean_abs_residual_ms'] = (
        int(round(sum(abs(error) for error in zero_errors) / float(len(zero_errors))))
        if zero_errors else None
    )
    return winner


def find_offset(reference_starts, target_starts, maximum_offset_ms=30000):
    """Find an unambiguous fixed offset from ordered embedded/external cues."""
    return (
        _ordered_offset(reference_starts, target_starts, maximum_offset_ms)
        or _histogram_offset(reference_starts, target_starts, maximum_offset_ms)
    )


def find_best_offset(reference_candidates, target_starts, maximum_offset_ms=30000):
    """Find the strongest safe offset across English tracks.

    A non-SDH track wins only after matched-cue count, vote count and residual
    accuracy are equal. This keeps SDH as a valid reference when it is the
    only or materially stronger timing match.
    """
    matches = []
    for candidate in reference_candidates or []:
        result = find_offset(candidate.get('starts') or [], target_starts, maximum_offset_ms)
        if not result:
            continue
        result = dict(result)
        result['track_number'] = candidate.get('track_number')
        result['track_name'] = candidate.get('track_name') or ''
        result['is_sdh'] = bool(candidate.get('is_sdh'))
        matches.append(result)
    if not matches:
        return None
    return sorted(
        matches,
        key=lambda result: (
            -result['matched_cues'],
            -result['votes'],
            abs(result['median_residual_ms']),
            result['is_sdh'],
            result['track_number'] if result['track_number'] is not None else -1,
        ),
    )[0]


def _parse_timestamp(value):
    hours, minutes, seconds, milliseconds = re.match(r'(\d{2}):(\d{2}):(\d{2})[,.](\d{3})', value).groups()
    return ((int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000) + int(milliseconds)


def _format_timestamp(milliseconds):
    milliseconds = max(0, int(milliseconds))
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return '%02d:%02d:%02d,%03d' % (hours, minutes, seconds, milliseconds)


def retime_srt(text, offset_ms):
    """Shift all SRT timing rows and preserve the cue body verbatim."""
    def replace(match):
        return '%s%s%s' % (
            _format_timestamp(_parse_timestamp(match.group('start')) + offset_ms),
            match.group('join'),
            _format_timestamp(_parse_timestamp(match.group('end')) + offset_ms),
        )
    return TIMING_LINE.sub(replace, text)


def retime_srt_sections(text, sections):
    """Shift each SRT cue by the offset of the section its original start falls in.

    `sections` are dicts with `start_ms` (original timeline) and `offset_ms`, in time order.
    """
    starts = [section['start_ms'] for section in sections]

    def replace(match):
        start = _parse_timestamp(match.group('start'))
        index = max(0, bisect.bisect_right(starts, start) - 1)
        offset_ms = sections[index]['offset_ms']
        return '%s%s%s' % (
            _format_timestamp(start + offset_ms),
            match.group('join'),
            _format_timestamp(_parse_timestamp(match.group('end')) + offset_ms),
        )
    return TIMING_LINE.sub(replace, text)


# Last-resort, per-section timing (subtitles made for a broadcast whose ad breaks
# differ from this video). Only used after the selected subtitle and every
# downloaded alternative failed the fixed-offset check. Measured on King of
# Queens S08E04 (FoV HDTV subtitle on a PCOK WEBRip): 0 / +1.4 / +3.0 s.
SECTION_TOLERANCE_MS = 400
SECTION_BREAK_GAP_MS = 8000         # a pause this long can be an ad break or scene cut
SECTION_MIN_BLOCK_CUES = 6
SECTION_MAX_BLOCK_MS = 150000
SECTION_MIN_BLOCK_SPLIT_CUES = 12
SECTION_MAX_OFFSET_MS = 60000
SECTION_STEP_MS = 100
SECTION_SAME_STEPS = 2              # wobble of up to 200 ms inside one section
SECTION_MAX_SECTIONS = 4
SECTION_MIN_TOTAL_RATIO = 0.65      # the sections must explain this share of the subtitle's cues
SECTION_MIN_GAIN_OVER_ONE_SHIFT = 0.10
SECTION_MIN_RATIO = 0.55            # and each section this share of its own cues
SECTION_MIN_MATCHES = 8
SECTION_MAX_RESIDUAL_MS = 250
_SECTION_OFFSETS = list(range(-SECTION_MAX_OFFSET_MS, SECTION_MAX_OFFSET_MS + 1, SECTION_STEP_MS))


def _section_blocks(target):
    """Blocks of dialogue separated by pauses; a section can only change at a pause."""
    blocks, current = [], [target[0]]
    for previous, value in zip(target, target[1:]):
        if value - previous >= SECTION_BREAK_GAP_MS:
            blocks.append(current)
            current = []
        current.append(value)
    blocks.append(current)
    pieces = []
    for block in blocks:
        start, piece = block[0], []
        for value in block:
            if value - start >= SECTION_MAX_BLOCK_MS and len(piece) >= SECTION_MIN_BLOCK_SPLIT_CUES:
                pieces.append(piece)
                piece, start = [], value
            piece.append(value)
        pieces.append(piece)
    merged = []
    for piece in pieces:
        if merged and len(piece) < SECTION_MIN_BLOCK_CUES:
            merged[-1].extend(piece)
        else:
            merged.append(piece)
    if len(merged) > 1 and len(merged[0]) < SECTION_MIN_BLOCK_CUES:
        merged[1] = merged[0] + merged[1]
        merged.pop(0)
    return merged


def _section_emissions(reference, blocks):
    rows = []
    for block in blocks:
        lo = bisect.bisect_left(reference, block[0] - SECTION_MAX_OFFSET_MS - SECTION_TOLERANCE_MS)
        hi = bisect.bisect_right(reference, block[-1] + SECTION_MAX_OFFSET_MS + SECTION_TOLERANCE_MS)
        nearby = reference[lo:hi]
        raw = [len(_ordered_match_errors(nearby, block, offset, SECTION_TOLERANCE_MS)) for offset in _SECTION_OFFSETS]
        rows.append([max(raw[max(0, i - SECTION_SAME_STEPS):i + SECTION_SAME_STEPS + 1]) for i in range(len(raw))])
    return rows


def _best_section_path(emissions, sections):
    """Most matched cues with at most `sections` fixed offsets in time order: (total, offset per block)."""
    count = len(_SECTION_OFFSETS)
    negative = -10 ** 9
    score = [[negative] * count for _ in range(sections + 1)]
    score[1] = list(emissions[0])
    back = [None]
    for row in emissions[1:]:
        new = [[negative] * count for _ in range(sections + 1)]
        pointers = [[None] * count for _ in range(sections + 1)]
        for k in range(1, sections + 1):
            previous_best = None
            if k > 1:
                previous_row = score[k - 1]
                previous_best = max(range(count), key=lambda i: previous_row[i])
            for o in range(count):
                stay = score[k][o]
                change = score[k - 1][previous_best] if previous_best is not None else negative
                if stay >= change:
                    new[k][o], pointers[k][o] = stay + row[o], (k, o)
                else:
                    new[k][o], pointers[k][o] = change + row[o], (k - 1, previous_best)
        score = new
        back.append(pointers)
    k, o = max(((k, o) for k in range(1, sections + 1) for o in range(count)), key=lambda ko: score[ko[0]][ko[1]])
    total = score[k][o]
    path = [o]
    for index in range(len(emissions) - 1, 0, -1):
        k, o = back[index][k][o]
        path.append(o)
    path.reverse()
    return total, [_SECTION_OFFSETS[i] for i in path]


def _centred_section_offset(reference, cues, offset):
    """The path's offset can sit at the edge of a widened plateau (SECTION_SAME_STEPS), up to
    SECTION_TOLERANCE_MS + SECTION_SAME_STEPS * SECTION_STEP_MS away from where the cues match;
    pick the offset in that window with the most matches, then the smallest residual."""
    span = SECTION_TOLERANCE_MS + SECTION_SAME_STEPS * SECTION_STEP_MS
    best_key, best_offset = None, offset
    for candidate in range(offset - span, offset + span + 1, SECTION_STEP_MS):
        errors = _ordered_match_errors(reference, cues, candidate, SECTION_TOLERANCE_MS)
        key = (len(errors), -sum(abs(error) for error in errors), -abs(candidate - offset))
        if best_key is None or key > best_key:
            best_key, best_offset = key, candidate
    return best_offset


def _sections_from_path(reference, blocks, path, cue_count):
    groups = []
    for block, offset in zip(blocks, path):
        if groups and groups[-1]['offset_ms'] == offset:
            groups[-1]['cues'].extend(block)
        else:
            groups.append({'offset_ms': offset, 'cues': list(block)})
    sections, total = [], 0
    for group in groups:
        errors = _ordered_match_errors(reference, group['cues'], group['offset_ms'], SECTION_TOLERANCE_MS)
        if len(errors) < SECTION_MIN_MATCHES:
            # Only when the path's offset cannot confirm the section itself, so fits that
            # already worked (King of Queens S08E04) keep their exact offsets.
            group['offset_ms'] = _centred_section_offset(reference, group['cues'], group['offset_ms'])
            errors = _ordered_match_errors(reference, group['cues'], group['offset_ms'], SECTION_TOLERANCE_MS)
        if errors:
            group['offset_ms'] += int(round(_median(errors) / float(SECTION_STEP_MS))) * SECTION_STEP_MS
            errors = _ordered_match_errors(reference, group['cues'], group['offset_ms'], SECTION_TOLERANCE_MS)
        if not errors:
            return None
        residual = int(round(sum(abs(error) for error in errors) / float(len(errors))))
        if (len(errors) < SECTION_MIN_MATCHES or residual > SECTION_MAX_RESIDUAL_MS
                or len(errors) < SECTION_MIN_RATIO * len(group['cues'])):
            return None
        total += len(errors)
        sections.append({'start_ms': group['cues'][0], 'offset_ms': group['offset_ms'], 'cues': len(group['cues']),
                         'matched_cues': len(errors), 'mean_abs_residual_ms': residual})
    if total < SECTION_MIN_TOTAL_RATIO * cue_count or len(set(section['offset_ms'] for section in sections)) < 2:
        return None
    return sections, total


def find_section_offsets(reference_starts, target_starts):
    """Per-section offsets for a subtitle that fits this video in a few clean steps, else None.

    A section can only start after a pause in the subtitle (ad break or scene cut).
    The sections must explain far more cues than any single shift does, and every
    section must stand on its own; a subtitle for another edit or another video fails.
    """
    reference, target = sorted(set(reference_starts)), sorted(set(target_starts))
    if len(target) < SECTION_MIN_MATCHES * 2 or len(reference) < SECTION_MIN_MATCHES * 2:
        return None
    blocks = _section_blocks(target)
    if len(blocks) < 2:
        return None
    emissions = _section_emissions(reference, blocks)
    cue_count = float(len(target))
    paths = dict((sections, _best_section_path(emissions, sections)) for sections in range(1, SECTION_MAX_SECTIONS + 1))
    one_shift = paths[1][0]
    valid = [sections for sections in range(2, SECTION_MAX_SECTIONS + 1)
             if paths[sections][0] >= SECTION_MIN_TOTAL_RATIO * cue_count
             and paths[sections][0] - one_shift >= SECTION_MIN_GAIN_OVER_ONE_SHIFT * cue_count]
    if not valid:
        return None
    # Fewest sections that explain the subtitle; one more only when it explains clearly more cues.
    sections = valid[0]
    while sections + 1 in paths and paths[sections + 1][0] - paths[sections][0] >= SECTION_MIN_MATCHES:
        sections += 1
    for tried in range(sections, valid[0] - 1, -1):
        found = _sections_from_path(reference, blocks, paths[tried][1], cue_count)
        if found:
            section_list, total = found
            return {'sections': section_list, 'matched_cues': total, 'target_cues': len(target),
                    'one_shift_matches': one_shift, 'method': 'sections'}
    return None


def find_best_section_offsets(reference_candidates, target_starts):
    """The embedded track whose sections explain the subtitle best."""
    best = None
    for candidate in reference_candidates or []:
        result = find_section_offsets(candidate.get('starts') or [], target_starts)
        if result and (best is None or result['matched_cues'] > best['matched_cues']):
            best = dict(result, track_number=candidate.get('track_number'), track_name=candidate.get('track_name') or '')
    return best
