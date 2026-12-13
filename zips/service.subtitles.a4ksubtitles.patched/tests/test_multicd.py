"""OpenSubtitles movie disc ordering, joining and safe failure."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from service_fakes import make_core, srt, timeline
from a4kSubtitles import download, multicd, subtitle_sync


def movie(files, **changes):
    attributes = dict(
        feature_details={'feature_id': 123}, language='nl', ratings=0,
        hearing_impaired=False, release='Movie', fps=23.976,
        files=[dict(cd_number=cd, file_id=fid, file_name='movie.cd%d' % cd) for cd, fid in files],
    )
    attributes.update(changes)
    return {'attributes': attributes}


class TwoDiscTest(unittest.TestCase):
    def setUp(self):
        self.left = timeline(1)
        self.right = timeline(2)
        self.shift = self.left[-1] + 28421
        self.all_starts = self.left + [t + self.shift for t in self.right]

    def test_reset_with_silence_and_common_reference_delay(self):
        second = srt(self.right).replace('Line 1\n', 'Tweede\nregel!\n')
        text, shift, count = multicd.join_discs(
            srt(self.left), second, lambda: srt([t + 1350 for t in self.all_starts]))
        self.assertEqual(self.shift, shift)
        self.assertEqual(120, count)
        self.assertEqual(self.all_starts, subtitle_sync.subtitle_starts(text))
        self.assertIn('\n\n61\n', text)
        self.assertIn('Tweede\nregel!', text)
        self.assertIn(subtitle_sync._format_timestamp(self.all_starts[-1] + 1200), text)

    def test_continuous_cd2_does_not_spend_a_reference_download(self):
        text, shift, _ = multicd.join_discs(srt(self.left), srt(self.all_starts[60:]), self.fail)
        self.assertEqual(0, shift)
        self.assertEqual(self.all_starts, subtitle_sync.subtitle_starts(text))

    def test_matching_first_disc_alone_is_insufficient(self):
        with self.assertRaises(ValueError):
            multicd.join_discs(srt(self.left), srt(self.right), lambda: srt(self.left))

    def test_malformed_disc_is_not_partial_success(self):
        with self.assertRaises(ValueError):
            multicd.join_discs(srt(self.left), 'unavailable', self.fail)


class ProviderTest(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parents[1] / 'a4kSubtitles/services/opensubtitles.py'
        spec = importlib.util.spec_from_file_location('opensubtitles', path)
        self.provider = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.provider)
        self.provider.display_name = 'OpenSubtitles'
        self.core = core = make_core()
        for directory in (core.utils.temp_dir, core.utils.embedded_work_dir):
            self.addCleanup(core.shutil.rmtree, directory, ignore_errors=True)
        core.services = {'opensubtitles': self.provider}
        core.kodi.xbmc.ENGLISH_NAME = 'name'
        core.kodi.xbmc.ISO_639_1 = 'iso'
        core.kodi.xbmcvfs.mkdirs = lambda path: os.makedirs(path, exist_ok=True)
        core.kodi.get_bool_setting = lambda *args: False
        core.utils.default_encoding = 'utf-8'
        core.utils.slugify_filename = core.utils.strip_non_ascii_and_unprintable = str
        core.api_mode_enabled = True
        core.cache = SimpleNamespace(get_tokens_cache=lambda: {})
        core.hashlib = hashlib
        self.split = movie([(2, 22), (1, 11)], hd=True)

    def parse(self, *rows, tv=False):
        response = SimpleNamespace(text=json.dumps({'data': rows}))
        meta = SimpleNamespace(is_tvshow=tv)
        return self.provider.parse_search_response(self.core, 'opensubtitles', meta, response)

    def test_only_same_movie_language_and_fps_can_supply_reference(self):
        rows = self.parse(
            self.split, movie([(1, 33)]), movie([(1, 44)], download_count=23),
            movie([(1, 55)], language='en', download_count=100),
            movie([(1, 66)], fps=25, download_count=100),
            movie([(1, 77)], feature_details={'feature_id': 456}, download_count=100),
            movie([(1, 88)], machine_translated=True, download_count=100))
        args = rows[0]['action_args']
        self.assertEqual((11, 22, 44), (args['url'], args['cd2_id'], args['timing_file_id']))
        self.assertTrue(args['hd'])
        self.assertNotIn('cd2_id', rows[1]['action_args'])

    def test_ambiguous_cd_numbers_are_not_joined(self):
        for row in (movie([(1, 11), (1, 22)]), movie([(1, 11), (2, 11)])):
            self.assertNotIn('cd2_id', self.parse(row)[0]['action_args'])
        self.assertNotIn('cd2_id', self.parse(self.split, tv=True)[0]['action_args'])

    def test_playback_change_aborts_before_second_download(self):
        selected = self.parse(self.split)[0]

        def change_movie(core, path, request):
            Path(path).write_text(srt(timeline(1)))
            core.kodi.playing_file = 'another.mkv'

        with patch.object(download, '__download', side_effect=change_movie) as fetch:
            self.assertIsNone(download.download(self.core, selected, preserve_existing=True))
            self.assertEqual(fetch.call_count, 1)
            self.assertFalse(os.listdir(self.core.utils.temp_dir))

    def test_download_preserves_active_subtitle_and_publishes_only_joined_srt(self):
        selected = self.parse(self.split, movie([(1, 33)]))[0]
        active = Path(self.core.utils.temp_dir) / 'Movie.nld.srt'
        active.write_text('playing')
        left, right = timeline(1), timeline(2)
        joined = left + [t + left[-1] + 28000 for t in right]
        files = {11: srt(left), 22: srt(right), 33: srt(joined)}
        requested = []

        def fetch(core, path, request):
            fid = json.loads(request['data'])['file_id']
            requested.append(fid)
            Path(path).write_text(files[fid], encoding='utf-8')

        with patch.object(download, '__download', fetch), patch.object(download, '__copy_sub_local'):
            path = download.download(self.core, selected, preserve_existing=True)
            self.assertEqual([11, 22, 33], requested)
            self.assertEqual(joined, subtitle_sync.subtitle_starts(Path(path).read_text()))
            self.assertEqual({active, Path(path)}, set(active.parent.iterdir()))
            self.assertEqual('playing', active.read_text())
            del files[22]
            self.assertIsNone(download.download(self.core, selected, preserve_existing=True))
            self.assertEqual(joined, subtitle_sync.subtitle_starts(Path(path).read_text()))
