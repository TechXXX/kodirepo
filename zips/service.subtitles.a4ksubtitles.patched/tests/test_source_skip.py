"""a4k asks Fen for the next source only when no subtitle in the language can fit a Russian-only release."""
from __future__ import absolute_import

import json
import os
import unittest
from unittest import mock

from service_fakes import embedded, make_ctx, result, srt

from a4kSubtitles import background_sync
from a4kSubtitles.source_skip import SOURCE_SKIP_PROP, only_russian_embedded

RUSSIAN_TRACK = {'index': 0, 'language': 'rus', 'name': 'TrueSeer', 'isexternal': False}
ENGLISH_TRACK = {'index': 1, 'language': 'eng', 'name': 'English', 'isexternal': False}
A4K_FILE = {'index': 2, 'language': 'nld', 'name': 'selected.nld.srt (External)', 'isexternal': True}


def king_of_queens():
    with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'the_king_of_queens_s08e04_timing.json')) as handle:
        return json.load(handle)


class InlineThread(object):
    def __init__(self, target, name=''):
        self.target = target

    def start(self):
        self.target()


def by_language(ctx):
    search = ctx.api.search

    def filtered(params):
        return [item for item in search(params) if item.get('lang') == params.get('languages')]
    ctx.api.search = filtered
    return ctx


def write(ctx, name, starts):
    path = os.path.join(ctx.core.utils.temp_dir, name)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(srt(starts))
    return path


class SourceSkipTest(unittest.TestCase):
    def run_sync(self, results, tracks, subtitle_starts=None, files=None, manual=False):
        fixture = king_of_queens()
        ctx = by_language(make_ctx(settings={'use_ai': False}, files=files or {}, results=results))
        ctx.core.kodi.player_subtitles = list(tracks)
        # A subtitle for another cut: no shift, no per-section fit.
        starts = subtitle_starts or [start + 20000 for start in fixture['nordic_webdl_start_ms']]
        subfile = write(ctx, 'selected.nld.srt', starts)
        with mock.patch.object(background_sync.threading, 'Thread', InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=embedded(fixture['embedded_start_ms'])):
            background_sync.start_background_subtitle_sync(ctx, subfile, result('selected', 'Dutch'), manual=manual,
                                                           active_subfile=subfile if manual else None)
        return ctx, subfile

    def test_the_only_dutch_subtitle_that_cannot_fit_a_russian_only_release_asks_for_the_next_source(self):
        ctx, subfile = self.run_sync([result('selected', 'Dutch')], [RUSSIAN_TRACK, A4K_FILE])
        request = json.loads(ctx.core.kodi.get_property(SOURCE_SKIP_PROP))
        self.assertEqual(subfile, request['subtitle'])
        self.assertEqual(['rus'], request['embedded_subtitles'])
        self.assertTrue(request['playback_url'])
        self.assertIn('Background subtitle source skip asked', ctx.core.logger.text())

    def test_skip_when_the_other_dutch_subtitle_was_compared_and_rejected_too(self):
        # Miss Scarlet S04E04 (2026-12-19): a second Dutch file of the same cut, also rejected.
        fixture = king_of_queens()
        ctx, _ = self.run_sync([result('selected', 'Dutch'), result('other', 'Dutch')], [RUSSIAN_TRACK],
                               files={'other': srt([start + 25000 for start in fixture['nordic_webdl_start_ms']])})
        self.assertTrue(ctx.core.kodi.get_property(SOURCE_SKIP_PROP))
        self.assertIn('source skip asked: no subtitle in this language fits and the video has only Russian subtitles | others_compared=1',
                      ctx.core.logger.text())

    def test_no_skip_while_dutch_subtitles_were_left_out_of_the_comparison(self):
        fixture = king_of_queens()
        names = ['other%s' % number for number in range(4)]
        ctx, _ = self.run_sync([result('selected', 'Dutch')] + [result(name, 'Dutch') for name in names], [RUSSIAN_TRACK],
                               files=dict((name, srt([start + 25000 + 3000 * number for start in fixture['nordic_webdl_start_ms']]))
                                          for number, name in enumerate(names)))
        self.assertEqual('', ctx.core.kodi.get_property(SOURCE_SKIP_PROP))
        self.assertIn('source skip not asked: 1 of 4 other subtitle(s) in this language were not compared', ctx.core.logger.text())

    def test_no_skip_when_the_video_also_has_an_english_subtitle_track(self):
        ctx, _ = self.run_sync([result('selected', 'Dutch')], [RUSSIAN_TRACK, ENGLISH_TRACK])
        self.assertEqual('', ctx.core.kodi.get_property(SOURCE_SKIP_PROP))
        self.assertIn('embedded subtitle tracks are not only Russian | tracks=rus,eng', ctx.core.logger.text())

    def test_no_skip_when_the_video_has_no_subtitle_track_of_its_own(self):
        ctx, _ = self.run_sync([result('selected', 'Dutch')], [A4K_FILE])
        self.assertEqual('', ctx.core.kodi.get_property(SOURCE_SKIP_PROP))

    def test_no_skip_when_the_subtitle_fits(self):
        fixture = king_of_queens()
        ctx, _ = self.run_sync([result('selected', 'Dutch')], [RUSSIAN_TRACK],
                               subtitle_starts=[start - 2000 for start in fixture['embedded_start_ms']])
        self.assertEqual('', ctx.core.kodi.get_property(SOURCE_SKIP_PROP))
        self.assertNotIn('source skip', ctx.core.logger.text())

    def test_the_sync_button_never_asks_for_a_skip(self):
        ctx, _ = self.run_sync([result('selected', 'Dutch')], [RUSSIAN_TRACK], manual=True)
        self.assertEqual('', ctx.core.kodi.get_property(SOURCE_SKIP_PROP))

    def test_only_russian_means_at_least_one_track_and_all_russian(self):
        self.assertTrue(only_russian_embedded(['rus']))
        self.assertTrue(only_russian_embedded(['rus', 'ru']))
        self.assertFalse(only_russian_embedded([]))
        self.assertFalse(only_russian_embedded(['rus', 'ukr']))
        self.assertFalse(only_russian_embedded(['rus', '']))


if __name__ == '__main__':
    unittest.main()
