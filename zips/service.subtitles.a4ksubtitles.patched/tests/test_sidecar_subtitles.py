"""Subtitle files that came with the video (Fen's `subs.sidecar_subtitles` hand-off)."""
from __future__ import absolute_import

import json
import os
import unittest
from unittest import mock

from service_fakes import make_ctx

from a4kSubtitles import selector_handoff as selector
from a4kSubtitles import subtitle_attach

VIDEO_URL = 'https://example.test/Show.S01E01.1080p.WEB-DL-GRP.mkv'
LINES = ''.join('%d\n00:00:%02d,000 --> 00:00:%02d,500\nLine %d\n\n' % (i + 1, i, i, i) for i in range(1, 40))


def sidecar_ctx(language, playback_url=VIDEO_URL):
    ctx = make_ctx()
    path = os.path.join(ctx.core.utils.temp_dir, '..', 'fen-%s.srt' % language)
    path = os.path.abspath(path)
    with open(path, 'w') as handle:
        handle.write(LINES)
    ctx.core.kodi.properties[selector.sidecar_subtitles_prop] = json.dumps({
        'playback_url': playback_url,
        'subtitles': [{'path': path, 'language': language, 'name': 'Release.%s.srt' % language, 'origin': 'torrent'}]})
    return ctx


class SidecarHandoffTest(unittest.TestCase):
    def test_only_the_video_playing_now_gets_its_sidecar(self):
        self.assertIsNotNone(selector.sidecar_subtitle(sidecar_ctx('English').core, 'English'))
        self.assertIsNotNone(selector.sidecar_subtitle(sidecar_ctx('English', VIDEO_URL + '|User-Agent=x').core, 'English'))
        self.assertIsNone(selector.sidecar_subtitle(sidecar_ctx('English', 'https://example.test/other.mkv').core, 'English'))
        self.assertIsNone(selector.sidecar_subtitle(sidecar_ctx('English').core, 'Dutch'))

    def test_english_sidecar_is_ai_translated_after_the_runtime_search(self):
        ctx = sidecar_ctx('English')
        with mock.patch.object(subtitle_attach, 'translate_and_attach_subfile', return_value=True) as translate, \
                mock.patch.object(subtitle_attach, 'translate_embedded_live') as embedded:
            subtitle_attach.attach_runtime_subtitle(ctx, True, 'OpenAI', 'k', 'm')
        args = translate.call_args[0]
        self.assertTrue(args[1].startswith(ctx.core.utils.temp_dir) and args[1].endswith('.en.srt'))
        self.assertEqual(('Dutch', 'OpenAI', 'k', 'm', "English subtitle that came with the video", 'sidecar_english_full', True), args[2:9])
        self.assertEqual('English', args[9][1])
        embedded.assert_not_called()

    def test_english_sidecar_is_left_without_ai(self):
        ctx = sidecar_ctx('English')
        with mock.patch.object(subtitle_attach, 'translate_and_attach_subfile') as translate:
            subtitle_attach.attach_runtime_subtitle(ctx, False, '', '', '')
        translate.assert_not_called()

    def test_dutch_sidecar_kodi_did_not_select_is_attached_before_the_selector(self):
        ctx = sidecar_ctx('Dutch')
        with mock.patch.object(subtitle_attach, 'start_background_subtitle_sync') as sync, \
                mock.patch.object(selector, 'forced_subtitle_result') as forced:
            subtitle_attach.attach_runtime_subtitle(ctx, True, 'OpenAI', 'k', 'm')
        self.assertTrue(ctx.core.kodi.attached[-1].endswith('.nl.srt'))
        self.assertTrue(ctx.state.attached_subtitle_active)
        sync.assert_called_once()
        forced.assert_not_called()


if __name__ == '__main__':
    unittest.main()
