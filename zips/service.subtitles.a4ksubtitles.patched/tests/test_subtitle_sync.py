from __future__ import absolute_import

import json
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

HERE = os.path.dirname(__file__)
ADDON_ROOT = os.path.dirname(HERE)
if ADDON_ROOT not in sys.path:
    sys.path.insert(0, ADDON_ROOT)

os.environ.setdefault('A4KSUBTITLES_API_MODE', '{"kodi": true}')

from a4kSubtitles import subtitle_sync
from a4kSubtitles.subtitle_sync import _is_english, _is_sdh, _spread_cluster_positions, _tracks, find_best_offset, find_offset, retime_srt, subtitle_starts
from a4kSubtitles.timing_rules import (
    autosync_path as _autosync_path,
    best_embedded_match as _best_embedded_match,
    fallback_match_is_confirmed as _fallback_match_is_confirmed,
    fallback_match_rank as _fallback_match_rank,
    offset_to_apply as _offset_to_apply,
)
from a4kSubtitles.lib import kodi


class SubtitleSyncTest(unittest.TestCase):
    def test_low_index_sampling_spreads_across_the_whole_timeline(self):
        positions = list(range(120))
        sampled = _spread_cluster_positions(positions)
        self.assertLessEqual(len(sampled), 72)
        self.assertLess(min(sampled), 6)
        self.assertGreater(max(sampled), 114)
        self.assertTrue(any(54 <= value <= 66 for value in sampled))
        self.assertEqual(24, len(sampled[:24]))
        self.assertLess(min(sampled[:24]), 6)
        self.assertGreater(max(sampled[:24]), 114)

    def test_ten_indexed_starts_still_trigger_cluster_sampling(self):
        class Reader(object):
            def __init__(self, source, **_budget):
                pass

            def read(self, offset, length):
                return b'\x1aE\xdf\xa3'

        with patch.object(subtitle_sync, 'RangeReader', Reader), \
             patch.object(subtitle_sync, '_first', return_value=(0, 0, 0)), \
             patch.object(subtitle_sync, '_seek_positions', return_value={}), \
             patch.object(subtitle_sync, '_tracks', return_value=[{'number': 3, 'language': 'en', 'name': ''}]), \
             patch.object(subtitle_sync, '_cue_times', return_value=list(range(10))), \
             patch.object(subtitle_sync, '_cue_cluster_positions', return_value=[100, 200]), \
             patch.object(subtitle_sync, '_sample_cluster_times', return_value=list(range(10, 16))) as sample:
            candidates = subtitle_sync.embedded_cue_candidates('example.mkv')
        sample.assert_called_once()
        self.assertEqual(16, len(candidates[0]['starts']))

    def _sample(self, starts_per_read, positions=120):
        import time as _time

        class Reader(object):
            max_requests, requests, max_bytes, bytes_read = 500, 0, 10 ** 12, 0
            started_at = _time.time()
            deadline = started_at + 60

            def read(self, offset, length):
                self.requests += 1
                return offset

        reader = Reader()
        cue_positions = list(range(0, positions * 1000, 1000))
        with patch.object(subtitle_sync, '_cluster_times',
                          side_effect=lambda offset, _track, _scale: [offset * 10 + i for i in range(starts_per_read)]):
            starts = subtitle_sync._sample_cluster_times(reader, 0, cue_positions, 3, 1000000)
        return starts, reader.sample_stats

    def test_sampling_stops_once_the_timeline_is_covered_and_there_are_enough_starts(self):
        # Two starts per read: 30 starts after 15 reads, but all 24 windows are read first.
        starts, stats = self._sample(2)
        self.assertEqual('enough', stats['limit'])
        self.assertEqual(24, stats['attempted_clusters'])
        self.assertEqual(48, len(starts))
        self.assertGreater(stats['coverage_percent'], 90)
        # One start per read: stops at the 30th start, after the first pass.
        starts, stats = self._sample(1)
        self.assertEqual(('enough', 30, 30), (stats['limit'], stats['attempted_clusters'], len(starts)))

    def test_sampling_keeps_reading_while_starts_are_scarce(self):
        starts, stats = self._sample(0)
        self.assertEqual('positions', stats['limit'])
        self.assertEqual(72, stats['attempted_clusters'])
        self.assertEqual([], starts)

    def test_range_window_reads_subtitle_cues_from_multiple_clusters(self):
        def cluster(timecode):
            payload = (
                b'\xe7\x82' + bytes((timecode >> 8, timecode & 255)) +
                b'\xa3\x84\x83\x00\x00\x80'
            )
            return b'\x1f\x43\xb6\x75' + bytes((0x80 | len(payload),)) + payload

        window = cluster(1000) + cluster(2000)
        self.assertEqual([1000, 2000], subtitle_sync._cluster_times(window, 3, 1000000))

    def test_tracks_reads_languageietf_and_sdh_name(self):
        entry = (
            b'\xd7\x81\x03'  # TrackNumber = 3
            b'\x83\x81\x11'  # TrackType = subtitle
            b'\x86\x8bS_TEXT/UTF8'
            b'\x22\xb5\x9d\x82en'  # LanguageIETF
            b'\x53\x6e\x83SDH'  # Name
        )
        data = b'\x16\x54\xae\x6b\xa1\xae\x9f' + entry
        tracks = _tracks(data)
        self.assertEqual(1, len(tracks))
        self.assertEqual('en', tracks[0]['language'])
        self.assertEqual('SDH', tracks[0]['name'])

    def test_tracks_uses_matroska_english_default_when_language_is_absent(self):
        payload = b'\xd7\x81\x03\x83\x81\x11\x86\x8bS_TEXT/UTF8'
        entry = b'\xae' + bytes((0x80 | len(payload),)) + payload
        data = b'\x16\x54\xae\x6b' + bytes((0x80 | len(entry),)) + entry
        self.assertEqual('eng', _tracks(data)[0]['language'])

    @staticmethod
    def _track_table(*payloads):
        entries = b''
        for payload in payloads:
            entries += b'\xae' + bytes((0x80 | len(payload),)) + payload
        return b'\x16\x54\xae\x6b' + bytes((0x80 | len(entries),)) + entries

    def test_tracks_keeps_image_subtitles_and_marks_forced_tracks(self):
        data = self._track_table(
            b'\xd7\x81\x03\x83\x81\x11\x86\x8bS_TEXT/UTF8',
            b'\xd7\x81\x05\x83\x81\x11\x86\x8aS_HDMV/PGS',
            b'\xd7\x81\x06\x83\x81\x11\x86\x88S_VOBSUB\x55\xaa\x81\x01',
            b'\xd7\x81\x07\x83\x81\x11\x86\x8bS_HDMV/TEXTST',
            b'\xd7\x81\x01\x83\x81\x01\x86\x8fV_MPEG4/ISO/AVC',
        )
        tracks = _tracks(data)
        self.assertEqual([(3, 'text', False), (5, 'image', False), (6, 'image', True)],
                         [(track['number'], track['kind'], track['forced']) for track in tracks])

    def test_reference_tiers_prefer_english_text_then_english_image_then_other_languages(self):
        def track(number, kind, language, name='', forced=False):
            return {'number': number, 'kind': kind, 'language': language, 'name': name, 'forced': forced}
        english_text = track(3, 'text', 'eng')
        english_pgs = track(5, 'image', 'en')
        english_sdh_pgs = track(6, 'image', 'en', 'English (SDH)')
        commentary = track(7, 'image', 'en', 'Commentary')
        forced = track(8, 'image', 'eng', forced=True)
        others = [track(number, 'text', language) for number, language in
                  ((10, 'da'), (11, 'nl'), (12, 'fi'), (13, 'sv'))]
        spanish_pgs = track(20, 'image', 'spa')
        tiers = subtitle_sync._reference_track_tiers
        everything = [english_text, english_pgs, english_sdh_pgs, commentary, forced, spanish_pgs] + others
        self.assertEqual(
            [('english_text', [3]), ('english_image', [5, 6]), ('other_text', [10, 11, 12]), ('other_image', [20])],
            [(tier, [item['number'] for item in members]) for tier, members in tiers(everything)])
        # English text keeps its earlier behaviour: a forced or commentary text track still counts there.
        self.assertEqual('english_text', subtitle_sync._reference_tier(track(9, 'text', 'eng', 'Commentary')))

    def _candidates_with_index(self, tracks, index):
        class Reader(object):
            def __init__(self, source, **_budget):
                pass

            def read(self, offset, length):
                return b'\x1aE\xdf\xa3'

        with patch.object(subtitle_sync, 'RangeReader', Reader), \
             patch.object(subtitle_sync, '_first', return_value=(0, 0, 0)), \
             patch.object(subtitle_sync, '_seek_positions', return_value={}), \
             patch.object(subtitle_sync, '_tracks', return_value=tracks), \
             patch.object(subtitle_sync, '_cue_times', side_effect=lambda _data, number, _scale, _start: list(index.get(number, []))), \
             patch.object(subtitle_sync, '_cue_cluster_positions', return_value=[]), \
             patch.object(subtitle_sync, '_sample_cluster_times', return_value=[]):
            return subtitle_sync.embedded_cue_candidates('example.mkv')

    def test_pgs_track_is_the_reference_when_there_is_no_english_text_track(self):
        tracks = [{'number': 5, 'kind': 'image', 'language': 'eng', 'name': '', 'codec': 'S_HDMV/PGS'},
                  {'number': 6, 'kind': 'image', 'language': 'spa', 'name': '', 'codec': 'S_HDMV/PGS'}]
        candidates = self._candidates_with_index(tracks, {5: range(0, 40000, 1000), 6: range(0, 40000, 1000)})
        self.assertEqual([5], [candidate['track_number'] for candidate in candidates])
        self.assertEqual('english_image', candidates[0]['reference_tier'])
        self.assertEqual('S_HDMV/PGS', candidates[0]['codec'])

    def test_english_text_track_still_wins_over_richer_pgs(self):
        tracks = [{'number': 3, 'kind': 'text', 'language': 'eng', 'name': '', 'codec': 'S_TEXT/UTF8'},
                  {'number': 5, 'kind': 'image', 'language': 'eng', 'name': '', 'codec': 'S_HDMV/PGS'}]
        candidates = self._candidates_with_index(tracks, {3: range(0, 20000, 1000), 5: range(0, 80000, 1000)})
        self.assertEqual([(3, 'english_text')], [(c['track_number'], c['reference_tier']) for c in candidates])

    def test_too_short_english_text_track_falls_through_to_pgs(self):
        # For example an English "signs" text track next to the full Blu-ray PGS track.
        tracks = [{'number': 3, 'kind': 'text', 'language': 'eng', 'name': 'Signs', 'codec': 'S_TEXT/ASS'},
                  {'number': 5, 'kind': 'image', 'language': 'eng', 'name': '', 'codec': 'S_HDMV/PGS'}]
        candidates = self._candidates_with_index(tracks, {3: range(5), 5: range(0, 40000, 1000)})
        self.assertEqual([(5, 'english_image')], [(c['track_number'], c['reference_tier']) for c in candidates])
        # With nothing better, the short English text samples come back so the caller logs too little evidence.
        candidates = self._candidates_with_index(tracks, {3: range(5), 5: range(4)})
        self.assertEqual([(3, 'english_text')], [(c['track_number'], c['reference_tier']) for c in candidates])

    def test_other_language_track_is_the_last_resort_and_commentary_is_never_used(self):
        tracks = [{'number': 5, 'kind': 'image', 'language': 'eng', 'name': 'Commentary', 'codec': 'S_HDMV/PGS'},
                  {'number': 6, 'kind': 'image', 'language': 'spa', 'name': '', 'codec': 'S_HDMV/PGS'}]
        candidates = self._candidates_with_index(tracks, {5: range(0, 40000, 1000), 6: range(0, 40000, 1000)})
        self.assertEqual([(6, 'other_image')], [(c['track_number'], c['reference_tier']) for c in candidates])

    def test_lone_undefined_track_counts_as_english(self):
        # Person of Interest S04E02 (KiNGS WEB-DL) has one subtitle track with no language; Kodi shows it as UNK.
        lone = [{'number': 3, 'kind': 'text', 'language': 'und', 'name': '', 'codec': 'S_TEXT/UTF8'}]
        candidates = self._candidates_with_index(lone, {3: range(0, 40000, 1000)})
        self.assertEqual([(3, 'english_text')], [(c['track_number'], c['reference_tier']) for c in candidates])
        # Several undefined tracks stay in the other-language tier: one of them may not be English.
        several = lone + [{'number': 4, 'kind': 'text', 'language': 'und', 'name': '', 'codec': 'S_TEXT/UTF8'}]
        candidates = self._candidates_with_index(several, {3: range(0, 40000, 1000), 4: range(0, 40000, 1000)})
        self.assertEqual({'other_text'}, {c['reference_tier'] for c in candidates})
        # A lone undefined forced track is not assumed to be the full English track.
        forced = [dict(lone[0], forced=True)]
        self.assertEqual([], self._candidates_with_index(forced, {3: range(0, 40000, 1000)}))

    def test_the_mist_pgs_timing_confirms_the_ten_second_delay(self):
        # The Mist (2007) Grym Blu-ray: English PGS starts from the Cue index,
        # including the extra clear events, against the Dutch SRT that played
        # 10.5 s late. Numbers only; no video or subtitle text is stored.
        fixture_path = os.path.join(HERE, 'fixtures', 'the_mist_2007_pgs_timing.json')
        with open(fixture_path, 'r') as handle:
            fixture = json.load(handle)
        reference = [{'starts': fixture['embedded_start_ms'], 'track_number': 5, 'track_name': '', 'is_sdh': False}]
        result = _best_embedded_match(reference, fixture['external_start_ms'])
        self.assertEqual(fixture['expected_offset_ms'], result['offset_ms'])
        self.assertTrue(_fallback_match_is_confirmed(result))
        self.assertEqual(fixture['expected_offset_ms'], _offset_to_apply(result))
        self.assertGreater(result['matched_cues'], result['zero_offset_matches'] * 2)

    def test_subtitle_for_another_video_is_not_confirmed_by_chance_pairs(self):
        # Apt Pupil (1998) from a mislabeled TorBox file that holds another film.
        # The English SDH SRT pairs ~137 cues by chance at any offset; -10.1 s
        # reached 166 and was translated as if it fitted. It must not confirm.
        with open(os.path.join(HERE, 'fixtures', 'apt_pupil_1998_wrong_video_timing.json'), 'r') as handle:
            fixture = json.load(handle)
        result = _best_embedded_match(fixture['embedded_tracks'], fixture['external_start_ms'])
        self.assertIsNotNone(result)
        self.assertEqual(-10100, result['offset_ms'])
        self.assertLess(result['matched_cues'], result['chance_matches'] * 1.5)
        self.assertFalse(_fallback_match_is_confirmed(result))

    def test_real_alignment_stands_well_clear_of_chance(self):
        with open(os.path.join(HERE, 'fixtures', 'the_mist_2007_pgs_timing.json'), 'r') as handle:
            mist = json.load(handle)
        result = find_offset(mist['embedded_start_ms'], mist['external_start_ms'])
        self.assertGreater(result['matched_cues'], result['chance_matches'] * 2)
        self.assertTrue(_fallback_match_is_confirmed(result))
        self.assertFalse(_fallback_match_is_confirmed(dict(result, chance_matches=result['matched_cues'])))

    @staticmethod
    def _king_of_queens():
        with open(os.path.join(HERE, 'fixtures', 'the_king_of_queens_s08e04_timing.json'), 'r') as handle:
            return json.load(handle)

    def test_broadcast_subtitle_fits_in_sections_around_the_ad_breaks(self):
        # King of Queens S08E04: the FoV HDTV subtitle is 0 s off in the cold open,
        # 1.4 s after the first break and 3.0 s after the second. No single shift fits.
        fixture = self._king_of_queens()
        self.assertIsNone(find_offset(fixture['embedded_start_ms'], fixture['fov_hdtv_start_ms']))
        result = subtitle_sync.find_section_offsets(fixture['embedded_start_ms'], fixture['fov_hdtv_start_ms'])
        self.assertEqual(fixture['expected_section_offsets_ms'], [section['offset_ms'] for section in result['sections']])
        self.assertEqual([6, 115, 628], [section['start_ms'] // 1000 for section in result['sections']])
        self.assertGreaterEqual(result['matched_cues'], 0.75 * result['target_cues'])
        self.assertGreater(result['matched_cues'], result['one_shift_matches'] + 30)

    def test_section_fit_rejects_subtitles_for_another_edit_or_video(self):
        import random
        fixture = self._king_of_queens()
        with open(os.path.join(HERE, 'fixtures', 'the_mist_2007_pgs_timing.json'), 'r') as handle:
            mist = json.load(handle)
        english = fixture['embedded_start_ms']
        rng = random.Random(1)
        cases = {
            'NORDiC WEB-DL made for another edit': (english, fixture['nordic_webdl_start_ms']),
            'Dutch subtitle of another video': (english, [start for start in mist['external_start_ms'] if start < 1290000]),
            'random timeline': (english, sorted(rng.sample(range(0, 1290000), 300))),
            # One shift already fits The Mist; sections are only for subtitles that need several.
            'single offset': (mist['embedded_start_ms'], mist['external_start_ms']),
        }
        for label, (reference, target) in cases.items():
            with self.subTest(label):
                self.assertIsNone(subtitle_sync.find_section_offsets(reference, target))

    def test_srt_section_retime_shifts_each_cue_by_its_section(self):
        text = ('1\n00:00:10,000 --> 00:00:12,000\nA\n\n'
                '2\n00:02:00,000 --> 00:02:02,000\nB\n\n'
                '3\n00:11:00,000 --> 00:11:02,500\nC\n')
        sections = [{'start_ms': 10000, 'offset_ms': -100}, {'start_ms': 116000, 'offset_ms': 1400},
                    {'start_ms': 628000, 'offset_ms': 3000}]
        retimed = subtitle_sync.retime_srt_sections(text, sections)
        self.assertIn('00:00:09,900 --> 00:00:11,900\nA', retimed)
        self.assertIn('00:02:01,400 --> 00:02:03,400\nB', retimed)
        self.assertIn('00:11:03,000 --> 00:11:05,500\nC', retimed)

    def test_languageietf_wins_even_when_legacy_language_follows_it(self):
        payload = (
            b'\xd7\x81\x03\x83\x81\x11\x86\x8bS_TEXT/UTF8'
            b'\x22\xb5\x9d\x82en'
            b'\x22\xb5\x9c\x83ger'
        )
        entry = b'\xae' + bytes((0x80 | len(payload),)) + payload
        data = b'\x16\x54\xae\x6b' + bytes((0x80 | len(entry),)) + entry
        self.assertEqual('en', _tracks(data)[0]['language'])

    def test_undefined_language_can_use_explicit_english_track_name(self):
        self.assertTrue(_is_english({'language': 'und', 'name': 'English [CC]'}))
        self.assertTrue(_is_sdh({'name': 'English [CC]'}))
        self.assertTrue(_is_english({'language': 'und', 'name': 'ENG Forced'}))
        self.assertFalse(_is_english({'language': 'und', 'name': 'Englishman'}))
        self.assertFalse(_is_english({'language': 'dut', 'name': 'English [CC]'}))

    def test_best_offset_prefers_non_sdh_only_on_an_equal_match(self):
        target = [0, 2236, 6340, 8108, 15349, 18318, 20888, 23957, 25826, 28962, 32533, 35885]
        reference = [value + 8000 for value in target]
        result = find_best_offset([
            {'starts': reference, 'track_number': 4, 'track_name': 'English SDH', 'is_sdh': True},
            {'starts': reference, 'track_number': 3, 'track_name': 'English', 'is_sdh': False},
        ], target)
        self.assertIsNotNone(result)
        self.assertEqual(8000, result['offset_ms'])
        self.assertEqual(3, result['track_number'])

    def test_best_offset_keeps_a_materially_stronger_sdh_match(self):
        target = [0, 2236, 6340, 8108, 15349, 18318, 20888, 23957, 25826, 28962, 32533, 35885]
        result = find_best_offset([
            {'starts': [value + 8000 for value in target], 'track_number': 4, 'track_name': 'English SDH', 'is_sdh': True},
            {'starts': [value + 8000 for value in target[:7]], 'track_number': 3, 'track_name': 'English', 'is_sdh': False},
        ], target)
        self.assertIsNotNone(result)
        self.assertEqual(4, result['track_number'])

    def test_service_prefers_comparable_normal_english_over_sdh(self):
        target = [0, 2236, 6340, 8108, 15349, 18318, 20888, 23957, 25826, 28962, 32533, 35885]
        reference = [value + 8000 for value in target]
        tracks = [
            {'starts': reference, 'track_number': 4, 'track_name': 'English SDH', 'is_sdh': True},
            {'starts': reference[:-1], 'track_number': 3, 'track_name': 'English', 'is_sdh': False},
        ]
        self.assertEqual(3, _best_embedded_match(tracks, target)['track_number'])
        tracks[1]['starts'] = reference[:8]
        self.assertEqual(4, _best_embedded_match(tracks, target)['track_number'])

    def test_ordered_matcher_discards_split_cues_and_finds_the_shared_timeline(self):
        # The Dutch track has one extra cue between each matching event, and
        # each real partner is jittered by 200 ms. Exact-start voting splits
        # the evidence between 800 and 1200 ms; ordered matching keeps only
        # one-to-one neighbours and recovers the 1000 ms global delay.
        reference = [5000, 9200, 14200, 18000, 23500, 29000, 35000, 39700, 45000, 51000, 57200, 64000]
        target = []
        for index, value in enumerate(reference):
            target.append(value - 1000 + (200 if index % 2 else -200))
            if index < len(reference) - 1:
                # Extra translated-caption boundaries vary by sentence, so
                # they must not form a competing fixed-offset timeline.
                target.append(value + 100 + (index % 5) * 350)
        result = find_offset(reference, sorted(target))
        self.assertIsNotNone(result)
        self.assertEqual('ordered', result['method'])
        self.assertEqual(1000, result['offset_ms'])
        self.assertEqual(len(reference), result['matched_cues'])

    def test_californication_s04e05_timing_profile_detects_one_second_delay(self):
        # Derived from the local Californication S04E05 manual regression pair.
        # Numeric cue timing is sufficient: no episode video or subtitle text is
        # stored in the repository.
        fixture_path = os.path.join(HERE, 'fixtures', 'californication_s04e05_timing.json')
        with open(fixture_path, 'r') as handle:
            fixture = json.load(handle)
        result = find_offset(fixture['embedded_start_ms'], fixture['external_start_ms'])
        self.assertIsNotNone(result)
        self.assertEqual(fixture['expected_offset_ms'], result['offset_ms'])
        self.assertEqual(16, result['matched_cues'])

    def test_ambiguous_timeline_is_left_unchanged(self):
        reference = list(range(1000, 26000, 1000))
        target = list(range(500, 25500, 1000))
        self.assertIsNone(find_offset(reference, target))

    def test_sparse_embedded_samples_can_confirm_a_fixed_offset(self):
        # Representative timing samples from Californication S04E06.  A
        # front-loaded bounded Cluster scan finds these early English cues;
        # their Dutch counterparts consistently need an eight-second delay.
        reference = [8008, 10218, 13138, 15473, 17892, 23356, 24733, 28862, 33783]
        target = [0, 2236, 6340, 8108, 15349, 18318, 20888, 23957, 25826, 28962, 32533, 35885]
        result = find_offset(reference, target)
        self.assertIsNotNone(result)
        self.assertEqual(8000, result['offset_ms'])

    def test_fallback_replacement_requires_a_strong_timing_match(self):
        self.assertTrue(_fallback_match_is_confirmed({
            'matched_cues': 8,
            'mean_abs_residual_ms': 250,
        }))
        self.assertFalse(_fallback_match_is_confirmed({
            'matched_cues': 7,
            'mean_abs_residual_ms': 1,
        }))
        self.assertFalse(_fallback_match_is_confirmed({
            'matched_cues': 8,
            'mean_abs_residual_ms': 251,
        }))
        self.assertFalse(_fallback_match_is_confirmed({
            'matched_cues': 7,
            'mean_abs_residual_ms': 20,
            'offset_ms': -26700,
        }))
        self.assertFalse(_fallback_match_is_confirmed({
            'method': 'histogram',
            'matched_cues': 12,
            'median_residual_ms': 0,
        }))

    def test_equal_timing_fits_prefer_the_subtitle_needing_less_shift(self):
        nogrp = {'matched_cues': 22, 'mean_abs_residual_ms': 146, 'offset_ms': 200}
        immerse = {'matched_cues': 22, 'mean_abs_residual_ms': 146, 'offset_ms': 8500}
        self.assertGreater(_fallback_match_rank(nogrp), _fallback_match_rank(immerse))

    def test_small_offset_requires_material_gain_over_zero(self):
        # S01E01's dense timeline makes 300 ms win by a few pairs even though
        # the zero-offset residual is lower. NoGRP's sparse probe similarly
        # reports 200 ms while the full-file comparison puts it at zero.
        self.assertEqual(0, _offset_to_apply({
            'offset_ms': 300, 'matched_cues': 260, 'mean_abs_residual_ms': 197,
            'zero_offset_matches': 249, 'zero_offset_mean_abs_residual_ms': 193,
        }))
        self.assertEqual(0, _offset_to_apply({
            'offset_ms': 200, 'matched_cues': 22, 'mean_abs_residual_ms': 146,
            'zero_offset_matches': 18, 'zero_offset_mean_abs_residual_ms': 185,
        }))
        self.assertEqual(250, _offset_to_apply({
            'offset_ms': 250, 'matched_cues': 60, 'mean_abs_residual_ms': 40,
            'zero_offset_matches': 57, 'zero_offset_mean_abs_residual_ms': 240,
        }))

    def test_small_offset_is_picky_about_sample_size_and_gain(self):
        # Too few matched cues: a 300 ms nudge on 13 lines is noise.
        self.assertEqual(0, _offset_to_apply({
            'offset_ms': -300, 'matched_cues': 13, 'mean_abs_residual_ms': 30,
            'zero_offset_matches': 5, 'zero_offset_mean_abs_residual_ms': 290,
        }))
        # The residual gain must be at least half the shift (150 ms for 300 ms).
        self.assertEqual(0, _offset_to_apply({
            'offset_ms': 300, 'matched_cues': 400, 'mean_abs_residual_ms': 100,
            'zero_offset_matches': 390, 'zero_offset_mean_abs_residual_ms': 240,
        }))
        self.assertEqual(300, _offset_to_apply({
            'offset_ms': 300, 'matched_cues': 400, 'mean_abs_residual_ms': 80,
            'zero_offset_matches': 390, 'zero_offset_mean_abs_residual_ms': 240,
        }))
        # Gains that used to be enough (75 ms, or zero keeping 75% of matches) no longer are.
        self.assertEqual(0, _offset_to_apply({
            'offset_ms': 200, 'matched_cues': 300, 'mean_abs_residual_ms': 100,
            'zero_offset_matches': 225, 'zero_offset_mean_abs_residual_ms': 200,
        }))
        self.assertEqual(200, _offset_to_apply({
            'offset_ms': 200, 'matched_cues': 300, 'mean_abs_residual_ms': 100,
            'zero_offset_matches': 180, 'zero_offset_mean_abs_residual_ms': 120,
        }))
        # Outside the small band nothing changed.
        self.assertEqual(0, _offset_to_apply({'offset_ms': 100, 'matched_cues': 500}))
        self.assertEqual(400, _offset_to_apply({'offset_ms': 400, 'matched_cues': 10}))

    def test_srt_retime_preserves_body_and_moves_cues(self):
        source = '1\n00:00:07,133 --> 00:00:08,000\nTest line\n'
        shifted = retime_srt(source, 1000)
        self.assertEqual([8133], subtitle_starts(shifted))
        self.assertIn('Test line', shifted)

    def test_autosync_filename_spells_out_offset_direction(self):
        self.assertEqual('sub.autosync.minus600ms.srt', _autosync_path('sub.srt', -600))
        self.assertEqual('sub.autosync.plus600ms.srt', _autosync_path('sub.srt', 600))

    def test_auto_sync_defaults_on_and_migrates_existing_profiles_once(self):
        settings = ET.parse(os.path.join(ADDON_ROOT, 'resources', 'settings.xml'))
        setting = settings.find(".//setting[@id='general.auto_sync_subtitles']")
        self.assertEqual('true', setting.findtext('default'))
        kodi.set_setting('migration.auto_sync_subtitles_default_on_v1', '')
        kodi.set_setting('general', 'auto_sync_subtitles', 'false')
        self.assertTrue(kodi.migrate_auto_sync_subtitles_default_on())
        self.assertTrue(kodi.get_bool_setting('general', 'auto_sync_subtitles'))
        self.assertTrue(kodi.get_bool_setting('migration.auto_sync_subtitles_default_on_v1'))

        kodi.set_setting('general', 'auto_sync_subtitles', 'false')
        self.assertFalse(kodi.migrate_auto_sync_subtitles_default_on())
        self.assertFalse(kodi.get_bool_setting('general', 'auto_sync_subtitles'))


if __name__ == '__main__':
    unittest.main()
