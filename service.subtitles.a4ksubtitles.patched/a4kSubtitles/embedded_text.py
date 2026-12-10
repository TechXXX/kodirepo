# -*- coding: utf-8 -*-
"""Pure-Python extraction of an embedded English text subtitle track.

Used as the source of a full-file AI translation: the video's own English
subtitles are timed to this exact file, so no timing check is needed.

Only Matroska files whose Cue index lists every subtitle block of the track
are handled. mkvmerge and FFmpeg both write such an index (CueTime,
CueClusterPosition, CueRelativePosition and CueDuration per subtitle). Each
subtitle block is then one small range read at a known offset, a few KiB per
line instead of the video data around it. Files whose index leaves the
subtitles out (older muxers such as mkv2rls) give no track. Image subtitles
(PGS, VobSub) would need OCR and are never read.

A remote line read is a seek in the video file: about 0.5 s on the TorBox CDN
(Miss Scarlet S02E01 BTN, 2026-12-09), and a burst of parallel reads got this
Mac refused by the CDN. So `EnglishTrack` reads only the lines it is asked
for (the caller asks for the minutes ahead of the playhead), over at most two
kept-alive connections, at most four requests a second, and stops for good
after repeated failures or a refused connection.

No binary such as ffmpeg is used: Android TV devices have none.
"""

from __future__ import absolute_import

import re
import threading
import time
import zlib

from a4kSubtitles.subtitle_sync import (
    _elements,
    _integer,
    _is_commentary_or_forced,
    _is_english,
    _is_lone_undefined_track,
    _is_sdh,
    _text,
    _vint,
    read_matroska_header,
    read_top_level_element,
    _timecode_scale,
)

try:
    from concurrent.futures import ThreadPoolExecutor
except ImportError:  # pragma: no cover - Kodi 19+ always has it
    ThreadPoolExecutor = None

try:
    from urllib.parse import unquote_plus, urlsplit
    from urllib.request import Request, urlopen
    import http.client as http_client
except ImportError:  # pragma: no cover - Python 2
    from urllib import unquote_plus
    from urlparse import urlsplit
    from urllib2 import Request, urlopen
    import httplib as http_client


EXTRACTABLE_CODECS = ('S_TEXT/UTF8', 'S_TEXT/ASS', 'S_TEXT/SSA', 'S_TEXT/WEBVTT')
# A Cue index with fewer subtitle entries than this does not list the whole
# track: Ray Donovan S01E01 indexes 12 of its English lines, Californication
# none. A complete episode track has several hundred.
MIN_INDEXED_CUES = 100
# One read per line: a subtitle block is rarely over 1 KiB. CueRelativePosition
# counts from the end of the Cluster header, which is 5 to 12 bytes long, so
# the read starts at Cluster + relative position and the block is looked for
# after each possible header length.
BLOCK_READ_BYTES = 4096
MAX_BLOCK_BYTES = 256 * 1024
CLUSTER_HEADER_LENGTHS = range(5, 13)
# Lines whose blocks lie this close together share one read.
COALESCE_GAP_BYTES = 64 * 1024
# CDN-friendly limits: connections, requests per second over all of them, and
# failures in a row after which the track is not read any more this playback.
READ_WORKERS = 2
MIN_REQUEST_INTERVAL = 0.25
MAX_CONSECUTIVE_FAILURES = 4
REQUEST_TIMEOUT = 8
INDEX_SECONDS = 20
DEFAULT_LINE_MS = 4000

ASS_OVERRIDE = re.compile(r'\{[^}]*\}')
ASS_DRAWING = re.compile(r'\{[^}]*\\p[1-9]')
WEBVTT_TAG = re.compile(r'</?(?:c|v|lang|ruby|rt)(?:[.\s][^>]*)?>')


def _content_encoding(data, start, end):
    """Return None (plain), ('zlib',), ('strip', prefix) or ('unsupported',) for a ContentEncodings element."""
    result = None
    for encoding_id, encoding_start, encoding_end, _ in _elements(data, start, end):
        if encoding_id != 0x6240:
            continue
        for child_id, child_start, child_end, _ in _elements(data, encoding_start, encoding_end):
            if child_id == 0x5035:
                return ('unsupported',)
            if child_id != 0x5034:
                continue
            algorithm, settings = 0, b''
            for value_id, value_start, value_end, _ in _elements(data, child_start, child_end):
                if value_id == 0x4254:
                    algorithm = _integer(data[value_start:value_end])
                elif value_id == 0x4255:
                    settings = bytes(data[value_start:value_end])
            if result is not None:
                return ('unsupported',)
            if algorithm == 0:
                result = ('zlib',)
            elif algorithm == 3:
                result = ('strip', settings)
            else:
                return ('unsupported',)
    return result


def text_tracks(data, start=0):
    """Text subtitle tracks of a Tracks element, with their compression."""
    found = None
    for element_id, payload_start, payload_end, _ in _elements(data, start):
        if element_id == 0x1654AE6B:
            found = (payload_start, payload_end)
            break
    if not found:
        return []
    tracks = []
    for element_id, entry_start, entry_end, _ in _elements(data, found[0], found[1]):
        if element_id != 0xAE:
            continue
        track = {
            'number': None, 'type': None, 'codec': '', 'language': 'eng', 'name': '',
            'hearing_impaired': False, 'forced': False, 'encoding': None,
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
                ietf_language = _text(value).lower() or 'und'
            elif child_id == 0x536E:
                track['name'] = _text(value)
            elif child_id == 0x55AB:
                track['hearing_impaired'] = bool(_integer(value))
            elif child_id == 0x55AA:
                track['forced'] = bool(_integer(value))
            elif child_id == 0x6D80:
                track['encoding'] = _content_encoding(data, value_start, value_end)
        if ietf_language is not None:
            track['language'] = ietf_language
        if track['number'] is None or track['type'] != 17:
            continue
        track['kind'] = 'text' if track['codec'].startswith(('S_TEXT/', 'S_KATE')) else 'image'
        tracks.append(track)
    return tracks


def english_text_track_order(tracks, prefer_sdh=False):
    """Extractable English text tracks, best first: normal before SDH (or the reverse with prefer_sdh)."""
    assume_english = _is_lone_undefined_track(tracks)
    usable = [
        track for track in tracks
        if track.get('codec') in EXTRACTABLE_CODECS
        and (assume_english or _is_english(track))
        and not _is_commentary_or_forced(track)
        and (track.get('encoding') or ('plain',))[0] != 'unsupported'
    ]
    return sorted(usable, key=lambda track: _is_sdh(track) != bool(prefer_sdh))


def cue_entries(data, track_number, scale, start=0):
    """Indexed blocks of one track: dicts with start_ms, duration_ms, cluster and relative positions."""
    found = None
    for element_id, payload_start, payload_end, _ in _elements(data, start):
        if element_id == 0x1C53BB6B:
            found = (payload_start, payload_end)
            break
    if not found:
        return []
    entries = {}
    for element_id, point_start, point_end, _ in _elements(data, found[0], found[1]):
        if element_id != 0xBB:
            continue
        cue_time = None
        positions = []
        for child_id, value_start, value_end, _ in _elements(data, point_start, point_end):
            if child_id == 0xB3:
                cue_time = _integer(data[value_start:value_end])
            elif child_id == 0xB7:
                position = {}
                for position_id, position_start, position_end, _ in _elements(data, value_start, value_end):
                    value = _integer(data[position_start:position_end])
                    if position_id == 0xF7:
                        position['track'] = value
                    elif position_id == 0xF1:
                        position['cluster'] = value
                    elif position_id == 0xF0:
                        position['relative'] = value
                    elif position_id == 0xB2:
                        position['duration'] = value
                positions.append(position)
        if cue_time is None:
            continue
        for position in positions:
            if position.get('track') != track_number or 'cluster' not in position:
                continue
            start_ms = int(round(cue_time * scale / 1000000.0))
            duration = position.get('duration')
            entries[(position['cluster'], position.get('relative'), start_ms)] = {
                'start_ms': start_ms,
                'duration_ms': int(round(duration * scale / 1000000.0)) if duration else None,
                'cluster': position['cluster'],
                'relative': position.get('relative'),
            }
    return sorted(entries.values(), key=lambda entry: (entry['start_ms'], entry['cluster']))


def _parse_block(data, track_number, scale):
    """Return (frame, duration_ms) for a SimpleBlock or BlockGroup at the start of `data`, or None.

    Returns 'short' when the element is longer than `data`.
    """
    element_id = _vint(data, 0, keep_marker=True)
    if not element_id or element_id[0] not in (0xA3, 0xA0):
        return None
    size = _vint(data, element_id[1])
    if not size or size[2] or size[0] > MAX_BLOCK_BYTES:
        return None
    payload_start = element_id[1] + size[1]
    payload_end = payload_start + size[0]
    if payload_end > len(data):
        return 'short', payload_end
    block, duration = None, None
    if element_id[0] == 0xA3:
        block = data[payload_start:payload_end]
    else:
        for child_id, child_start, child_end, _ in _elements(data, payload_start, payload_end):
            if child_id == 0xA1:
                block = data[child_start:child_end]
            elif child_id == 0x9B:
                duration = int(round(_integer(data[child_start:child_end]) * scale / 1000000.0))
    if block is None:
        return None
    track = _vint(block, 0)
    if not track or track[2] or track[0] != track_number or len(block) < track[1] + 3:
        return None
    flags = block[track[1] + 2]
    if not isinstance(flags, int):
        flags = ord(flags)
    if flags & 0x06:
        return None  # Laced subtitle blocks do not occur in practice.
    return bytes(block[track[1] + 3:]), duration


def find_block(data, track_number, scale):
    """Find the indexed block at the start of a read made at cluster + relative position.

    The read starts where the block would be if the Cluster header were 0
    bytes long; the header is 5 to 12 bytes, so each length is tried.
    Returns (frame, duration_ms), ('short', needed_length) or None.
    """
    short = None
    for header_length in CLUSTER_HEADER_LENGTHS:
        parsed = _parse_block(data[header_length:], track_number, scale)
        if parsed is None:
            continue
        if parsed[0] == 'short':
            short = short or ('short', header_length + parsed[1])
            continue
        return parsed
    return short


def decode_frame(frame, encoding):
    if not encoding:
        return frame
    if encoding[0] == 'zlib':
        return zlib.decompress(frame)
    if encoding[0] == 'strip':
        return encoding[1] + frame
    raise ValueError('unsupported content encoding')


def frame_text(frame, codec):
    """Plain subtitle text of one block, with SRT-compatible <i>/<b> tags kept for UTF-8 tracks."""
    text = frame.decode('utf-8', 'replace').replace('\r\n', '\n').replace('\r', '\n').strip('\x00')
    if codec in ('S_TEXT/ASS', 'S_TEXT/SSA'):
        # ReadOrder, Layer, Style, Name, MarginL, MarginR, MarginV, Effect, Text
        parts = text.split(',', 8)
        if len(parts) < 9:
            return ''
        text = parts[8]
        if ASS_DRAWING.search(text):
            return ''
        text = ASS_OVERRIDE.sub('', text)
        text = text.replace('\\N', '\n').replace('\\n', '\n').replace('\\h', ' ')
    elif codec == 'S_TEXT/WEBVTT':
        text = WEBVTT_TAG.sub('', text)
    lines = [line.strip() for line in text.split('\n')]
    return '\n'.join(line for line in lines if line)


def _format_timestamp(milliseconds):
    milliseconds = max(0, int(milliseconds))
    hours, rest = divmod(milliseconds, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, rest = divmod(rest, 1000)
    return '%02d:%02d:%02d,%03d' % (hours, minutes, seconds, rest)


def lines_to_srt(lines):
    """SRT text for (start_ms, end_ms, text) lines, in start order."""
    lines = sorted(line for line in lines if line[2])
    blocks = []
    for index, (start_ms, end_ms, text) in enumerate(lines):
        if end_ms is None or end_ms <= start_ms:
            following = lines[index + 1][0] if index + 1 < len(lines) else None
            end_ms = start_ms + DEFAULT_LINE_MS
            if following is not None and following > start_ms:
                end_ms = min(end_ms, following)
        blocks.append('%d\n%s --> %s\n%s\n' % (
            len(blocks) + 1, _format_timestamp(start_ms), _format_timestamp(end_ms), text,
        ))
    return '\n'.join(blocks)


def _split_source(source):
    """Kodi's `url|Header=value&...` form: return (url, headers)."""
    url, _, header_text = (source or '').partition('|')
    headers = {}
    for pair in header_text.split('&') if header_text else []:
        name, _, value = pair.partition('=')
        if name:
            headers[unquote_plus(name)] = unquote_plus(value)
    return url, headers


class ParallelRangeReader(object):
    """Rate-capped range reads over one kept-alive HTTP connection per worker thread (or a local file).

    The first read follows redirects with urllib; later reads go straight to
    the final URL. A server that answers a range request with the whole file
    (status 200) is not read at all. After MAX_CONSECUTIVE_FAILURES failed
    reads in a row, or one refused connection, `blocked` is set and every later
    read returns nothing at once.
    """

    def __init__(self, source, deadline=None, min_interval=MIN_REQUEST_INTERVAL):
        self.url, self.headers = _split_source(source)
        self.deadline = deadline
        self.min_interval = min_interval
        self.local = threading.local()
        self.lock = threading.Lock()
        self.pace_lock = threading.Lock()
        self.next_request_at = 0.0
        self.requests = 0
        self.bytes_read = 0
        self.failures = 0
        self.consecutive_failures = 0
        self.blocked = ''
        self.final_url = None
        self.is_local = not self.url.startswith(('http://', 'https://'))

    def _count(self, data):
        with self.lock:
            self.requests += 1
            self.bytes_read += len(data)
            self.consecutive_failures = 0

    def _fail(self, exc):
        with self.lock:
            self.failures += 1
            self.consecutive_failures += 1
            if isinstance(exc, ConnectionRefusedError):
                self.blocked = 'connection refused'
            elif self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                self.blocked = '%s failed reads in a row (last: %s)' % (self.consecutive_failures, type(exc).__name__)

    def _pace(self):
        """Wait for this request's turn: at most one request per `min_interval` over all workers."""
        with self.pace_lock:
            now = time.time()
            wait = self.next_request_at - now
            self.next_request_at = max(now, self.next_request_at) + self.min_interval
        if wait > 0:
            time.sleep(wait)

    def _resolve(self):
        if self.final_url is not None:
            return self.final_url
        headers = dict(self.headers)
        headers['Range'] = 'bytes=0-0'
        response = urlopen(Request(self.url, headers=headers), timeout=REQUEST_TIMEOUT)
        try:
            response.read(1)
            final_url = response.geturl() or self.url
        finally:
            response.close()
        with self.lock:
            if self.final_url is None:
                self.final_url = final_url
        return self.final_url

    def _connection(self):
        connection = getattr(self.local, 'connection', None)
        if connection is None:
            parts = urlsplit(self._resolve())
            connection_class = http_client.HTTPSConnection if parts.scheme == 'https' else http_client.HTTPConnection
            connection = connection_class(parts.hostname, parts.port, timeout=REQUEST_TIMEOUT)
            self.local.connection = connection
            self.local.path = parts.path + ('?' + parts.query if parts.query else '')
        return connection

    def _drop_connection(self):
        connection = getattr(self.local, 'connection', None)
        self.local.connection = None
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass

    def read(self, offset, length):
        if self.blocked or length <= 0 or (self.deadline is not None and time.time() >= self.deadline):
            return b''
        if self.is_local:
            try:
                with open(self.url, 'rb') as handle:
                    handle.seek(offset)
                    data = handle.read(length)
            except Exception as exc:
                self._fail(exc)
                return b''
            self._count(data)
            return data
        self._pace()
        headers = dict(self.headers)
        headers['Range'] = 'bytes=%d-%d' % (offset, offset + length - 1)
        try:
            connection = self._connection()
            connection.request('GET', self.local.path, headers=headers)
            response = connection.getresponse()
            if response.status != 206:
                self._drop_connection()
                raise IOError('range request answered with status %s' % response.status)
            data = response.read()
        except Exception as exc:
            self._drop_connection()
            self._fail(exc)
            return b''
        self._count(data)
        return data

    def close(self):
        self._drop_connection()


def _read_groups(entries, segment_data):
    """Group indexed blocks whose reads lie close together into one read each."""
    located = sorted(
        (segment_data + entry['cluster'] + entry['relative'], entry) for entry in entries
    )
    groups = []
    for offset, entry in located:
        if groups and offset - groups[-1]['end'] <= COALESCE_GAP_BYTES:
            groups[-1]['entries'].append((offset, entry))
            groups[-1]['end'] = max(groups[-1]['end'], offset + BLOCK_READ_BYTES)
        else:
            groups.append({'start': offset, 'end': offset + BLOCK_READ_BYTES, 'entries': [(offset, entry)]})
    return sorted(groups, key=lambda group: group['entries'][0][1]['start_ms'])


class EnglishTrack(object):
    """An English text subtitle track whose lines the Cue index lists; reads lines on demand.

    `entries` are the indexed lines in time order (dicts with start_ms,
    duration_ms, cluster, relative). `read_lines(indices)` returns
    {index: (start_ms, end_ms, text)} for the lines it could read; an empty
    text means the block held none (an ASS drawing, for example).
    """

    def __init__(self, reader, track, entries, segment_data, scale, details):
        self.reader = reader
        self.track = track
        self.entries = entries
        self.segment_data = segment_data
        self.scale = scale
        self.details = details

    @property
    def blocked(self):
        return self.reader.blocked

    def end_ms(self, index, block_duration=None):
        entry = self.entries[index]
        duration = entry['duration_ms'] or block_duration
        if duration:
            return entry['start_ms'] + duration
        following = self.entries[index + 1]['start_ms'] if index + 1 < len(self.entries) else None
        end = entry['start_ms'] + DEFAULT_LINE_MS
        if following is not None and following > entry['start_ms']:
            end = min(end, following)
        return end

    def indices_between(self, start_ms, end_ms):
        return [index for index, entry in enumerate(self.entries) if start_ms <= entry['start_ms'] < end_ms]

    def _read_group(self, group):
        data = self.reader.read(group['start'], group['end'] - group['start'])
        lines = {}
        if not data:
            return lines
        number = self.track['number']
        for offset, entry in group['entries']:
            relative = offset - group['start']
            found = find_block(data[relative:relative + BLOCK_READ_BYTES + MAX_BLOCK_BYTES], number, self.scale)
            if found and found[0] == 'short':
                found = find_block(self.reader.read(offset, found[1]), number, self.scale)
                if found and found[0] == 'short':
                    found = None
            if not found:
                continue
            frame, block_duration = found
            try:
                text = frame_text(decode_frame(frame, self.track.get('encoding')), self.track['codec'])
            except Exception:
                continue
            index = entry['index']
            lines[index] = (entry['start_ms'], self.end_ms(index, block_duration), text)
        return lines

    def read_lines(self, indices, should_stop=None, workers=READ_WORKERS):
        """Read the given line indices, earliest first; stops early when `should_stop()` gives a reason."""
        wanted = [self.entries[index] for index in sorted(set(indices))]
        groups = _read_groups(wanted, self.segment_data)
        lines = {}
        if not groups:
            return lines
        worker_count = max(1, min(workers, len(groups)))

        def run(batch):
            found = {}
            try:
                for group in batch:
                    if self.reader.blocked or (should_stop is not None and should_stop()):
                        break
                    found.update(self._read_group(group))
            finally:
                self.reader.close()
            return found

        batches = [groups[index::worker_count] for index in range(worker_count)]
        if ThreadPoolExecutor is None or worker_count == 1:
            for batch in batches:
                lines.update(run(batch))
        else:
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                for found in executor.map(run, batches):
                    lines.update(found)
        return lines


def open_english_track(source, prefer_sdh=False, max_seconds=INDEX_SECONDS):
    """Return (EnglishTrack, details) for the video's English text subtitle track, or (None, details).

    Reads only the header, Tracks and Cues (two or three requests). `details`
    has a 'reason': 'ok', or why there is no usable track.
    """
    started = time.time()
    details = {'reason': '', 'seconds': 0.0}

    def done(reason, track=None):
        details['reason'] = reason
        details['seconds'] = round(time.time() - started, 1)
        return track, details

    reader = ParallelRangeReader(source)
    reader.deadline = started + max_seconds
    opened = read_matroska_header(reader)
    if not opened:
        return done(reader.blocked or 'not a Matroska file that can be range-read')
    header, segment_data, positions = opened
    tracks_data, tracks_start = read_top_level_element(reader, header, segment_data, positions, 0x1654AE6B)
    tracks = text_tracks(tracks_data, tracks_start)
    candidates = english_text_track_order(tracks, prefer_sdh)
    if not candidates:
        return done('no English text subtitle track (tracks: %s)' % (
            ', '.join('%s:%s:%s' % (t['number'], t['language'], t['codec']) for t in tracks) or 'none'))
    cues_data, cues_start = read_top_level_element(reader, header, segment_data, positions, 0x1C53BB6B)
    scale = _timecode_scale(header, segment_data)
    reader.close()
    for track in candidates:
        track_entries = cue_entries(cues_data, track['number'], scale, cues_start)
        located = [entry for entry in track_entries if entry['relative'] is not None]
        details.setdefault('indexed', []).append('%s:%s/%s' % (track['number'], len(located), len(track_entries)))
        if len(located) >= MIN_INDEXED_CUES:
            for index, entry in enumerate(located):
                entry['index'] = index
            details.update({
                'track': track['number'], 'codec': track['codec'], 'name': track.get('name') or '',
                'sdh': _is_sdh(track), 'indexed_lines': len(located),
            })
            reader.deadline = None
            return done('ok', EnglishTrack(reader, track, located, segment_data, scale, details))
    return done('the Cue index does not list the English subtitle lines (%s)' % ', '.join(details['indexed']))
