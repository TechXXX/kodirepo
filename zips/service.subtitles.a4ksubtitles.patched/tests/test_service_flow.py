"""End-to-end paths through the split service modules, with a fake Kodi and fake translator."""
from __future__ import absolute_import

import json
import os
import types
import unittest
from unittest import mock

from service_fakes import embedded, make_ctx, result, srt, timeline

from a4kSubtitles import ai_source_timing, subtitle_attach
from a4kSubtitles.ai_translate import translate_and_attach_subfile, translate_next_chunk

PLAYING = timeline(seed=1)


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


if __name__ == '__main__':
    unittest.main()
