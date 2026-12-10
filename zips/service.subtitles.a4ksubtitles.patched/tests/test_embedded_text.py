# -*- coding: utf-8 -*-
"""Embedded English text-track extraction from synthetic Matroska files."""
from __future__ import absolute_import

import os
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(__file__)
ADDON_ROOT = os.path.dirname(HERE)
if ADDON_ROOT not in sys.path:
    sys.path.insert(0, ADDON_ROOT)

from a4kSubtitles import embedded_text


def _size(length):
    # Always 8-byte sizes, like mkvmerge's Cluster headers (the longest case).
    return bytes([0x01]) + length.to_bytes(7, 'big')


def element(element_id, payload):
    return element_id + _size(len(payload)) + payload


def uint(element_id, value):
    return element(element_id, value.to_bytes(8, 'big'))


def text(element_id, value):
    return element(element_id, value.encode('utf-8'))


def block(track, relative_timecode, frame, group=False, duration=None):
    body = bytes([0x80 | track]) + relative_timecode.to_bytes(2, 'big', signed=True) + bytes([0x80 if not group else 0]) + frame
    if not group:
        return element(b'\xa3', body)
    payload = element(b'\xa1', body)
    if duration is not None:
        payload += uint(b'\x9b', duration)
    return element(b'\xa0', payload)


def track_entry(number, codec, language='eng', name='', sdh=False, encoding=None):
    payload = uint(b'\xd7', number) + uint(b'\x83', 17) + text(b'\x86', codec) + text(b'\x22\xb5\x9c', language)
    if name:
        payload += text(b'\x53\x6e', name)
    if sdh:
        payload += uint(b'\x55\xab', 1)
    if encoding == 'zlib':
        payload += element(b'\x6d\x80', element(b'\x62\x40', element(b'\x50\x34', uint(b'\x42\x54', 0))))
    elif encoding == 'strip':
        payload += element(b'\x6d\x80', element(b'\x62\x40', element(
            b'\x50\x34', uint(b'\x42\x54', 3) + element(b'\x42\x55', b'Line '))))
    return element(b'\xae', payload)


def build_mkv(tracks, lines, index_tracks=None, relative=True, cue_duration=True, filler=0):
    """Return Matroska bytes. `lines` maps a track number to [(start_ms, end_ms, frame bytes, group)]."""
    index_tracks = set(tracks_numbers(tracks) if index_tracks is None else index_tracks)
    info = element(b'\x15\x49\xa9\x66', uint(b'\x2a\xd7\xb1', 1000000))
    tracks_element = element(b'\x16\x54\xae\x6b', b''.join(entry for _number, entry in tracks))
    # A SeekHead points at the Cues, which come after the Clusters as in real files.
    seek_head_length = len(seek_head(0))
    body = b'\x00' * seek_head_length + info + tracks_element
    events = sorted((start, number, end, frame, group) for number, items in lines.items() for start, end, frame, group in items)
    cue_points = []
    for start, number, end, frame, group in events:
        cluster_position = len(body)
        padding = element(b'\xec', b'\x00' * filler) if filler else b''
        cluster_payload = element(b'\xe7', start.to_bytes(4, 'big')) + padding
        relative_position = len(cluster_payload)
        cluster_payload += block(number, 0, frame, group, (end - start) if group else None)
        body += element(b'\x1f\x43\xb6\x75', cluster_payload)
        if number in index_tracks:
            position = uint(b'\xf7', number) + element(b'\xf1', cluster_position.to_bytes(4, 'big'))
            if relative:
                position += element(b'\xf0', relative_position.to_bytes(4, 'big'))
            if cue_duration:
                position += element(b'\xb2', (end - start).to_bytes(4, 'big'))
            cue_points.append(element(b'\xbb', element(b'\xb3', start.to_bytes(4, 'big')) + element(b'\xb7', position)))
    cues_position = len(body)
    body += element(b'\x1c\x53\xbb\x6b', b''.join(cue_points))
    body = seek_head(cues_position) + body[seek_head_length:]
    ebml = element(b'\x1a\x45\xdf\xa3', text(b'\x42\x82', 'matroska'))
    return ebml + element(b'\x18\x53\x80\x67', body)


def seek_head(cues_position):
    seek = element(b'\x53\xab', b'\x1c\x53\xbb\x6b') + element(b'\x53\xac', cues_position.to_bytes(4, 'big'))
    return element(b'\x11\x4d\x9b\x74', element(b'\x4d\xbb', seek))


def tracks_numbers(tracks):
    return [number for number, _entry in tracks]


def utf8_lines(count, prefix='Line', step=2500):
    return [(1000 + index * step, 1000 + index * step + 1800, ('%s %d\nsecond row' % (prefix, index + 1)).encode('utf-8'), index % 2 == 0)
            for index in range(count)]


class EmbeddedTextTest(unittest.TestCase):
    def write(self, data):
        handle, path = tempfile.mkstemp(suffix='.mkv')
        with os.fdopen(handle, 'wb') as output:
            output.write(data)
        self.addCleanup(os.remove, path)
        return path

    def extract(self, data, prefer_sdh=False, should_stop=None):
        """Open the track and read every line, as the live translation would chunk by chunk."""
        track, details = embedded_text.open_english_track(self.write(data), prefer_sdh=prefer_sdh)
        if not track:
            return None, details
        lines = track.read_lines(range(len(track.entries)), should_stop=should_stop)
        details['lines_read'] = len(lines)
        return embedded_text.lines_to_srt(lines.values()), details

    def test_utf8_track_is_read_line_by_line_from_the_cue_index(self):
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: utf8_lines(120)}))
        self.assertEqual('ok', details['reason'])
        self.assertEqual(120, details['lines_read'])
        self.assertTrue(srt.startswith('1\n00:00:01,000 --> 00:00:02,800\nLine 1\nsecond row\n'))
        self.assertIn('120\n00:04:58,500 --> 00:05:00,300\nLine 120\nsecond row\n', srt)

    def test_block_duration_and_next_line_give_the_end_without_cue_duration(self):
        lines = utf8_lines(120)
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: lines}, cue_duration=False))
        self.assertEqual('ok', details['reason'])
        # Line 1 is a BlockGroup with BlockDuration; line 2 a SimpleBlock, ended at most 4 s later.
        self.assertIn('00:00:01,000 --> 00:00:02,800\nLine 1', srt)
        self.assertIn('00:00:03,500 --> 00:00:06,000\nLine 2', srt)

    def test_zlib_and_header_stripped_tracks_are_decoded(self):
        lines = [(start, end, zlib.compress(frame), group) for start, end, frame, group in utf8_lines(120)]
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8', encoding='zlib'))], {3: lines}))
        self.assertEqual('ok', details['reason'])
        self.assertIn('Line 7\nsecond row', srt)
        lines = [(start, end, frame[len(b'Line '):], group) for start, end, frame, group in utf8_lines(120)]
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8', encoding='strip'))], {3: lines}))
        self.assertIn('Line 7\nsecond row', srt)

    def test_ass_events_lose_their_fields_and_override_tags(self):
        lines = [(1000 + index * 2000, 2500 + index * 2000,
                  ('%d,0,Default,,0,0,0,,{\\i1}Hello{\\i0} %d\\Nthere' % (index, index)).encode('utf-8'), False)
                 for index in range(110)]
        lines.append((900000, 901000, b'999,0,Sign,,0,0,0,,{\\p1}m 0 0 l 10 10', False))
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/ASS'))], {3: lines}))
        self.assertEqual('ok', details['reason'])
        self.assertIn('00:00:03,000 --> 00:00:04,500\nHello 1\nthere\n', srt)
        self.assertNotIn('m 0 0', srt)

    def test_long_lines_are_read_again_in_full(self):
        lines = utf8_lines(120)
        lines[5] = (lines[5][0], lines[5][1], ('long ' * 2000).strip().encode('utf-8'), False)
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: lines}, filler=100000))
        self.assertEqual('ok', details['reason'])
        self.assertIn('long long', srt)

    def test_an_index_without_the_subtitle_lines_is_not_used(self):
        data = build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: utf8_lines(120)}, index_tracks=[])
        srt, details = self.extract(data)
        self.assertIsNone(srt)
        self.assertIn('Cue index does not list', details['reason'])
        data = build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: utf8_lines(120)}, relative=False)
        srt, details = self.extract(data)
        self.assertIsNone(srt)

    def test_image_and_other_language_tracks_are_never_extracted(self):
        data = build_mkv([(3, track_entry(3, 'S_HDMV/PGS')), (4, track_entry(4, 'S_TEXT/UTF8', language='dut'))],
                         {3: utf8_lines(120), 4: utf8_lines(120)})
        srt, details = self.extract(data)
        self.assertIsNone(srt)
        self.assertIn('no English text subtitle track', details['reason'])

    def test_normal_english_is_preferred_over_sdh_unless_sdh_is_preferred(self):
        tracks = [(3, track_entry(3, 'S_TEXT/UTF8', name='English SDH', sdh=True)), (4, track_entry(4, 'S_TEXT/UTF8'))]
        data = build_mkv(tracks, {3: utf8_lines(120, 'SDH'), 4: utf8_lines(120, 'Normal', step=2400)})
        srt, details = self.extract(data)
        self.assertEqual(4, details['track'])
        self.assertIn('Normal 1', srt)
        srt, details = self.extract(data, prefer_sdh=True)
        self.assertEqual(3, details['track'])
        self.assertIn('SDH 1', srt)

    def test_failed_reads_in_a_row_stop_all_reading(self):
        path = self.write(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: utf8_lines(120)}, filler=70000))
        track, _details = embedded_text.open_english_track(path)
        original = embedded_text.ParallelRangeReader.read
        calls = {'count': 0}

        def failing(reader, offset, length):
            calls['count'] += 1
            if calls['count'] > 10:
                reader._fail(IOError('timed out'))
                return b''
            return original(reader, offset, length)
        embedded_text.ParallelRangeReader.read = failing
        try:
            lines = track.read_lines(range(120), workers=1)
        finally:
            embedded_text.ParallelRangeReader.read = original
        self.assertEqual(10, len(lines))
        self.assertIn('4 failed reads in a row', track.blocked)
        self.assertEqual(14, calls['count'])
        self.assertEqual({}, track.read_lines(range(20, 30)))

    def test_a_refused_connection_blocks_at_once(self):
        reader = embedded_text.ParallelRangeReader('https://cdn.test/a.mkv')
        reader._fail(ConnectionRefusedError(61, 'Connection refused'))
        self.assertEqual('connection refused', reader.blocked)
        self.assertEqual(b'', reader.read(0, 10))

    def test_remote_requests_are_paced_over_all_workers(self):
        import time as _time
        reader = embedded_text.ParallelRangeReader('https://cdn.test/a.mkv', min_interval=0.05)
        started = _time.time()
        for _ in range(4):
            reader._pace()
        self.assertGreaterEqual(_time.time() - started, 0.14)

    def test_a_stop_reason_ends_the_reading(self):
        srt, details = self.extract(build_mkv([(3, track_entry(3, 'S_TEXT/UTF8'))], {3: utf8_lines(120)}),
                                    should_stop=lambda: 'playback stopped')
        self.assertEqual(0, details['lines_read'])

    def test_only_the_asked_lines_are_read_and_end_times_come_from_the_index(self):
        lines = utf8_lines(120)
        track, _details = embedded_text.open_english_track(self.write(build_mkv(
            [(3, track_entry(3, 'S_TEXT/UTF8'))], {3: lines}, cue_duration=False, filler=70000)))
        window = track.indices_between(60000, 70000)
        self.assertEqual([24, 25, 26, 27], window)
        read = track.read_lines(window)
        self.assertEqual([24, 25, 26, 27], sorted(read))
        self.assertLessEqual(track.reader.requests, 4 + 3)
        # Line 27 (index 26) is a BlockGroup with BlockDuration; line 26 a SimpleBlock ended by the next start.
        self.assertEqual((66000, 67800, 'Line 27\nsecond row'), read[26])
        self.assertEqual((63500, 66000, 'Line 26\nsecond row'), read[25])

    def test_kodi_header_suffix_is_split_from_the_url(self):
        url, headers = embedded_text._split_source('https://cdn.test/a.mkv?x=1|User-Agent=Kodi%2F21&Referer=https%3A%2F%2Fx')
        self.assertEqual('https://cdn.test/a.mkv?x=1', url)
        self.assertEqual({'User-Agent': 'Kodi/21', 'Referer': 'https://x'}, headers)


if __name__ == '__main__':
    unittest.main()
