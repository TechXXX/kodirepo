"""Playback that stops during a subtitle pass must not end the service (2026-12-14)."""
from __future__ import absolute_import

import types
import unittest
from unittest import mock

from service_fakes import Monitor, make_ctx

from a4kSubtitles import selector_handoff as selector
from a4kSubtitles import service


class CurrentPlayingUrlTest(unittest.TestCase):
    def test_no_url_instead_of_an_error_when_kodi_plays_nothing(self):
        ctx = make_ctx()
        xbmc = ctx.core.kodi.xbmc
        player = types.SimpleNamespace(getPlayingFile=mock.Mock(side_effect=RuntimeError('Kodi is not playing any file')))
        with mock.patch.object(xbmc, 'getInfoLabel', return_value=''), \
                mock.patch.object(xbmc, 'Player', return_value=player):
            self.assertEqual('', selector.current_playing_url(ctx.core))
            self.assertEqual('', selector.direct_playback_url(ctx.core))


class ServiceSurvivesPassErrorTest(unittest.TestCase):
    def test_an_error_in_one_subtitle_pass_keeps_the_poll_loop_running(self):
        ctx = make_ctx()
        ctx.core.kodi.monitor = Monitor(polls=8)
        clock = {'now': 1000.0}

        def tick():
            clock['now'] += 1.0
            return clock['now']
        ctx.core.time = types.SimpleNamespace(time=tick)
        ctx.core.shutil = types.SimpleNamespace(rmtree=lambda *_a, **_k: None)
        with mock.patch.object(service, 'attach_runtime_subtitle',
                               side_effect=RuntimeError('Kodi is not playing any file')) as attach:
            service.start(ctx.api)  # used to raise and end the service
        self.assertEqual(1, attach.call_count)  # the failed video is not retried every second
        self.assertIn('Subtitle pass failed for this video, service keeps running', ctx.core.logger.text())


if __name__ == '__main__':
    unittest.main()
