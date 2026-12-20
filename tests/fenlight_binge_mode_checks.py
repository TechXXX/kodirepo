"""Checks for tests/test_fenlight_binge_mode.py, run in a child process because they replace Kodi modules.

Usage: python3 tests/fenlight_binge_mode_checks.py <plugin.video.fenlight.patched/resources/lib>
"""
import sys
from unittest.mock import MagicMock
for m in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'): sys.modules[m] = MagicMock()
sys.modules['xbmc'].Player = type('Player', (object,), {'__init__': lambda self, *a, **k: None})
sys.modules['xbmc'].Monitor = type('Monitor', (object,), {'__init__': lambda self, *a, **k: None})
sys.modules['xbmcgui'].WindowXMLDialog = type('WindowXMLDialog', (object,), {'__init__': lambda self, *a, **k: None})
sys.path.insert(0, sys.argv[1])
from modules import player as P
from modules import localization as L
from caches import settings_cache as sc
import windows.base_window as bw

NOTES, SEEKS, WINDOWS, SET = [], [], [], {}
P.notification = lambda text, *a: NOTES.append(text)
P.logger = lambda _name, text: None
bw.open_window = lambda *a, **k: WINDOWS.append(k.get('segment_type')) or 'close'
P.st.introdb_enabled = lambda: True
P.st.introdb_skip_intro = lambda: SET['intro']
P.st.introdb_skip_recap = lambda: SET['recap']
P.st.introdb_binge_mode = lambda: SET['binge']
ok = True


def check(label, got, want):
	global ok; good = got == want; ok &= good
	print('%-4s %-60s %s' % ('OK' if good else 'FAIL', label, got))


def play(at, **settings):
	SET.update(settings)
	del NOTES[:], SEEKS[:], WINDOWS[:]
	player = P.FenLightPlayer.__new__(P.FenLightPlayer)
	player.introdb_lookup_done, player.playback_time_unstable, player.max_playback_time_seen = True, False, at
	player.introdb_segments = {'recap': {'start': 0, 'end': 55}, 'intro': {'start': 70, 'end': 110}}
	player.introdb_skip_state, player.curr_time, player.total_time, player.meta = {}, at, 2700.0, {}
	player.seekTime = lambda target: SEEKS.append(target)
	player.introdb_handle_skip_segments()
	return player


# 1. Binge mode skips a recap by itself, without a button, also with the skip buttons off
play(5, intro=False, recap=False, binge=True)
check('in the recap: seek past it', SEEKS, [56.0])
check('no skip button', WINDOWS, [])
check('message', NOTES, ['Samenvatting overgeslagen'])

# 2. ... and an intro; seeking back into it plays it
player = play(75, intro=False, recap=False, binge=True)
check('in the intro: seek past it', SEEKS, [111.0])
check('message', NOTES, ['Intro overgeslagen'])
del SEEKS[:]
player.curr_time = 80
player.introdb_handle_skip_segments()
check('seeking back into the intro does not skip it again', SEEKS, [])

# 3. Between segments nothing happens yet
play(60, intro=True, recap=True, binge=True)
check('between recap and intro: nothing', (SEEKS, WINDOWS), ([], []))

# 4. Binge mode off: the skip button as before
play(40, intro=True, recap=True, binge=False)
check('binge mode off: button, no seek', (WINDOWS, SEEKS), (['recap'], []))

# 5. The context menu toggle flips the setting and says the new state, in Dutch
STORE, TOASTS = {}, []
sc.get_setting = lambda k, f='': STORE.get(k.replace('fenlight.', ''), f)
sc.set_setting = lambda k, v: STORE.__setitem__(k, v)
sc.notification = lambda text, *a: TOASTS.append(text)
sc.toggle_binge_mode({})
check('toggle on', STORE, {'introdb.binge_mode': 'true'})
sc.toggle_binge_mode({})
check('toggle off', STORE, {'introdb.binge_mode': 'false'})
L.ui_language = lambda: 'nl'
check('Dutch menu label and messages', [L.localize(i) for i in ['Binge Mode'] + TOASTS],
	['Binge-modus', "Binge-modus aan: intro's en samenvattingen worden overgeslagen", 'Binge-modus uit'])
check('setting defaults to off', [d['setting_default'] for d in sc.default_settings if d['setting_id'] == 'introdb.binge_mode'], ['false'])

print('ALL OK' if ok else 'FAILED')
sys.exit(0 if ok else 1)
