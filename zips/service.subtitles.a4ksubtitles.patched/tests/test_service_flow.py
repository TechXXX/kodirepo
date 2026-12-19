"""End-to-end paths through the split service modules, with a fake Kodi and fake translator."""
from __future__ import absolute_import

import json
import os
import types
import unittest
from unittest import mock

from service_fakes import embedded, make_ctx, result, srt, timeline

from a4kSubtitles import ai_source_timing, ai_translate, embedded_translate, subtitle_attach, viewer_choice
from a4kSubtitles.ai_translate import translate_and_attach_subfile, translate_next_chunk

PLAYING = timeline(seed=1)


_no_network = mock.patch.object(
    embedded_translate, 'open_english_track',
    return_value=(None, {'reason': 'not read in tests', 'seconds': 0.0}))


def setUpModule():
    # The fake playback URL is not reachable; tests that need a track patch this again.
    _no_network.start()


def tearDownModule():
    _no_network.stop()


class FakeTranslator(object):
    def __init__(self, stop_reason=None, error=None):
        self.calls = []
        self.stop_reason = stop_reason
        self.error = error

    def translate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        with open(kwargs['output_file'], 'w', encoding='utf-8') as handle:
            handle.write(srt(PLAYING))
        return self.stop_reason


def write(ctx, name, starts):
    path = os.path.join(ctx.core.utils.temp_dir, name)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(srt(starts))
    return path


class AiSourceTimingTest(unittest.TestCase):
    def check_result(self, ctx, subfile, reference):
        with mock.patch.object(ai_source_timing, 'embedded_cue_candidates', return_value=reference):
            return ai_source_timing.check_ai_source(ctx, subfile, result('selected'), 'English')

    def check(self, ctx, subfile, reference):
        checked = self.check_result(ctx, subfile, reference)
        return checked.path if checked else None

    def test_aligned_source_is_translated_as_is(self):
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', PLAYING)
        self.assertEqual(subfile, self.check(ctx, subfile, embedded(PLAYING)))
        self.assertIn('source matches embedded timing', ctx.core.logger.text())

    def test_shifted_source_is_reported_as_an_offset_without_writing_a_copy(self):
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', [start - 2000 for start in PLAYING])
        checked = self.check_result(ctx, subfile, embedded(PLAYING))
        self.assertEqual((subfile, 'offset', 2000), (checked.path, checked.kind, checked.offset_ms))
        self.assertEqual(['selected.eng.srt'], os.listdir(ctx.core.utils.temp_dir))

    def test_a_sampled_reference_still_finds_a_real_shift(self):
        # A file without a subtitle Cue index is sampled until about 30 starts (Elf: 31).
        # That is enough to find a shift of seconds; a 0.5 s one is ignored by offset_to_apply.
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', [start + 2500 for start in PLAYING])
        checked = self.check_result(ctx, subfile, embedded(PLAYING[:31]))
        self.assertEqual(('offset', -2500), (checked.kind, checked.offset_ms))

    def test_pgs_reference_retimes_the_source_and_is_named_in_the_log(self):
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', [start + 10500 for start in PLAYING])
        reference = embedded(PLAYING, track_number=5)
        reference[0].update({'reference_tier': 'english_image', 'codec': 'S_HDMV/PGS', 'language': 'eng'})
        checked = self.check_result(ctx, subfile, reference)
        self.assertEqual(('offset', -10500), (checked.kind, checked.offset_ms))
        self.assertIn('AI source timing reference | tier=english_image | tracks=5:eng:S_HDMV/PGS:60',
                      ctx.core.logger.text())

    def test_mismatched_source_is_replaced_by_a_matching_alternative(self):
        ctx = make_ctx(files={'other-episode': srt(timeline(seed=7)), 'right-release': srt(PLAYING)},
                       results=[result('selected'), result('other-episode'), result('right-release')])
        subfile = write(ctx, 'selected.eng.srt', timeline(seed=9))
        chosen = self.check(ctx, subfile, embedded(PLAYING))
        self.assertTrue(chosen.endswith('right-release.srt'), chosen)
        self.assertEqual(['other-episode', 'right-release'], ctx.api.downloads)
        self.assertFalse(os.path.exists(os.path.join(ctx.core.utils.temp_dir, 'other-episode.srt')))

    def test_no_match_anywhere_keeps_the_selected_subtitle(self):
        ctx = make_ctx(files={'other': srt(timeline(seed=7))}, results=[result('other')])
        subfile = write(ctx, 'selected.eng.srt', timeline(seed=9))
        self.assertEqual(subfile, self.check(ctx, subfile, embedded(PLAYING)))
        self.assertIn('translating the selected one anyway', ctx.core.logger.text())

    def test_the_probe_runs_with_the_full_sampling_budget(self):
        from a4kSubtitles import subtitle_sync
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', PLAYING)
        with mock.patch.object(ai_source_timing, 'embedded_cue_candidates', return_value=embedded(PLAYING)) as probe:
            ai_source_timing.check_ai_source(ctx, subfile, result('selected'), 'English')
        self.assertEqual(subtitle_sync.MAX_READ_SECONDS, probe.call_args.kwargs['max_seconds'])
        self.assertEqual(60, probe.call_args.kwargs['max_seconds'])

    def test_a_stepped_broadcast_source_is_reported_as_a_per_section_fit(self):
        import json
        with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'the_king_of_queens_s08e04_timing.json')) as handle:
            fixture = json.load(handle)
        ctx = make_ctx(files={'nordic': srt(fixture['nordic_webdl_start_ms'])},
                       results=[result('selected'), result('nordic')])
        subfile = write(ctx, 'selected.eng.srt', fixture['fov_hdtv_start_ms'])
        checked = self.check_result(ctx, subfile, embedded(fixture['embedded_start_ms']))
        self.assertEqual((subfile, 'sections', 3), (checked.path, checked.kind, len(checked.sections)))
        log = ctx.core.logger.text()
        self.assertIn('AI source timing: source fits per section | matched_cues=', log)
        self.assertIn('from 6s -100ms (21/23), from 115s +1400ms (99/124), from 628s +3000ms (122/164)', log)
        self.assertFalse(os.path.exists(os.path.join(ctx.core.utils.temp_dir, 'nordic.srt')))

    def test_a_fitting_alternative_is_used_before_sections_are_tried(self):
        ctx = make_ctx(files={'right-release': srt(PLAYING)}, results=[result('selected'), result('right-release')])
        subfile = write(ctx, 'selected.eng.srt', timeline(seed=9))
        chosen = self.check(ctx, subfile, embedded(PLAYING))
        self.assertTrue(chosen.endswith('right-release.srt'), chosen)
        self.assertNotIn('per-section', ctx.core.logger.text())

    def test_too_little_evidence_or_sync_off_keeps_the_subtitle(self):
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', timeline(seed=9))
        self.assertEqual(subfile, self.check(ctx, subfile, embedded(PLAYING[:5])))
        ctx.core.kodi.settings['auto_sync_subtitles'] = False
        self.assertEqual(subfile, self.check(ctx, subfile, embedded(PLAYING)))


def stepped_timelines(seed=11):
    """A reference timeline of three blocks split by 12 s pauses, and a subtitle for it that is
    0 / +1.4 / +3.0 s off per block, its last block the largest (so one shift alone confirms)."""
    import random
    rng = random.Random(seed)
    reference, subtitle, value = [], [], 5000
    for index, (count, offset) in enumerate(((20, 0), (25, 1400), (70, 3000))):
        if index:
            value += 12000
        for _ in range(count):
            value += rng.randint(1500, 6000)
            reference.append(value)
            subtitle.append(value + offset)
    return reference, subtitle


class SectionsBeatOneShiftTest(unittest.TestCase):
    """A stepped subtitle whose largest section confirms one shift is still fitted per section."""

    def test_ai_source_check_reports_sections(self):
        reference, subtitle = stepped_timelines()
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', subtitle)
        with mock.patch.object(ai_source_timing, 'embedded_cue_candidates', return_value=embedded(reference)):
            checked = ai_source_timing.check_ai_source(ctx, subfile, result('selected'), 'English')
        self.assertEqual(('sections', 3), (checked.kind, len(checked.sections)))
        self.assertEqual([0, -1400, -3000], [section['offset_ms'] for section in checked.sections])
        self.assertIn('AI source timing: per-section fit beats one shift | one_shift_matches=', ctx.core.logger.text())

    def test_background_sync_attaches_a_per_section_copy_and_keeps_the_original(self):
        from a4kSubtitles import background_sync

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target

            def start(self):
                self.target()
        reference, subtitle = stepped_timelines()
        ctx = make_ctx()
        subfile = write(ctx, 'selected.nld.srt', subtitle)
        ctx.core.kodi.attached.append(subfile)
        with mock.patch.object(background_sync.threading, 'Thread', InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=embedded(reference)):
            background_sync.start_background_subtitle_sync(ctx, subfile, result('selected', 'Dutch'))
        self.assertEqual(subfile, ctx.core.kodi.attached[0])
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('selected.nld.autosync.3sections.srt'), ctx.core.kodi.attached)
        self.assertEqual(['Subtitle timing corrected per section'], ctx.core.kodi.notifications)
        self.assertIn('Background subtitle sync: per-section fit beats one shift', ctx.core.logger.text())

    def test_a_clean_shift_is_not_turned_into_sections(self):
        ctx = make_ctx()
        subfile = write(ctx, 'selected.eng.srt', [start - 2000 for start in PLAYING])
        with mock.patch.object(ai_source_timing, 'embedded_cue_candidates', return_value=embedded(PLAYING)):
            checked = ai_source_timing.check_ai_source(ctx, subfile, result('selected'), 'English')
        self.assertEqual(('offset', 2000), (checked.kind, checked.offset_ms))


class HearingImpairedPreferenceTest(unittest.TestCase):
    """A normal alternative beats a hearing-impaired one when its evidence is nearly as strong."""

    def check(self, normal_starts):
        files = {'Show.S01E01.WEB-GRP.Hi': srt(PLAYING), 'Show.S01E01.WEB-GRP': srt(normal_starts)}
        ctx = make_ctx(files=files, results=[result('selected'), result('Show.S01E01.WEB-GRP.Hi'), result('Show.S01E01.WEB-GRP')])
        subfile = write(ctx, 'selected.eng.srt', timeline(seed=9))
        with mock.patch.object(ai_source_timing, 'embedded_cue_candidates', return_value=embedded(PLAYING)):
            return ctx, ai_source_timing.check_ai_source(ctx, subfile, result('selected'), 'English')

    def test_normal_subtitle_wins_when_nearly_as_strong(self):
        ctx, checked = self.check(PLAYING[:56])
        self.assertEqual('alternative', checked.kind)
        self.assertTrue(checked.path.endswith('Show.S01E01.WEB-GRP.srt'), checked.path)
        self.assertIn('preferring the normal subtitle over the hearing-impaired one', ctx.core.logger.text())

    def test_hearing_impaired_subtitle_stays_when_clearly_stronger(self):
        ctx, checked = self.check(PLAYING[:40])
        self.assertTrue(checked.path.endswith('Show.S01E01.WEB-GRP.Hi.srt'), checked.path)
        self.assertNotIn('preferring the normal subtitle', ctx.core.logger.text())


class BackgroundSectionFallbackTest(unittest.TestCase):
    """Per-section timing is the last resort, after every fixed-offset check failed."""

    @staticmethod
    def king_of_queens():
        with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'the_king_of_queens_s08e04_timing.json')) as handle:
            return json.load(handle)

    def run_sync(self, ctx, subfile, reference, selected):
        from a4kSubtitles import background_sync

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target

            def start(self):
                self.target()
        with mock.patch.object(background_sync.threading, 'Thread', InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=reference):
            background_sync.start_background_subtitle_sync(ctx, subfile, selected)

    def test_stepped_broadcast_subtitle_is_fitted_per_section_when_nothing_else_fits(self):
        fixture = self.king_of_queens()
        ctx = make_ctx(files={'nordic': srt(fixture['nordic_webdl_start_ms'])},
                       results=[result('selected', 'Dutch'), result('nordic', 'Dutch')])
        subfile = write(ctx, 'selected.nld.srt', fixture['fov_hdtv_start_ms'])
        self.run_sync(ctx, subfile, embedded(fixture['embedded_start_ms']), result('selected', 'Dutch'))
        log = ctx.core.logger.text()
        self.assertIn('Background subtitle fallback completed: all compared candidates rejected', log)
        self.assertIn('Background subtitle section fallback rejected candidate: no clean per-section fit | subtitle=nordic', log)
        self.assertIn('Background subtitle section fallback applied | subtitle=selected.nld.srt', log)
        self.assertIn('from 6s -100ms (21/23), from 115s +1400ms (99/124), from 628s +3000ms (122/164)', log)
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('selected.nld.autosync.3sections.srt'), ctx.core.kodi.attached)
        self.assertEqual(['Subtitle timing corrected per section'], ctx.core.kodi.notifications)

    def test_sections_are_not_tried_when_an_alternative_fits_with_one_shift(self):
        fixture = self.king_of_queens()
        english = fixture['embedded_start_ms']
        ctx = make_ctx(files={'webdl': srt([start - 2000 for start in english])},
                       results=[result('selected', 'Dutch'), result('webdl', 'Dutch')])
        subfile = write(ctx, 'selected.nld.srt', fixture['fov_hdtv_start_ms'])
        self.run_sync(ctx, subfile, embedded(english), result('selected', 'Dutch'))
        log = ctx.core.logger.text()
        self.assertIn('Background subtitle fallback applied', log)
        self.assertNotIn('section fallback', log)
        self.assertEqual(['Subtitle fallback matched timing'], ctx.core.kodi.notifications)

    def test_nothing_is_changed_when_no_subtitle_fits_per_section_either(self):
        fixture = self.king_of_queens()
        ctx = make_ctx(results=[result('selected', 'Dutch')])
        subfile = write(ctx, 'selected.nld.srt', fixture['nordic_webdl_start_ms'])
        self.run_sync(ctx, subfile, embedded(fixture['embedded_start_ms']), result('selected', 'Dutch'))
        self.assertIn('Background subtitle section fallback found no fit | candidates=1', ctx.core.logger.text())
        self.assertEqual([], ctx.core.kodi.attached)
        self.assertEqual([], ctx.core.kodi.notifications)


class BackgroundAiEnglishFallbackTest(unittest.TestCase):
    """When no subtitle in the selected language fits, not even per section, a timing-confirmed English one is AI-translated."""

    @staticmethod
    def king_of_queens():
        with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'the_king_of_queens_s08e04_timing.json')) as handle:
            return json.load(handle)

    @staticmethod
    def by_language(ctx):
        search = ctx.api.search

        def filtered(params):
            return [item for item in search(params) if item.get('lang') == params.get('languages')]
        ctx.api.search = filtered
        return ctx

    def run_sync(self, ctx, subfile, reference, selected):
        from a4kSubtitles import background_sync

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target

            def start(self):
                self.target()
        with mock.patch.object(background_sync.threading, 'Thread', InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=reference), \
                mock.patch.object(background_sync, 'translate_and_attach_subfile') as translate:
            background_sync.start_background_subtitle_sync(ctx, subfile, selected)
        return translate

    def test_timing_confirmed_english_subtitle_is_translated_when_no_dutch_fits(self):
        fixture = self.king_of_queens()
        english = fixture['embedded_start_ms']
        ctx = self.by_language(make_ctx(
            files={'nordic': srt(fixture['nordic_webdl_start_ms']), 'english-webrip': srt([start + 1500 for start in english]),
                   'english-other': srt(fixture['nordic_webdl_start_ms'])},
            results=[result('selected', 'Dutch'), result('nordic', 'Dutch'),
                     result('english-other', 'English'), result('english-webrip', 'English')]))
        subfile = write(ctx, 'selected.nld.srt', [start + 20000 for start in fixture['nordic_webdl_start_ms']])
        translate = self.run_sync(ctx, subfile, embedded(english), result('selected', 'Dutch'))
        log = ctx.core.logger.text()
        self.assertIn('Background subtitle section fallback found no fit', log)
        self.assertIn('Background subtitle AI fallback: no Dutch subtitle fits the video timing', log)
        translate.assert_called_once()
        args = translate.call_args[0]
        self.assertTrue(args[1].endswith('english-webrip.autosync.minus1500ms.srt'), args[1])
        self.assertEqual('Dutch', args[2])
        self.assertEqual(('background_english_full', True), args[7:9])

    def test_videos_own_english_track_is_translated_when_no_dutch_or_english_subtitle_fits(self):
        fixture = self.king_of_queens()
        ctx = self.by_language(make_ctx(
            files={'english-other': srt(fixture['nordic_webdl_start_ms'])},
            results=[result('selected', 'Dutch'), result('english-other', 'English')]))
        subfile = write(ctx, 'selected.nld.srt', [start + 20000 for start in fixture['nordic_webdl_start_ms']])
        from a4kSubtitles import background_sync
        with mock.patch.object(background_sync, 'translate_embedded_live', return_value=True) as live:
            translate = self.run_sync(ctx, subfile, embedded(fixture['embedded_start_ms']), result('selected', 'Dutch'))
        log = ctx.core.logger.text()
        self.assertIn("found no English subtitle that fits; trying the video's own English track", log)
        translate.assert_not_called()
        live.assert_called_once()
        self.assertEqual('Dutch', live.call_args[0][1])
        self.assertEqual('background_embedded_english_live', live.call_args[0][6])

    def test_original_is_kept_when_neither_a_subtitle_nor_the_embedded_track_fits(self):
        fixture = self.king_of_queens()
        ctx = self.by_language(make_ctx(results=[result('selected', 'Dutch')]))
        ctx.core.utils.gptsubtrans = EchoTranslator()
        subfile = write(ctx, 'selected.nld.srt', [start + 20000 for start in fixture['nordic_webdl_start_ms']])
        translate = self.run_sync(ctx, subfile, embedded(fixture['embedded_start_ms']), result('selected', 'Dutch'))
        log = ctx.core.logger.text()
        self.assertIn('Embedded English subtitle not usable: not read in tests', log)
        self.assertIn('Background subtitle AI fallback found no English subtitle that fits; keeping the original', log)
        translate.assert_not_called()

    def test_no_ai_translation_when_ai_is_off(self):
        fixture = self.king_of_queens()
        ctx = self.by_language(make_ctx(settings={'use_ai': False},
                                        files={'english-webrip': srt(fixture['embedded_start_ms'])},
                                        results=[result('selected', 'Dutch'), result('english-webrip', 'English')]))
        subfile = write(ctx, 'selected.nld.srt', fixture['nordic_webdl_start_ms'])
        translate = self.run_sync(ctx, subfile, embedded(fixture['embedded_start_ms']), result('selected', 'Dutch'))
        self.assertIn('Background subtitle AI fallback skipped: AI translation is off or has no API key', ctx.core.logger.text())
        translate.assert_not_called()

    def test_no_ai_translation_when_a_dutch_subtitle_fits_per_section(self):
        fixture = self.king_of_queens()
        ctx = self.by_language(make_ctx(files={'english-webrip': srt(fixture['embedded_start_ms'])},
                                        results=[result('selected', 'Dutch'), result('english-webrip', 'English')]))
        subfile = write(ctx, 'selected.nld.srt', fixture['fov_hdtv_start_ms'])
        translate = self.run_sync(ctx, subfile, embedded(fixture['embedded_start_ms']), result('selected', 'Dutch'))
        self.assertIn('Background subtitle section fallback applied', ctx.core.logger.text())
        self.assertNotIn('AI fallback', ctx.core.logger.text())
        translate.assert_not_called()


class TranslateTest(unittest.TestCase):
    def test_full_file_translation_attaches_and_marks_the_video_done(self):
        ctx = make_ctx()
        translator = FakeTranslator()
        ctx.core.utils.gptsubtrans = translator
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        self.assertTrue(translate_and_attach_subfile(
            ctx, subfile, 'Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna', 'test', 'downloaded_english_full', True))
        call = translator.calls[0]
        self.assertIsNone(call['begin_seconds'])
        self.assertEqual(120.0, call['priority_seconds'])
        self.assertIsNotNone(call['should_stop'])
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('Show.translated.nld.srt'))
        self.assertTrue(ctx.state.has_done_subs_check)
        self.assertFalse(ctx.state.ai_translation_active)
        self.assertEqual('downloaded_english_full', ctx.state.ai_translation_source)
        self.assertEqual(subfile, ctx.state.last_subfile)

    def test_stopped_translation_attaches_nothing(self):
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = FakeTranslator(stop_reason='playback stopped')
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        self.assertTrue(translate_and_attach_subfile(ctx, subfile, 'Dutch', 'OpenAI', 'k', 'm', 'test', '', True))
        self.assertEqual([], ctx.core.kodi.attached)
        self.assertFalse(ctx.state.has_done_subs_check)

    def test_stop_check_reports_playback_stopped(self):
        ctx = make_ctx()
        translator = FakeTranslator()
        ctx.core.utils.gptsubtrans = translator
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        translate_and_attach_subfile(ctx, subfile, 'Dutch', 'OpenAI', 'k', 'm', 'test', '', True)
        should_stop = translator.calls[0]['should_stop']
        self.assertIsNone(should_stop())
        ctx.core.kodi.playing_file = 'https://example.test/Another.Video.mkv'
        self.assertEqual('a different video is playing', should_stop())
        ctx.core.kodi.playing = False
        self.assertEqual('playback stopped', should_stop())

    def test_chunk_translation_gives_up_after_three_failures(self):
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = FakeTranslator(error=RuntimeError('network'))
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        self.assertTrue(translate_next_chunk(ctx, subfile, 'OpenAI', 'k', 'm'))
        self.assertTrue(translate_next_chunk(ctx, subfile, 'OpenAI', 'k', 'm'))
        self.assertFalse(translate_next_chunk(ctx, subfile, 'OpenAI', 'k', 'm'))
        self.assertEqual(3, ctx.state.ai_tries)


class StagedTranslator(object):
    """Writes the source file back as the translation in batches, calling the live-attach callback each time.

    `should_stop` is asked before every batch, as the real translator does.
    """

    def __init__(self, batches=3):
        self.batches = batches
        self.calls = []

    def translate(self, **kwargs):
        self.calls.append(kwargs)
        with open(kwargs['input_file'], encoding='utf-8') as handle:
            text = handle.read()
        for batch in range(1, self.batches + 1):
            reason = kwargs['should_stop']()
            if reason:
                return reason
            with open(kwargs['output_file'], 'w', encoding='utf-8') as handle:
                handle.write(text)
            kwargs['partial_callback'](kwargs['output_file'], batch, self.batches, 60.0 * batch)
        return None


def first_start(path):
    import re
    with open(path, encoding='utf-8') as handle:
        match = re.search(r'(\d+):(\d+):(\d+),(\d+) -->', handle.read())
    hours, minutes, seconds, millis = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


class TranslateFirstVerifyLaterTest(unittest.TestCase):
    """The translation starts at once; the source timing is verified beside it."""

    def run_translation(self, source_starts, reference, settings=None, files=None, results=None, translator=None):
        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        ctx = make_ctx(settings=settings, files=files, results=results)
        ctx.core.utils.gptsubtrans = translator or StagedTranslator()
        subfile = write(ctx, 'Show.eng.srt', source_starts)
        with mock.patch.object(ai_source_timing.threading, 'Thread', InlineThread), \
                mock.patch.object(ai_source_timing, 'embedded_cue_candidates', return_value=reference):
            translate_and_attach_subfile(
                ctx, subfile, 'Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna', 'test', 'downloaded_english_full', True,
                (result('Show.eng', 'English'), 'English'))
        return ctx

    def test_a_fixed_offset_shifts_the_live_translation_and_the_final_file(self):
        ctx = self.run_translation([start - 2000 for start in PLAYING], embedded(PLAYING))
        final = ctx.core.kodi.attached[-1]
        self.assertTrue(final.endswith('Show.translated.live.autosync.plus2000ms.nld.srt'), final)
        self.assertEqual(PLAYING[0], first_start(final))
        # The uncorrected translation stays attached and complete, so the viewer can switch back.
        uncorrected = os.path.join(ctx.core.utils.temp_dir, 'Show.translated.live.nld.srt')
        self.assertIn(uncorrected, ctx.core.kodi.attached)
        self.assertEqual(PLAYING[0] - 2000, first_start(uncorrected))
        self.assertEqual(('offset', 2000), ctx.state.ai_timing_fix)
        self.assertEqual(['Translated by gpt-6-luna', 'Subtitle timing corrected: +2000 ms'], ctx.core.kodi.notifications)
        self.assertIn('AI source timing: shifted the running translation | offset_ms=2000', ctx.core.logger.text())
        self.assertEqual(1, len(ctx.core.utils.gptsubtrans.calls))

    def test_an_aligned_source_is_left_alone(self):
        ctx = self.run_translation(PLAYING, embedded(PLAYING))
        self.assertIsNone(ctx.state.ai_timing_fix)
        self.assertEqual(PLAYING[0], first_start(ctx.core.kodi.attached[-1]))
        self.assertEqual(['Translated by gpt-6-luna'], ctx.core.kodi.notifications)
        self.assertIn('AI source timing: kept the running translation | kind=aligned', ctx.core.logger.text())

    def test_too_little_evidence_keeps_the_translation_as_is(self):
        ctx = self.run_translation([start - 2000 for start in PLAYING], embedded(PLAYING[:4]))
        self.assertIsNone(ctx.state.ai_timing_fix)
        self.assertEqual(PLAYING[0] - 2000, first_start(ctx.core.kodi.attached[-1]))
        self.assertIn('kept the running translation | kind=no_evidence', ctx.core.logger.text())

    def test_a_source_that_fits_nowhere_is_kept(self):
        ctx = self.run_translation(timeline(seed=99), embedded(PLAYING))
        self.assertEqual(1, len(ctx.core.utils.gptsubtrans.calls))
        self.assertIn('kept the running translation | kind=unmatched', ctx.core.logger.text())

    def test_the_videos_own_english_track_replaces_a_source_that_fits_nowhere(self):
        with mock.patch.object(ai_source_timing, 'embedded_track_available', return_value=True), \
                mock.patch.object(ai_translate, 'translate_embedded_live', return_value=True) as live:
            ctx = self.run_translation(timeline(seed=99), embedded(PLAYING))
        log = ctx.core.logger.text()
        self.assertIn("no downloaded subtitle matched; translating the video's own English track instead", log)
        live.assert_called_once()
        self.assertEqual(('Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna'), live.call_args[0][1:5])
        self.assertEqual('ai_replaced_by_embedded', live.call_args[0][6])
        # The downloaded source's translation stopped before its next batch; its live files are gone.
        self.assertEqual(1, len(ctx.core.utils.gptsubtrans.calls))
        self.assertFalse(os.path.exists(os.path.join(ctx.core.utils.temp_dir, 'Show.translated.live.nld.srt')))
        self.assertEqual(1, log.count('AI source timing probe'))

    def test_a_better_alternative_restarts_the_translation_from_it(self):
        ctx = self.run_translation(
            timeline(seed=9), embedded(PLAYING),
            files={'right-release': srt(PLAYING)}, results=[result('Show.eng'), result('right-release')])
        calls = ctx.core.utils.gptsubtrans.calls
        self.assertEqual(2, len(calls))
        self.assertTrue(calls[0]['input_file'].endswith('Show.eng.srt'))
        self.assertTrue(calls[1]['input_file'].endswith('right-release.srt'), calls[1]['input_file'])
        self.assertIn('restarting the translation from a better-timed source | file=', ctx.core.logger.text())
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('right-release.translated.live.nld.srt'), ctx.core.kodi.attached[-1])
        self.assertEqual(PLAYING[0], first_start(ctx.core.kodi.attached[-1]))
        self.assertEqual('', ctx.state.ai_source_replacement)
        # The replacement run is not verified again.
        self.assertEqual(1, ctx.core.logger.text().count('AI source timing probe'))

    def test_no_check_when_auto_sync_is_off(self):
        ctx = self.run_translation([start - 2000 for start in PLAYING], embedded(PLAYING), settings={'auto_sync_subtitles': False})
        self.assertIsNone(ctx.state.ai_timing_fix)
        self.assertIn('kept the running translation | kind=skipped', ctx.core.logger.text())

    def test_the_timing_confirmed_ai_fallback_is_not_checked_again(self):
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = StagedTranslator()
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        with mock.patch('a4kSubtitles.ai_translate.start_source_verification') as verify:
            translate_and_attach_subfile(ctx, subfile, 'Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna', 'test', 'background_english_full', True)
        verify.assert_not_called()

    def test_a_per_section_fit_of_the_source_retimes_the_translation_without_restarting(self):
        import json
        with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'the_king_of_queens_s08e04_timing.json')) as handle:
            fixture = json.load(handle)
        ctx = self.run_translation(fixture['fov_hdtv_start_ms'], embedded(fixture['embedded_start_ms']))
        self.assertEqual(1, len(ctx.core.utils.gptsubtrans.calls))
        self.assertEqual('sections', ctx.state.ai_timing_fix[0])
        self.assertEqual(['Translated by gpt-6-luna', 'Subtitle timing corrected per section'], ctx.core.kodi.notifications)
        self.assertIn('AI source timing: retimed the running translation per section', ctx.core.logger.text())
        # The first cue sits in the first section (-100 ms); the uncorrected translation stays.
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('Show.translated.live.autosync.3sections.nld.srt'))
        self.assertEqual(fixture['fov_hdtv_start_ms'][0] - 100, first_start(ctx.core.kodi.attached[-1]))
        self.assertEqual(fixture['fov_hdtv_start_ms'][0],
                         first_start(os.path.join(ctx.core.utils.temp_dir, 'Show.translated.live.nld.srt')))

    def test_a_better_source_found_during_the_last_batch_still_restarts(self):
        ctx = self.run_translation(
            timeline(seed=9), embedded(PLAYING), translator=StagedTranslator(batches=1),
            files={'right-release': srt(PLAYING)}, results=[result('Show.eng'), result('right-release')])
        calls = ctx.core.utils.gptsubtrans.calls
        self.assertEqual(2, len(calls))
        self.assertTrue(calls[1]['input_file'].endswith('right-release.srt'))
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('right-release.translated.live.nld.srt'))

    def test_a_better_source_found_after_the_translation_finished_is_translated_then(self):
        class NoPartials(StagedTranslator):
            def translate(self, **kwargs):
                self.calls.append(kwargs)
                with open(kwargs['input_file'], encoding='utf-8') as handle:
                    text = handle.read()
                with open(kwargs['output_file'], 'w', encoding='utf-8') as handle:
                    handle.write(text)
                return None
        ctx = self.run_translation(
            timeline(seed=9), embedded(PLAYING), translator=NoPartials(),
            files={'right-release': srt(PLAYING)}, results=[result('Show.eng'), result('right-release')])
        calls = ctx.core.utils.gptsubtrans.calls
        self.assertEqual(2, len(calls))
        self.assertIn('the translation had already finished; translating the better-timed source now', ctx.core.logger.text())
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('right-release.translated.nld.srt'), ctx.core.kodi.attached[-1])

    def test_no_restart_when_playback_stops_after_a_better_source_was_found(self):
        test = self

        class StopAfterFirstBatch(StagedTranslator):
            def translate(self, **kwargs):
                self.calls.append(kwargs)
                with open(kwargs['input_file'], encoding='utf-8') as handle:
                    text = handle.read()
                with open(kwargs['output_file'], 'w', encoding='utf-8') as handle:
                    handle.write(text)
                kwargs['partial_callback'](kwargs['output_file'], 1, 3, 60.0)  # check runs inline: replacement pending
                test.ctx_holder[0].core.kodi.playing = False                   # the viewer stops
                return kwargs['should_stop']()
        self.ctx_holder = [None]
        original_make_ctx = make_ctx

        def capture(*args, **kwargs):
            ctx = original_make_ctx(*args, **kwargs)
            self.ctx_holder[0] = ctx
            return ctx
        with mock.patch(__name__ + '.make_ctx', side_effect=capture):
            ctx = self.run_translation(
                timeline(seed=9), embedded(PLAYING), translator=StopAfterFirstBatch(),
                files={'right-release': srt(PLAYING)}, results=[result('Show.eng'), result('right-release')])
        self.assertEqual(1, len(ctx.core.utils.gptsubtrans.calls))
        log = ctx.core.logger.text()
        self.assertIn('AI subtitle translation stopped early: playback stopped', log)
        self.assertNotIn('Restarting AI translation', log)

    def test_a_late_result_for_an_older_translation_changes_nothing(self):
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = StagedTranslator()
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        captured = []
        with mock.patch('a4kSubtitles.ai_translate.start_source_verification',
                        side_effect=lambda *args: captured.append(args)):
            translate_and_attach_subfile(ctx, subfile, 'Dutch', 'OpenAI', 'k', 'm', 'test', 'downloaded_english_full', True,
                                         (result('Show.eng'), 'English'))
            other = write(ctx, 'Other.eng.srt', PLAYING)
            translate_and_attach_subfile(ctx, other, 'Dutch', 'OpenAI', 'k', 'm', 'test', 'downloaded_english_full', True,
                                         (result('Other.eng'), 'English'))
        old_retime, old_replace = captured[0][5], captured[0][6]
        attached = list(ctx.core.kodi.attached)
        self.assertFalse(old_retime(('offset', 2000)))
        self.assertFalse(old_replace(other))
        self.assertIsNone(ctx.state.ai_timing_fix)
        self.assertEqual('', ctx.state.ai_source_replacement)
        self.assertEqual(attached, ctx.core.kodi.attached)

    def test_translation_copy_is_shifted_only_when_asked(self):
        from a4kSubtitles.ai_translate import write_translation_copy
        ctx = make_ctx()
        source = write(ctx, 'a.srt', PLAYING)
        plain = os.path.join(ctx.core.utils.temp_dir, 'plain.srt')
        shifted = os.path.join(ctx.core.utils.temp_dir, 'shifted.srt')
        write_translation_copy(ctx.core, source, plain, None)
        write_translation_copy(ctx.core, source, shifted, ('offset', 1500))
        self.assertEqual(PLAYING[0], first_start(plain))
        self.assertEqual(PLAYING[0] + 1500, first_start(shifted))


class AttachTest(unittest.TestCase):
    def test_dutch_result_is_attached_directly_and_synced_in_the_background(self):
        ctx = make_ctx(files={'Show.S01E01.nld': srt(PLAYING)})
        with mock.patch.object(subtitle_attach, 'start_background_subtitle_sync') as sync, \
                mock.patch.object(subtitle_attach, 'translate_and_attach_subfile') as translate:
            self.assertTrue(subtitle_attach.download_and_attach_result(
                ctx, result('Show.S01E01.nld', 'Dutch'), 'Dutch', 'Dutch', False, '', '', ''))
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('Show.S01E01.nld.srt'))
        self.assertTrue(ctx.state.attached_subtitle_active)
        sync.assert_called_once()
        translate.assert_not_called()

    def test_english_fallback_is_translated_at_once_and_timing_checked_in_the_background(self):
        ctx = make_ctx(files={'Show.S01E01.eng': srt(PLAYING)})
        with mock.patch.object(subtitle_attach, 'translate_and_attach_subfile', return_value=True) as translate:
            self.assertTrue(subtitle_attach.download_and_attach_result(
                ctx, result('Show.S01E01.eng'), 'English', 'Dutch', True, 'OpenAI', 'k', 'm', True))
        args = translate.call_args[0]
        self.assertEqual(('Dutch', 'OpenAI', 'k', 'm', 'downloaded subtitle fallback', 'downloaded_english_full', True), args[2:9])
        self.assertEqual('Show.S01E01.eng', args[9][0]['name'])
        self.assertEqual('English', args[9][1])

    def test_existing_dutch_stream_wins_over_the_selector_english_fallback(self):
        import json
        from a4kSubtitles import selector_handoff as selector
        key = 'Show.S01E01.1080p.WEB-DL-GRP|Show S01E01'
        ctx = make_ctx(properties={
            selector.selector_source_key_prop: key,
            selector.selector_payload_prop: json.dumps({
                'source_key': key, 'requires_ai_translation': True, 'matched_subtitle': result('Show.S01E01.eng')}),
        })
        ctx.core.kodi.player_subtitles = [
            {'index': 0, 'language': 'eng', 'name': 'English', 'isforced': False, 'isimpaired': False},
            {'index': 1, 'language': 'nld', 'name': 'Dutch (External)', 'isforced': False, 'isimpaired': False},
        ]
        # The Dutch stream the player already has is picked before the selector's English fallback is used.
        with mock.patch.object(subtitle_attach, 'download_and_attach_result') as download:
            subtitle_attach.attach_runtime_subtitle(ctx, True, 'OpenAI', 'k', 'm')
        download.assert_not_called()
        self.assertEqual(1, ctx.core.kodi.selected_stream)

    def _selector_english_ctx(self):
        import json
        from a4kSubtitles import selector_handoff as selector
        key = 'Show.S01E01.1080p.WEB-DL-GRP|Show S01E01'
        return make_ctx(properties={
            selector.selector_source_key_prop: key,
            selector.selector_payload_prop: json.dumps({
                'source_key': key, 'requires_ai_translation': True, 'matched_subtitle': result('Show.S01E01.eng')}),
        })

    def test_selector_english_subtitle_is_downloaded_before_the_embedded_track_is_considered(self):
        ctx = self._selector_english_ctx()
        with mock.patch.object(subtitle_attach, 'translate_embedded_live') as embedded_ai, \
                mock.patch.object(subtitle_attach, 'download_and_attach_result', return_value=True) as download:
            subtitle_attach.attach_runtime_subtitle(ctx, True, 'OpenAI', 'k', 'm')
        download.assert_called_once()
        self.assertEqual('English', download.call_args[0][2])
        embedded_ai.assert_not_called()

    def test_embedded_english_track_is_the_last_resort_when_nothing_else_was_found(self):
        ctx = make_ctx()
        with mock.patch.object(subtitle_attach, 'translate_embedded_live', return_value=False) as embedded_ai:
            subtitle_attach.attach_runtime_subtitle(ctx, True, 'OpenAI', 'k', 'm')
        embedded_ai.assert_called_once()
        self.assertEqual(('Dutch', 'OpenAI', 'k', 'm'), embedded_ai.call_args[0][1:5])
        self.assertIn('no other subtitle found', embedded_ai.call_args[0][5])
        self.assertIn('AI fallback skipped after runtime search', ctx.core.logger.text())
        ctx = make_ctx()
        with mock.patch.object(subtitle_attach, 'translate_embedded_live') as embedded_ai:
            subtitle_attach.attach_runtime_subtitle(ctx, False, '', '', '')
        embedded_ai.assert_not_called()



class FakeTrack(object):
    """Indexed English lines every 3 s; records which lines were asked for."""

    def __init__(self, count=200, empty=()):
        self.entries = [{'start_ms': 3000 * index, 'duration_ms': 1500} for index in range(count)]
        self.empty = set(empty)
        self.asked = []
        self.blocked = ''
        self.reader = types.SimpleNamespace(requests=0, bytes_read=0, failures=0)

    def indices_between(self, start_ms, end_ms):
        return [index for index, entry in enumerate(self.entries) if start_ms <= entry['start_ms'] < end_ms]

    def read_lines(self, indices, should_stop=None):
        self.asked.append(list(indices))
        self.reader.requests += len(indices)
        return {index: (self.entries[index]['start_ms'], self.entries[index]['start_ms'] + 1500,
                        '' if index in self.empty else 'Line %d' % index) for index in indices}


class EchoTranslator(object):
    """Writes each input line back with a Dutch marker."""

    def __init__(self):
        self.calls = []

    def translate(self, **kwargs):
        self.calls.append(kwargs)
        with open(kwargs['input_file'], encoding='utf-8') as handle:
            text = handle.read()
        with open(kwargs['output_file'], 'w', encoding='utf-8') as handle:
            handle.write(text.replace('Line ', 'Regel '))
        return None


class PlaybackClock(object):
    """A monitor whose every wait moves the playhead on; playback ends at `end_seconds`."""

    def __init__(self, kodi, step_seconds=30, end_seconds=400):
        self.kodi, self.step, self.end = kodi, step_seconds, end_seconds
        self.waits = 0

    def abortRequested(self):
        return False

    def waitForAbort(self, _seconds):
        self.waits += 1
        self.kodi.playhead += self.step
        if self.kodi.playhead >= self.end:
            self.kodi.playing = False
        return self.waits > 500


class EmbeddedLiveTranslationTest(unittest.TestCase):
    def run_live(self, track, playhead=120.0, end_seconds=400, translator=None):
        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        ctx = make_ctx()
        ctx.core.kodi.playhead = playhead
        ctx.monitor = PlaybackClock(ctx.core.kodi, end_seconds=end_seconds)
        ctx.core.utils.gptsubtrans = translator or EchoTranslator()
        with mock.patch.object(embedded_translate, 'open_english_track',
                               return_value=(track, {'reason': 'ok', 'track': 3})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            started = embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        return ctx, started

    def test_lines_are_read_and_translated_a_few_minutes_ahead_of_the_playhead(self):
        track = FakeTrack()
        ctx, started = self.run_live(track)
        self.assertTrue(started)
        # The first chunk is small and starts just behind the playhead (120 s - 10 s).
        self.assertEqual(list(range(37, 47)), track.asked[0])
        self.assertEqual(40, len(track.asked[1]))
        # Nothing is read before the window or beyond four minutes ahead of the latest playhead.
        asked = [index for chunk in track.asked for index in chunk]
        self.assertEqual(len(asked), len(set(asked)))
        self.assertGreaterEqual(min(asked), 37)
        self.assertLess(max(asked) * 3000, (400 + 240) * 1000)
        live = os.path.join(ctx.core.utils.temp_dir, 'embedded Show S01E01 1080p WEB-DL-GRP.translated.live.nld.srt')
        self.assertEqual(live, ctx.core.kodi.attached[0])
        with open(live, encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('00:01:51,000 --> 00:01:52,500\nRegel 37\n', text)
        self.assertNotIn('Line ', text)
        self.assertEqual(['Translated by m'], ctx.core.kodi.notifications)
        self.assertTrue(ctx.state.attached_subtitle_active)
        self.assertIn('Embedded English translation ended: playback stopped | translated_lines=%s/200' % len(asked), ctx.core.logger.text())

    def test_lines_without_text_are_skipped_and_not_asked_again(self):
        track = FakeTrack(empty=(40, 41))
        ctx, _started = self.run_live(track)
        asked = [index for chunk in track.asked for index in chunk]
        self.assertEqual(1, asked.count(40))
        with open(ctx.core.kodi.attached[-1], encoding='utf-8') as handle:
            text = handle.read()
        self.assertNotIn('00:02:00,000', text)

    def test_a_blocked_server_ends_the_translation(self):
        track = FakeTrack()
        original = track.read_lines

        def read_then_block(indices, should_stop=None):
            found = original(indices, should_stop)
            track.blocked = 'connection refused'
            return found
        track.read_lines = read_then_block
        ctx, _started = self.run_live(track)
        self.assertEqual(1, len(track.asked))
        self.assertIn('the video server stopped answering (connection refused)', ctx.core.logger.text())

    def test_the_temp_folder_is_kept_from_the_start(self):
        # The poll loop deletes a4k's temp folder unless a subtitle is marked active.
        track = FakeTrack()
        seen = {}
        translator = EchoTranslator()
        original = translator.translate

        def record(**kwargs):
            seen.setdefault('active', ctx_holder['ctx'].state.attached_subtitle_active)
            return original(**kwargs)
        translator.translate = record
        ctx_holder = {}
        ctx = make_ctx()
        ctx_holder['ctx'] = ctx
        ctx.core.kodi.playhead = 120.0
        ctx.monitor = PlaybackClock(ctx.core.kodi)
        ctx.core.utils.gptsubtrans = translator

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        with mock.patch.object(embedded_translate, 'open_english_track', return_value=(track, {'reason': 'ok'})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        self.assertTrue(seen['active'])

    def test_another_video_or_a_reset_stops_it(self):
        track = FakeTrack()
        translator = EchoTranslator()
        original = translator.translate

        def translate_then_reset(**kwargs):
            result_ = original(**kwargs)
            ctx_holder['ctx'].state.reset()
            return result_
        translator.translate = translate_then_reset
        ctx_holder = {}
        original_make = make_ctx

        ctx = original_make()
        ctx_holder['ctx'] = ctx
        ctx.core.kodi.playhead = 120.0
        ctx.monitor = PlaybackClock(ctx.core.kodi)
        ctx.core.utils.gptsubtrans = translator

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        with mock.patch.object(embedded_translate, 'open_english_track', return_value=(track, {'reason': 'ok'})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        self.assertEqual(1, len(track.asked))
        self.assertEqual([], ctx.core.kodi.attached)
        self.assertIn('playback changed or another translation took over', ctx.core.logger.text())

    def test_stopping_mid_chunk_is_not_logged_as_a_failure(self):
        # On stop a4k resets its state and clears temp_dir while a chunk is still translating.
        import shutil as _shutil
        track = FakeTrack()
        translator = EchoTranslator()
        original = translator.translate
        ctx = make_ctx()

        def stop_mid_chunk(**kwargs):
            ctx.state.reset()
            _shutil.rmtree(ctx.core.utils.temp_dir)
            return original(**kwargs)
        translator.translate = stop_mid_chunk
        ctx.core.kodi.playhead = 120.0
        ctx.monitor = PlaybackClock(ctx.core.kodi)
        ctx.core.utils.gptsubtrans = translator

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        with mock.patch.object(embedded_translate, 'open_english_track', return_value=(track, {'reason': 'ok'})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        log = ctx.core.logger.text()
        self.assertNotIn('chunk failed', log)
        self.assertNotIn('No such file', log)
        self.assertIn('Embedded English translation ended: playback changed or another translation took over', log)
        self.assertEqual([], ctx.core.kodi.attached)
        # The chunk files are cleaned up and nothing was put back into the cleared temp folder.
        self.assertEqual([], os.listdir(ctx.core.utils.embedded_work_dir))
        self.assertFalse(os.path.exists(ctx.core.utils.temp_dir))

    def test_a_failed_chunk_during_playback_is_still_logged_as_failed(self):
        track = FakeTrack()
        translator = EchoTranslator()
        original = translator.translate
        calls = {'count': 0}

        def fail_once(**kwargs):
            calls['count'] += 1
            if calls['count'] == 1:
                raise IOError('disk full')
            return original(**kwargs)
        translator.translate = fail_once
        ctx, _started = self.run_live(track, translator=translator)
        self.assertIn('Embedded English chunk failed: disk full', ctx.core.logger.text())

    def test_a_missing_temp_folder_is_created_and_a_failed_chunk_does_not_end_the_run(self):
        import shutil as _shutil
        track = FakeTrack()
        translator = EchoTranslator()
        original = translator.translate
        calls = {'count': 0}

        def fail_once(**kwargs):
            calls['count'] += 1
            if calls['count'] == 1:
                raise RuntimeError('provider down')
            return original(**kwargs)
        translator.translate = fail_once
        ctx = make_ctx()
        _shutil.rmtree(ctx.core.utils.temp_dir)
        ctx.core.kodi.playhead = 120.0
        ctx.monitor = PlaybackClock(ctx.core.kodi)
        ctx.core.utils.gptsubtrans = translator

        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        with mock.patch.object(embedded_translate, 'open_english_track', return_value=(track, {'reason': 'ok'})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        log = ctx.core.logger.text()
        self.assertIn('Embedded English chunk failed: provider down', log)
        self.assertTrue(ctx.core.kodi.attached)
        # The failed first chunk is asked once more.
        self.assertEqual(list(range(37, 47)), track.asked[1])

    def test_no_track_means_no_thread_and_nothing_attached(self):
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = EchoTranslator()
        self.assertFalse(embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why'))
        self.assertEqual([], ctx.core.kodi.attached)
        self.assertIn('Embedded English subtitle not usable: not read in tests', ctx.core.logger.text())
        with mock.patch.object(embedded_translate, 'EMBEDDED_ENGLISH_SOURCE', False), \
                mock.patch.object(embedded_translate, 'open_english_track') as opened:
            self.assertFalse(embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why'))
        opened.assert_not_called()


EMBEDDED_ENGLISH = {'index': 0, 'language': 'eng', 'name': 'Original | English (United States)',
                    'isdefault': False, 'isforced': False, 'isimpaired': False}
# A subtitle file Fen took from the torrent (`.pt-BR.srt`), as Kodi lists it: an external stream, not a4k's.
TORRENT_PORTUGUESE = {'index': 0, 'language': 'bre', 'name': 'Show S01E01 1080p WEB DL GRP pt (extern)',
                      'isdefault': False, 'isforced': False, 'isimpaired': False}


class ViewerSubtitleChoiceTest(unittest.TestCase):
    """A refreshing AI translation must not undo the viewer's own pick in Kodi's subtitle list."""

    def full_file_translation(self, viewer_action, batches=4):
        """Run a full-file translation; `viewer_action(kodi)` runs right after the first partial attach."""
        ctx = make_ctx()
        ctx.core.kodi.models_subtitle_choice = True
        staged = StagedTranslator(batches=batches)
        original = staged.translate

        def translate(**kwargs):
            callback = kwargs['partial_callback']

            def callback_then_viewer(output_file, batch, total, coverage):
                callback(output_file, batch, total, coverage)
                if batch == 1:
                    viewer_action(ctx.core.kodi)
            kwargs['partial_callback'] = callback_then_viewer
            return original(**kwargs)
        staged.translate = translate
        ctx.core.utils.gptsubtrans = staged
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        translate_and_attach_subfile(
            ctx, subfile, 'Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna', 'test', 'downloaded_english_full', True)
        return ctx

    def test_picking_the_embedded_english_track_sticks_and_stops_the_translation(self):
        ctx = self.full_file_translation(lambda kodi: kodi.viewer_picks(EMBEDDED_ENGLISH))
        live = os.path.join(ctx.core.utils.temp_dir, 'Show.translated.live.nld.srt')
        self.assertEqual([live], ctx.core.kodi.attached)
        self.assertEqual(EMBEDDED_ENGLISH, ctx.core.kodi.current_subtitle)
        log = ctx.core.logger.text()
        self.assertIn('Live AI subtitle is on screen | enabled=True | index=9', log)
        self.assertIn('Viewer chose another subtitle; the AI translation stops replacing it | enabled=True | index=0 | language=eng', log)
        self.assertIn('AI subtitle translation stopped early: the viewer chose another subtitle', log)
        # Stopped after the batch that noticed the switch, not at the end of the file.
        self.assertNotIn('batch=3/4', log)
        # The partial translation stays selectable: its file is kept and the temp folder protected.
        self.assertTrue(os.path.exists(live))
        self.assertTrue(ctx.state.attached_subtitle_active)

    def test_picking_a_torrent_subtitle_fen_attached_also_sticks(self):
        ctx = self.full_file_translation(lambda kodi: kodi.viewer_picks(TORRENT_PORTUGUESE))
        self.assertEqual(1, len(ctx.core.kodi.attached))
        self.assertEqual(TORRENT_PORTUGUESE, ctx.core.kodi.current_subtitle)
        self.assertIn('AI subtitle translation stopped early: the viewer chose another subtitle', ctx.core.logger.text())

    def test_turning_subtitles_off_also_sticks(self):
        ctx = self.full_file_translation(lambda kodi: kodi.viewer_picks(kodi.current_subtitle, enabled=False))
        self.assertEqual(1, len(ctx.core.kodi.attached))
        self.assertFalse(ctx.core.kodi.subtitle_enabled)
        self.assertIn('Viewer chose another subtitle', ctx.core.logger.text())

    def test_without_a_switch_every_refresh_and_the_final_file_are_attached(self):
        ctx = self.full_file_translation(lambda kodi: None, batches=3)
        # Live refreshes (some throttled) and then the final file, all attached as before.
        self.assertGreaterEqual(len(ctx.core.kodi.attached), 3)
        self.assertIn('Refreshed partial AI subtitle stream with final translation', ctx.core.logger.text())
        self.assertNotIn('Final AI subtitle not attached', ctx.core.logger.text())
        self.assertFalse(ctx.state.viewer_chose_subtitle)
        self.assertNotIn('Viewer chose', ctx.core.logger.text())

    def test_the_embedded_live_translation_stops_after_the_viewer_picks_english(self):
        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()
        ctx = make_ctx()
        ctx.core.kodi.models_subtitle_choice = True
        ctx.core.kodi.playhead = 120.0
        ctx.monitor = PlaybackClock(ctx.core.kodi, end_seconds=4000)
        translator = EchoTranslator()
        original = translator.translate

        def translate(**kwargs):
            if translator.calls:  # the first chunk is on screen: the viewer switches now
                ctx.core.kodi.viewer_picks(EMBEDDED_ENGLISH)
            return original(**kwargs)
        translator.translate = translate
        ctx.core.utils.gptsubtrans = translator
        track = FakeTrack(count=2000)
        with mock.patch.object(embedded_translate, 'open_english_track', return_value=(track, {'reason': 'ok'})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        self.assertEqual(1, len(ctx.core.kodi.attached))
        self.assertEqual(EMBEDDED_ENGLISH, ctx.core.kodi.current_subtitle)
        self.assertEqual(2, len(translator.calls))  # the chunk in flight finishes; no further chunk starts
        self.assertIn('Embedded English translation ended: the viewer chose another subtitle', ctx.core.logger.text())



class AllCapsTranslationTest(unittest.TestCase):
    """All-caps English is sentence-cased before the AI reads it; a shouting answer is calmed after."""

    SOURCE = ('1\n00:00:01,000 --> 00:00:02,000\n>> IK DENK NIET DAT\n\n'
              '2\n00:00:02,000 --> 00:00:03,000\nHET WERKT.\n')
    CALM = '- Ik denk niet dat\n\n2\n00:00:02,000 --> 00:00:03,000\nhet werkt.'

    def full_file(self, translator):
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = translator
        subfile = os.path.join(ctx.core.utils.temp_dir, 'Show.eng.srt')
        with open(subfile, 'w', encoding='utf-8') as handle:
            handle.write(self.SOURCE)
        translate_and_attach_subfile(
            ctx, subfile, 'Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna', 'test', 'downloaded_english_full', True)
        return ctx, subfile

    def assert_attached_calm(self, ctx):
        for path in set(ctx.core.kodi.attached):
            with open(path, encoding='utf-8') as handle:
                # A file attached through set_subtitles keeps its last line up 1.2 s (to 03,200).
                self.assertIn(self.CALM, handle.read().replace('00:00:03,200', '00:00:03,000'))

    def test_the_ai_reads_a_sentence_cased_copy_of_the_full_file(self):
        translator = StagedTranslator(batches=2)
        ctx, subfile = self.full_file(translator)
        given = translator.calls[0]['input_file']
        self.assertEqual(os.path.join(ctx.core.utils.embedded_work_dir, 'Show.eng.srt'), given)
        with open(given, encoding='utf-8') as handle:
            self.assertIn(self.CALM, handle.read())
        with open(subfile, encoding='utf-8') as handle:
            self.assertEqual(self.SOURCE, handle.read())  # the downloaded file itself is not touched
        self.assert_attached_calm(ctx)
        log = ctx.core.logger.text()
        self.assertIn('English source in all caps: sentence-cased 2 lines before translating', log)
        self.assertNotIn('Calmed', log)  # the answer was already fine

    def test_a_shouting_answer_is_still_calmed(self):
        class ShoutingTranslator(StagedTranslator):
            def translate(self, **kwargs):
                callback = kwargs['partial_callback']

                def shout_then_attach(output_file, batch, total, coverage):
                    with open(output_file, encoding='utf-8') as handle:
                        text = handle.read()
                    with open(output_file, 'w', encoding='utf-8') as handle:
                        handle.write(text.upper())
                    callback(output_file, batch, total, coverage)
                kwargs['partial_callback'] = shout_then_attach
                return StagedTranslator.translate(self, **kwargs)
        ctx, _subfile = self.full_file(ShoutingTranslator(batches=2))
        self.assert_attached_calm(ctx)
        self.assertIn('Calmed 2 all-caps subtitle lines | first=- IK DENK NIET DAT | file=', ctx.core.logger.text())

    def test_a_normal_source_goes_to_the_ai_unchanged(self):
        translator = StagedTranslator(batches=1)
        ctx = make_ctx()
        ctx.core.utils.gptsubtrans = translator
        subfile = write(ctx, 'Show.eng.srt', PLAYING)
        translate_and_attach_subfile(
            ctx, subfile, 'Dutch', 'OpenAI', 'sk-test', 'gpt-6-luna', 'test', 'downloaded_english_full', True)
        self.assertEqual(subfile, translator.calls[0]['input_file'])

    def run_embedded(self, translator):
        class InlineThread(object):
            def __init__(self, target, name=''):
                self.target = target
                self.daemon = True

            def start(self):
                self.target()

        class ShoutingTrack(FakeTrack):
            def read_lines(self, indices, should_stop=None):
                found = FakeTrack.read_lines(self, indices, should_stop)
                return {index: (start, end, text.upper() + ('.' if index % 2 else ''))
                        for index, (start, end, text) in found.items()}
        ctx = make_ctx()
        ctx.core.kodi.playhead = 120.0
        ctx.monitor = PlaybackClock(ctx.core.kodi)
        ctx.core.utils.gptsubtrans = translator
        sources = []
        original = translator.translate

        def record(**kwargs):
            with open(kwargs['input_file'], encoding='utf-8') as handle:
                sources.append(handle.read())
            return original(**kwargs)
        translator.translate = record
        with mock.patch.object(embedded_translate, 'open_english_track', return_value=(ShoutingTrack(), {'reason': 'ok'})), \
                mock.patch.object(embedded_translate.threading, 'Thread', InlineThread):
            embedded_translate.translate_embedded_live(ctx, 'Dutch', 'OpenAI', 'k', 'm', 'why')
        with open(ctx.core.kodi.attached[-1], encoding='utf-8') as handle:
            return ctx, sources, handle.read()

    def test_the_embedded_chunks_reach_the_ai_sentence_cased(self):
        ctx, sources, live = self.run_embedded(EchoTranslator())
        # Odd lines end with a full stop: line 38 starts a sentence, line 39 continues it.
        self.assertIn('\nLine 37.\n', sources[0])
        self.assertIn('\nLine 38\n', sources[0])
        self.assertIn('\nline 39.\n', sources[0])
        self.assertNotIn('LINE', ''.join(sources))
        self.assertIn('\nRegel 37.\n', live)
        self.assertIn('English source in all caps: sentence-cased 10 lines before translating', ctx.core.logger.text())

    def test_a_shouting_embedded_answer_is_still_calmed(self):
        class ShoutingEcho(EchoTranslator):
            def translate(self, **kwargs):
                EchoTranslator.translate(self, **kwargs)
                with open(kwargs['output_file'], encoding='utf-8') as handle:
                    text = handle.read()
                with open(kwargs['output_file'], 'w', encoding='utf-8') as handle:
                    handle.write(text.upper())
        ctx, _sources, live = self.run_embedded(ShoutingEcho())
        self.assertIn('\nRegel 37.\n', live)
        self.assertNotIn('REGEL', live)


class ViewerChoiceRuleTest(unittest.TestCase):
    def setUp(self):
        self.ctx = make_ctx()
        self.kodi = self.ctx.core.kodi
        self.kodi.models_subtitle_choice = True

    def chose(self):
        return viewer_choice.viewer_chose_other_subtitle(self.ctx.core, self.ctx.state)

    def test_an_embedded_stream_before_a4k_attached_anything_is_no_choice(self):
        self.kodi.viewer_picks(EMBEDDED_ENGLISH, enabled=False)
        self.assertFalse(self.chose())
        self.assertFalse(self.ctx.state.viewer_chose_subtitle)

    def test_switching_between_a4k_own_external_files_is_no_choice(self):
        self.kodi.xbmc.Player().setSubtitles('/tmp/Show.translated.live.autosync.plus2000ms.nld.srt')
        self.assertFalse(self.chose())
        self.kodi.viewer_picks({'index': 8, 'language': 'dut', 'name': 'Show.translated.live.nld.srt (extern)'})
        self.assertFalse(self.chose())

    def test_no_answer_from_kodi_keeps_refreshing(self):
        self.kodi.xbmc.Player().setSubtitles('/tmp/Show.translated.live.nld.srt')
        self.assertFalse(self.chose())
        self.kodi.get_kodi_player_subtitles = lambda: None
        self.assertFalse(self.chose())

    def test_a_closed_player_is_no_choice(self):
        self.kodi.xbmc.Player().setSubtitles('/tmp/Show.translated.live.nld.srt')
        self.assertFalse(self.chose())
        self.kodi.viewer_picks(None, enabled=False)  # what Kodi reports right after playback stopped
        self.assertFalse(self.chose())
        self.assertNotIn('Viewer chose', self.ctx.core.logger.text())

    def test_the_first_attach_waits_once_for_kodi_to_show_it(self):
        waits = []
        viewer_choice.confirm_live_subtitle_shown(self.ctx.core, self.ctx.state, lambda s: waits.append(s) or False)
        self.assertEqual(8, len(waits))  # never shown: gave up after 2 s
        viewer_choice.confirm_live_subtitle_shown(self.ctx.core, self.ctx.state, lambda s: waits.append(s) or False)
        self.assertEqual(8, len(waits))  # later attaches only look once
        self.assertFalse(self.ctx.state.live_subtitle_seen)

    def attach(self, path):
        from a4kSubtitles.subtitle_positions import set_subtitles
        set_subtitles(self.ctx.core, path)

    def test_kodis_name_without_the_language_tag_is_still_a4ks(self):
        self.attach('/tmp/Show.translated.live.nld.srt')
        self.kodi.viewer_picks({'index': 9, 'language': 'nld', 'name': 'Show translated live (extern)'})
        self.assertFalse(self.chose())
        self.assertTrue(self.ctx.state.live_subtitle_seen)

    def test_picking_a_torrent_subtitle_fen_attached_is_a_choice(self):
        self.attach('/tmp/Show.translated.live.nld.srt')
        self.assertFalse(self.chose())
        self.kodi.viewer_picks(TORRENT_PORTUGUESE)
        self.assertTrue(self.chose())
        self.assertIn('Viewer chose another subtitle; the AI translation stops replacing it | enabled=True | index=0 | language=bre',
                      self.ctx.core.logger.text())

    def test_the_first_look_waits_past_a_torrent_subtitle_kodi_still_shows(self):
        # 2026-12-19: right after the first attach Kodi still reported Fen's Portuguese file.
        self.attach('/tmp/Show.translated.live.nld.srt')
        a4k_stream = self.kodi.current_subtitle
        self.kodi.viewer_picks(TORRENT_PORTUGUESE)
        waits = []

        def wait(seconds):
            waits.append(seconds)
            self.kodi.viewer_picks(a4k_stream)  # Kodi has switched to a4k's file
            return False
        viewer_choice.confirm_live_subtitle_shown(self.ctx.core, self.ctx.state, wait)
        self.assertEqual(1, len(waits))
        log = self.ctx.core.logger.text()
        self.assertIn('Live AI subtitle is on screen | enabled=True | index=9 | language=dut | name=Show.translated.live.nld.srt', log)
        self.assertNotIn(' pt (extern)', log)

    def test_files_remembered_for_another_video_are_not_used(self):
        self.attach('/tmp/Other.translated.live.nld.srt')
        self.kodi.playing_file = 'https://example.test/Show.S01E02.1080p.WEB-DL-GRP.mkv'
        # Nothing remembered for this video: every external stream counts as before.
        self.kodi.viewer_picks(TORRENT_PORTUGUESE)
        self.assertFalse(self.chose())
        self.assertTrue(self.ctx.state.live_subtitle_seen)


class ServiceLoopTest(unittest.TestCase):
    def test_poll_loop_attaches_the_selector_dutch_subtitle_once(self):
        import json
        from a4kSubtitles import selector_handoff as selector
        from a4kSubtitles import service
        from service_fakes import Monitor
        key = 'Show.S01E01.1080p.WEB-DL-GRP|Show S01E01'
        ctx = make_ctx(files={'Show.S01E01.nld': srt(PLAYING)}, properties={
            selector.selector_source_key_prop: key,
            selector.selector_payload_prop: json.dumps({
                'source_key': key, 'matched_subtitle': result('Show.S01E01.nld', 'Dutch')}),
        })
        ctx.core.kodi.monitor = Monitor(polls=12)
        # Each poll is a second later, so the 5-second wait for an embedded Dutch track runs out.
        clock = {'now': 1000.0}

        def tick():
            clock['now'] += 1.0
            return clock['now']
        ctx.core.time = types.SimpleNamespace(time=tick)
        # start() clears the temp folder; keep it so the fake download can write there.
        ctx.core.shutil = types.SimpleNamespace(rmtree=lambda *_args, **_kwargs: None)
        with mock.patch.object(subtitle_attach, 'start_background_subtitle_sync') as sync:
            service.start(ctx.api)
        sync.assert_called_once()
        self.assertEqual(['Show.S01E01.nld'], ctx.api.downloads)
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('Show.S01E01.nld.srt'))



class ManualSyncButtonTest(unittest.TestCase):
    """The OSD sync button: the subtitle on screen is checked against the video's timing at once."""

    class InlineThread(object):
        def __init__(self, target, name=''):
            self.target = target
            self.daemon = True

        def start(self):
            self.target()

    def press(self, ctx, reference):
        from a4kSubtitles import background_sync, manual_sync
        ctx.core.kodi.properties[manual_sync.MANUAL_SYNC_PROP] = '1'
        self.assertTrue(manual_sync.take_manual_sync_request(ctx.core))
        self.assertFalse(manual_sync.take_manual_sync_request(ctx.core))  # one press, one run
        with mock.patch.object(background_sync.threading, 'Thread', self.InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=reference):
            return manual_sync.run_manual_sync(ctx)

    def attach(self, ctx, path):
        from a4kSubtitles.subtitle_positions import set_subtitles
        ctx.core.kodi.models_subtitle_choice = True
        set_subtitles(ctx.core, path)

    def test_a_shifted_subtitle_is_retimed_even_with_auto_sync_off(self):
        ctx = make_ctx(settings={'auto_sync_subtitles': False})
        subfile = write(ctx, 'picked.nld.srt', [start - 2000 for start in PLAYING])
        self.attach(ctx, subfile)
        self.assertTrue(self.press(ctx, embedded(PLAYING)))
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('picked.nld.autosync.plus2000ms.srt'), ctx.core.kodi.attached)
        self.assertEqual(['Syncing subtitle with the video...', 'Subtitle timing corrected: +2000 ms'],
                         ctx.core.kodi.notifications)
        self.assertIsNone(ctx.state.manual_sync_token)

    def test_the_button_makes_a_shift_under_a_second_that_auto_sync_leaves(self):
        from a4kSubtitles import background_sync
        ctx = make_ctx()
        subfile = write(ctx, 'picked.nld.srt', [start - 500 for start in PLAYING])
        self.attach(ctx, subfile)
        with mock.patch.object(background_sync.threading, 'Thread', self.InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=embedded(PLAYING)):
            background_sync.start_background_subtitle_sync(ctx, subfile, result('picked', 'Dutch'))
        self.assertEqual([subfile], ctx.core.kodi.attached)  # automatic: under the 1 s rule
        self.press(ctx, embedded(PLAYING))
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('picked.nld.autosync.plus500ms.srt'), ctx.core.kodi.attached)
        self.assertEqual('Subtitle timing corrected: +500 ms', ctx.core.kodi.notifications[-1])

    def test_the_button_reuses_the_timing_automatic_sync_read(self):
        from a4kSubtitles import background_sync
        ctx = make_ctx()
        subfile = write(ctx, 'picked.nld.srt', [start - 500 for start in PLAYING])
        self.attach(ctx, subfile)
        with mock.patch.object(background_sync.threading, 'Thread', self.InlineThread), \
                mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=embedded(PLAYING)) as probe:
            background_sync.start_background_subtitle_sync(ctx, subfile, result('picked', 'Dutch'))
            self.press(ctx, embedded(PLAYING))  # its own patch is never called
        self.assertEqual(1, probe.call_count)
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('picked.nld.autosync.plus500ms.srt'))
        log = ctx.core.logger.text()
        self.assertIn('Manual subtitle sync reused the video timing read earlier | embedded_tracks=1', log)
        self.assertIn('Manual subtitle sync applied | offset_ms=500', log)
        self.assertNotIn('Background subtitle sync applied', log)

    def test_a_press_during_the_automatic_read_waits_for_it(self):
        import threading
        from a4kSubtitles import background_sync
        ctx = make_ctx()
        url = ctx.core.kodi.playing_file
        gate, started, calls, first = threading.Event(), threading.Event(), [], []

        def slow_read(playback_url):
            calls.append(playback_url)
            started.set()
            gate.wait(5)
            return embedded(PLAYING)
        with mock.patch.object(background_sync, 'embedded_cue_candidates', side_effect=slow_read):
            reader = threading.Thread(target=lambda: first.append(background_sync.embedded_timing(ctx, url, ctx.core.logger.debug)))
            reader.start()
            started.wait(5)
            threading.Timer(0.2, gate.set).start()
            second = background_sync.embedded_timing(ctx, url, ctx.core.logger.debug)
            reader.join(5)
        self.assertEqual([url], calls)
        self.assertEqual(embedded(PLAYING), second)
        self.assertEqual([embedded(PLAYING)], first)
        self.assertIn('waiting for the video timing read that is already running', ctx.core.logger.text())

    def test_a_new_video_reads_its_own_timing(self):
        from a4kSubtitles import background_sync
        ctx = make_ctx()
        url = ctx.core.kodi.playing_file
        with mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=embedded(PLAYING)) as probe:
            background_sync.embedded_timing(ctx, url, ctx.core.logger.debug)
            ctx.state.reset()
            background_sync.embedded_timing(ctx, url, ctx.core.logger.debug)
        self.assertEqual(2, probe.call_count)
        with mock.patch.object(background_sync, 'embedded_cue_candidates', return_value=[]) as probe:
            ctx.state.reset()
            background_sync.embedded_timing(ctx, url, ctx.core.logger.debug)
            background_sync.embedded_timing(ctx, url, ctx.core.logger.debug)
        self.assertEqual(2, probe.call_count)  # nothing found is not kept: a later press tries again

    def test_a_second_press_starts_from_the_original_and_restores_it_when_it_fits(self):
        ctx = make_ctx()
        original = write(ctx, 'picked.nld.srt', PLAYING)
        copy = write(ctx, 'picked.nld.autosync.plus2000ms.srt', [start + 2000 for start in PLAYING])
        self.attach(ctx, copy)
        self.press(ctx, embedded(PLAYING))
        self.assertEqual(original, ctx.core.kodi.attached[-1])
        self.assertEqual(['Syncing subtitle with the video...', 'Subtitle is already in sync'], ctx.core.kodi.notifications)
        self.assertIn('Manual subtitle sync restored the original subtitle', ctx.core.logger.text())

    def test_no_match_leaves_the_subtitle_and_says_so(self):
        ctx = make_ctx()
        subfile = write(ctx, 'picked.nld.srt', timeline(seed=99))
        self.attach(ctx, subfile)
        self.press(ctx, embedded(PLAYING))
        self.assertEqual([subfile], ctx.core.kodi.attached)
        self.assertEqual('No reliable timing match found; subtitle unchanged', ctx.core.kodi.notifications[-1])

    def test_the_videos_own_track_or_a_running_translation_is_not_synced(self):
        ctx = make_ctx()
        subfile = write(ctx, 'picked.nld.srt', PLAYING)
        self.attach(ctx, subfile)
        ctx.core.kodi.viewer_picks({'index': 2, 'language': 'dut', 'name': 'Dutch'})
        self.assertFalse(self.press(ctx, embedded(PLAYING)))
        self.assertEqual(["This subtitle is part of the video and already in sync"], ctx.core.kodi.notifications)

        ctx = make_ctx()
        live = write(ctx, 'embedded Show.translated.live.nld.srt', PLAYING)
        self.attach(ctx, live)
        self.assertFalse(self.press(ctx, embedded(PLAYING)))
        self.assertEqual(['Wait until the translation is finished'], ctx.core.kodi.notifications)

    def test_a_subtitle_of_the_previous_video_is_not_synced(self):
        ctx = make_ctx()
        subfile = write(ctx, 'picked.nld.srt', PLAYING)
        self.attach(ctx, subfile)
        ctx.core.kodi.playing_file = 'https://example.test/Show.S01E02.1080p.WEB-DL-GRP.mkv'
        self.assertFalse(self.press(ctx, embedded(PLAYING)))
        self.assertEqual(['No downloaded subtitle to sync'], ctx.core.kodi.notifications)

    def test_the_service_loop_takes_the_request_with_auto_search_off(self):
        from a4kSubtitles import manual_sync, service
        from service_fakes import Monitor
        ctx = make_ctx(settings={'auto_search': False}, properties={manual_sync.MANUAL_SYNC_PROP: '1'})
        ctx.core.kodi.monitor = Monitor(polls=3)
        with mock.patch.object(service, 'run_manual_sync') as run:
            service.start(ctx.api)
        self.assertEqual(1, run.call_count)
        self.assertNotIn(manual_sync.MANUAL_SYNC_PROP, ctx.core.kodi.properties)

if __name__ == '__main__':
    unittest.main()
