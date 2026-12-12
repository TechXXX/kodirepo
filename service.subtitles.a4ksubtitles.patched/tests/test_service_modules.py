"""The service modules split out of service.py: state, selector hand-off, languages and AI settings."""
from __future__ import absolute_import

import json
import unittest

from service_fakes import make_core, make_ctx, result

from a4kSubtitles import selector_handoff as selector
from a4kSubtitles.ai_translate import (
    OPENAI_TRANSLATION_MODEL,
    ai_settings,
    ai_translated_subfile_path,
    disable_ai_without_api_key,
)
from a4kSubtitles.runtime_languages import (
    language_code,
    normalize_language_list,
    remove_english_search_languages_for_ai,
    subtitle_result_matches_languages,
)
from a4kSubtitles.service_state import PlaybackState

SOURCE_KEY = 'Show.S01E01.1080p.WEB-DL-GRP|Show S01E01 1080p WEB DL GRP|external|TorBox'


class PlaybackStateTest(unittest.TestCase):
    def test_reset_clears_playback_state_but_keeps_last_subfile(self):
        state = PlaybackState()
        state.last_subfile = '/tmp/a.srt'
        state.has_done_subs_check = True
        state.prev_playing_filename = 'x.mkv'
        state.ai_tries = 2
        state.ai_translation_active = True
        state.attached_subtitle_active = True
        state.sync_started_subfiles.add('url|a.srt')
        state.reset()
        self.assertEqual('/tmp/a.srt', state.last_subfile)
        self.assertFalse(state.has_done_subs_check)
        self.assertEqual('', state.prev_playing_filename)
        self.assertEqual(0, state.ai_tries)
        self.assertFalse(state.ai_translation_active)
        self.assertFalse(state.attached_subtitle_active)
        self.assertEqual(set(), state.sync_started_subfiles)


class SelectorHandoffTest(unittest.TestCase):
    def payload_core(self, payload, source_key=SOURCE_KEY):
        return make_core(properties={
            selector.selector_source_key_prop: source_key,
            selector.selector_payload_prop: json.dumps(payload),
        })

    def test_release_key_ignores_path_extension_and_separators(self):
        self.assertEqual(
            'show s01e01 1080p web dl grp',
            selector.release_key('https://host/dl/Show.S01E01.1080p.WEB-DL-GRP.mkv?token=abc'),
        )

    def test_payload_for_the_playing_video_is_used(self):
        matched = result('Show.S01E01.1080p.WEB-DL-GRP', 'Dutch')
        core = self.payload_core({'source_key': SOURCE_KEY, 'matched_subtitle': matched})
        self.assertEqual((matched, {'source_key': SOURCE_KEY, 'matched_subtitle': matched}),
                         selector.forced_subtitle_result(core))

    def test_stale_payload_is_ignored_and_cleared(self):
        core = self.payload_core({'source_key': 'Other.Show.S02E03|x', 'matched_subtitle': result('x')})
        matched, payload = selector.forced_subtitle_result(core)
        self.assertIsNone(matched)
        self.assertEqual('Other.Show.S02E03|x', payload['source_key'])
        self.assertEqual('', core.kodi.get_property(selector.selector_payload_prop))

    def test_payload_for_another_video_is_ignored(self):
        core = self.payload_core({'source_key': 'Other.Movie.2026.2160p|Other Movie', 'matched_subtitle': result('x')},
                                 source_key='Other.Movie.2026.2160p|Other Movie')
        matched, _payload = selector.forced_subtitle_result(core)
        self.assertIsNone(matched)
        self.assertIn('ignored for non-Fen/current playback', core.logger.text())

    def test_payload_without_service_is_not_used(self):
        core = self.payload_core({'source_key': SOURCE_KEY, 'matched_subtitle': {'name': 'x'}})
        self.assertIsNone(selector.forced_subtitle_result(core)[0])

    def test_direct_playback_url_prefers_the_selector_url_over_a_plugin_url(self):
        core = make_core(properties={selector.selector_playback_url_prop: 'https://cdn.test/video.mkv'})
        core.kodi.playing_file = 'plugin://plugin.video.fenlight.patched/play'
        self.assertEqual('https://cdn.test/video.mkv', selector.direct_playback_url(core))
        core.kodi.properties.clear()
        self.assertEqual('', selector.direct_playback_url(core))

    def test_payload_requires_ai_translation(self):
        self.assertTrue(selector.payload_requires_ai_translation({'requires_ai_translation': True}))
        self.assertFalse(selector.payload_requires_ai_translation(None))


class RuntimeLanguagesTest(unittest.TestCase):
    def test_language_code_and_list(self):
        core = make_core()
        self.assertEqual('nld', language_code(core, 'Dutch'))
        self.assertEqual('', language_code(core, 'none'))
        self.assertEqual(['Dutch', 'English'], normalize_language_list('Dutch, English'))

    def test_english_is_only_removed_from_the_search_when_ai_is_on(self):
        core = make_core()
        self.assertEqual(['Dutch'], remove_english_search_languages_for_ai(core, ['Dutch', 'English'], 'Dutch', True))
        self.assertEqual(['Dutch', 'English'], remove_english_search_languages_for_ai(core, ['Dutch', 'English'], 'Dutch', False))

    def test_result_language_match(self):
        core = make_core()
        self.assertTrue(subtitle_result_matches_languages(core, result('a', 'Dutch'), ['Dutch']))
        self.assertFalse(subtitle_result_matches_languages(core, result('a', 'English'), ['Dutch']))


class AiSettingsTest(unittest.TestCase):
    def test_openai_is_pinned_to_the_translation_model(self):
        core = make_core(settings={'ai_model': 'gpt-4o-mini'})
        self.assertEqual((True, 'OpenAI', 'sk-test', OPENAI_TRANSLATION_MODEL), ai_settings(core, True))
        self.assertEqual(OPENAI_TRANSLATION_MODEL, core.kodi.settings['ai_model'])

    def test_ai_off_or_missing_key_cannot_translate(self):
        self.assertFalse(ai_settings(make_core(), False)[0])
        self.assertFalse(ai_settings(make_core(settings={'ai_api_key': 'empty_setting'}), True)[0])
        self.assertFalse(ai_settings(make_core(settings={'ai_provider': '1', 'ai_model': ''}), True)[0])

    def test_use_ai_is_switched_off_without_a_key(self):
        core = make_core(settings={'ai_api_key': ''})
        self.assertTrue(disable_ai_without_api_key(core))
        self.assertEqual('false', core.kodi.settings['use_ai'])
        self.assertFalse(disable_ai_without_api_key(make_core()))

    def test_translated_file_names(self):
        core = make_core()
        self.assertEqual('/t/Show.translated.nld.srt', ai_translated_subfile_path(core, '/t/Show.eng.srt', 'nld'))
        self.assertEqual('/t/Show.translated.live.nld.srt', ai_translated_subfile_path(core, '/t/Show.eng.srt', 'nld', True))



class DownloadSuspendMarkerTest(unittest.TestCase):
    """Person of Interest S04E02, 2026-11-29: the background timing fallback downloaded three
    candidates, each download wrote the suspend marker, the poll loop reset the video, and the
    next pass reselected the first Dutch stream, undoing the confirmed replacement."""

    def run_download(self, preserve_existing):
        import os
        import tempfile
        import types
        from a4kSubtitles import download as download_module

        temp = tempfile.mkdtemp()
        marker = os.path.join(temp, 'suspend_service')
        created = []

        class Vfs(object):
            @staticmethod
            def File(path, mode):
                created.append(path)
                return open(path, mode)

            @staticmethod
            def delete(path):
                if os.path.exists(path):
                    os.remove(path)

            @staticmethod
            def mkdirs(path):
                os.makedirs(path, exist_ok=True)

        class FailingService(object):
            @staticmethod
            def build_download_request(*_args):
                raise RuntimeError('stop before any network access')

        core = types.SimpleNamespace(
            json=json,
            logger=types.SimpleNamespace(debug=lambda *_args: None),
            kodi=types.SimpleNamespace(xbmcvfs=Vfs, xbmc=types.SimpleNamespace(ISO_639_2=0)),
            utils=types.SimpleNamespace(
                suspend_service_file=marker, temp_dir=os.path.join(temp, 'temp'),
                get_lang_id=lambda *_args: 'nld', slugify_filename=lambda name: name,
                strip_non_ascii_and_unprintable=lambda name: name),
            shutil=types.SimpleNamespace(rmtree=lambda *_args, **_kwargs: None),
            os=os,
            hashlib=__import__('hashlib'),
            services={'opensubtitles': FailingService},
        )
        params = {'service_name': 'opensubtitles', 'action_args': {'lang': 'Dutch', 'filename': 'Show.S01E01.srt'}}
        with self.assertRaises(RuntimeError):
            download_module.download(core, params, preserve_existing=preserve_existing)
        return created, os.path.exists(marker)

    def test_timing_fallback_download_does_not_suspend_the_service(self):
        created, left_behind = self.run_download(preserve_existing=True)
        self.assertEqual([], created)
        self.assertFalse(left_behind)

    def test_subtitle_search_download_still_suspends_and_cleans_up(self):
        created, left_behind = self.run_download(preserve_existing=False)
        self.assertEqual(1, len(created))
        self.assertFalse(left_behind)


if __name__ == '__main__':
    unittest.main()


class HearingImpairedDetectionTest(unittest.TestCase):
    def test_flags_and_names(self):
        from a4kSubtitles.timing_rules import is_hearing_impaired_result
        self.assertTrue(is_hearing_impaired_result({'name': 'Tracker.2024.S04E04.1080p.WEB.H264-CAKES.Hi'}))
        self.assertTrue(is_hearing_impaired_result({'name': 'Tracker.2024.S04E04.WEB (SDH)'}))
        self.assertTrue(is_hearing_impaired_result({'name': 'x', 'impaired': 'true'}))
        self.assertTrue(is_hearing_impaired_result({'name': 'x', 'action_args': {'impaired': True}}))
        self.assertFalse(is_hearing_impaired_result({'name': 'Tracker.2024.S04E04.1080p.WEB.H264-CAKES', 'impaired': 'false'}))
        self.assertFalse(is_hearing_impaired_result({'name': 'The.Chi.S01E01.Hidden.Things'}))


class CaptionCaseTest(unittest.TestCase):
    """All-caps broadcast captions become sentence case in a4k's AI translations."""

    def calm(self, texts):
        from a4kSubtitles.caption_case import calm_cue_texts
        return calm_cue_texts(texts)[0]

    def test_a_sentence_rolled_over_cues_gets_one_capital(self):
        self.assertEqual(
            ['Ik denk niet dat we doorhadden hoe', 'donker het was.', 'Nee, dat kan niet waar zijn.'],
            self.calm(['IK DENK NIET DAT WE DOORHADDEN HOE', 'DONKER HET WAS.', 'NEE, DAT KAN NIET WAAR ZIJN.']))

    def test_speaker_markers_become_dashes_and_start_a_sentence(self):
        self.assertEqual(['- Vanavond in "dateline" --', '- Op sociale media heb je'],
                         self.calm(['>>> VANAVOND IN "DATELINE" --', '>> OP SOCIALE MEDIA HEB JE']))

    def test_acronyms_dutch_ij_and_tags_are_kept(self):
        self.assertEqual(['IJskoud, zei de FBI. <i>Echt</i> waar.'],
                         self.calm(['IJSKOUD, ZEI DE FBI. <i>ECHT</i> WAAR.']))

    def test_normal_lines_and_short_shouts_are_left_alone(self):
        texts = ['Christian is dood?', 'OK', 'Ze kon niet ademen. NBC meldt het.']
        self.assertEqual(texts, self.calm(texts))

    def test_a_normal_line_still_tells_where_a_sentence_ends(self):
        self.assertEqual(['Hij zei', 'het al.', 'Toen ging hij.'], self.calm(['Hij zei', 'HET AL.', 'TOEN GING HIJ.']))

    def test_srt_text_keeps_numbers_timing_and_crlf(self):
        from a4kSubtitles.caption_case import calm_srt_text
        text = '1\r\n00:00:01,000 --> 00:00:02,000\r\n>> HALLO DAAR.\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\nTWEE REGELS\r\nHIER.\r\n'
        calmed, changed = calm_srt_text(text)
        self.assertEqual(2, changed)
        self.assertEqual('1\r\n00:00:01,000 --> 00:00:02,000\r\n- Hallo daar.\r\n\r\n'
                         '2\r\n00:00:03,000 --> 00:00:04,000\r\nTwee regels\r\nhier.\r\n', calmed)
        self.assertEqual(('1\n00:00:01,000 --> 00:00:02,000\nAl goed.\n', 0),
                         calm_srt_text('1\n00:00:01,000 --> 00:00:02,000\nAl goed.\n'))

    def test_a_chunk_can_continue_a_sentence_from_the_previous_chunk(self):
        from a4kSubtitles.caption_case import calm_srt_text, ends_sentence
        chunk = '1\n00:00:01,000 --> 00:00:02,000\nDONKER HET WAS.\n'
        self.assertIn('\nDonker het was.\n', calm_srt_text(chunk)[0])
        self.assertIn('\ndonker het was.\n', calm_srt_text(chunk, capitalize_first=False)[0])
        self.assertFalse(ends_sentence('IK DENK NIET DAT WE DOORHADDEN HOE'))
        self.assertTrue(ends_sentence('ZE KON NIET ADEMEN."'))

    def test_the_translator_is_told_to_drop_all_caps(self):
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'a4kSubtitles', 'lib', 'third_party',
                            'gptsubtrans', 'instructions.txt')
        with open(path, encoding='utf-8') as handle:
            instructions = handle.read().split('### retry_instructions')[0]
        self.assertIn('If the input is written in ALL CAPS', instructions)
