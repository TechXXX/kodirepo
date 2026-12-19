"""Checks for tests/test_fenlight_subtitle_skip.py, run in a child process because they replace Kodi modules.

Usage: python3 tests/fenlight_subtitle_skip_checks.py <plugin.video.fenlight.patched/resources/lib>
"""
import json
import sys
from unittest.mock import MagicMock
for m in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'): sys.modules[m] = MagicMock()
sys.modules['xbmc'].Player = type('Player', (object,), {'__init__': lambda self, *a, **k: None})
sys.modules['xbmc'].Monitor = type('Monitor', (object,), {'__init__': lambda self, *a, **k: None})
sys.modules['xbmcgui'].WindowXMLDialog = type('WindowXMLDialog', (object,), {'__init__': lambda self, *a, **k: None})
sys.path.insert(0, sys.argv[1])
from modules import player as P

PROPS, NOTES, LOG = {}, [], []
P.ku.get_property = lambda k: PROPS.get(k, '')
P.clear_property = lambda k: PROPS.pop(k, None)
P.notification = lambda text, *a: NOTES.append(text)
P.logger = lambda _name, text: LOG.append(text)
CLOCK = [100.0]
P.monotonic = lambda: CLOCK[0]
ok = True


def check(label, got, want):
	global ok; good = got == want; ok &= good
	print('%-4s %-70s %s' % ('OK' if good else 'FAIL', label, got))


class FakeSources(object):
	def __init__(self, left=3, skips=0):
		self.sources_left, self.subtitle_source_skips = left, skips
		self.playback_percent, self.force_start_over = 12.5, True
		self.playback_successful, self.cancel_all_playback = True, False
		self.progress_dialog, self.resolve_windows = 'deleted', 0

	def _make_resolve_dialog(self):
		self.resolve_windows += 1
		self.progress_dialog = 'resolve window'


def make_player(url='https://cdn.example/dld/abc', sources=None, playing=None):
	player = P.FenLightPlayer.__new__(P.FenLightPlayer)
	player.url, player.sources_object, player.playing_filename = url, sources or FakeSources(), 'Show.S04E03.MVO.Russia.mkv'
	player.subtitle_skip_done, player.subtitle_skip_started = False, CLOCK[0]
	player.playback_successful, player.cancel_all_playback = True, False
	player.stopped = False
	player.getPlayingFile = lambda: playing or url
	player.getTime, player.getTotalTime = lambda: 780.0, lambda: 3120.0
	player.clear_playback_properties = lambda: None
	player.stop = lambda: setattr(player, 'stopped', True)
	return player


def request(url='https://cdn.example/dld/abc'):
	PROPS[P.subtitle_skip_prop] = json.dumps({'playback_url': url, 'reason': 'dutch_subtitle_does_not_fit_russian_only_release',
		'embedded_subtitles': ['rus'], 'time': 1})


# 1. No request: playback goes on, and keeps checking
player = make_player()
check('no request: no skip', player.check_subtitle_source_skip(), False)
check('no request: still watching for one', player.subtitle_skip_done, False)

# 2. A request for this source with a next source: skip, resume where playback was
request(); sources = FakeSources(left=3); player = make_player(sources=sources)
check('request for this source: skip', player.check_subtitle_source_skip(), True)
check('playback stopped', player.stopped, True)
check('source loop told this source failed, not cancelled', (sources.playback_successful, sources.cancel_all_playback), (False, False))
check('resolve window reopened for the next source', (sources.resolve_windows, sources.progress_dialog), (1, 'resolve window'))
check('next source resumes at 25% (780 of 3120 s), no start-over', (sources.playback_percent, sources.force_start_over), (25.0, False))
check('skip counted', sources.subtitle_source_skips, 1)
check('request cleared', P.subtitle_skip_prop in PROPS, False)
check('viewer told', NOTES[-1], 'Skipping source: the Dutch subtitle does not fit')

# 3. The request may name Kodi's playing file instead of Fen's URL
request('https://cdn.example/direct.mkv'); player = make_player(playing='https://cdn.example/direct.mkv')
check('request for the playing file: skip', player.check_subtitle_source_skip(), True)

# 4. A request for another playback is ignored and cleared
request('https://cdn.example/dld/other'); player = make_player()
check('request for another playback: no skip', player.check_subtitle_source_skip(), False)
check('stale request cleared', P.subtitle_skip_prop in PROPS, False)
check('still watching for a request for this source', player.subtitle_skip_done, False)

# 5. No next source, or two skips already: keep playing this one
for label, sources in (('last source', FakeSources(left=0)), ('two skips already', FakeSources(skips=2))):
	request(); player = make_player(sources=sources)
	check('%s: keep playing' % label, (player.check_subtitle_source_skip(), player.stopped, sources.resolve_windows), (False, False, 0))
	check('%s: decided once' % label, player.subtitle_skip_done, True)

# 6. A verdict after the window is ignored
request(); player = make_player(); CLOCK[0] += P.subtitle_skip_window_seconds + 1
check('request after the window: no skip', player.check_subtitle_source_skip(), False)
check('request after the window: left for the next source to clear', P.subtitle_skip_prop in PROPS, True)

# 6. The IntroDB skip button closes as soon as a4k asks for the next source
from windows import intro_skip as I
I.get_property = lambda k: PROPS.get(k, '')
check('button watches the same property as the player', I.subtitle_skip_prop, P.subtitle_skip_prop)
button = I.IntroSkip.__new__(I.IntroSkip)
button.closed, button.start_time, button.end_time = False, 10.0, 60.0
looks = []
button.player = MagicMock()
button.player.isPlayingVideo.return_value = True
button.player.getTime.return_value = 20.0
button.close = lambda: looks.append('closed')


def nap(_ms):
	looks.append('nap')
	if looks.count('nap') == 2: request()
	if looks.count('nap') > 10: button.closed = True
button.sleep = nap
PROPS.clear()
button.monitor()
check('button closed after the request, not at the segment end', looks, ['nap', 'nap', 'closed'])
check('button leaves the request for the player', P.subtitle_skip_prop in PROPS, True)

print('ALL OK' if ok else 'SOME FAILED')
