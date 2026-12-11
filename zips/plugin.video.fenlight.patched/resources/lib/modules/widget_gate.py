# -*- coding: utf-8 -*-
# While a show you opened is focusing its episode, Kodi still has home screen rows queued (a playback start or stop reloads all
# of them) and runs them in the same three-slot queue as the season's episode row. Those rows are answered at once with a
# placeholder, so the episode row is not stuck behind them. Kodi reloads every row on the next playback start or stop; when you
# go back to the home screen before that, the service reloads them (see WidgetRecovery in service.py).
import sys
import xbmc, xbmcgui
from time import time

host_windows = (10000, 1101, 1102, 1103, 1104)
focus_limit = 75

def focusing(window=None):
	try: return 0 <= time() - float((window or xbmcgui.Window(10000)).getProperty('fenlight.focusing') or 0) <= focus_limit
	except ValueError: return False

def should_skip(query):
	if 'mode=build_tvshow_list' not in query and 'mode=build_movie_list' not in query: return False
	window = xbmcgui.Window(10000)
	try: started = float(window.getProperty('fenlight.focusing') or 0)
	except ValueError: return False
	elapsed = time() - started
	if not 0 <= elapsed <= focus_limit: return False
	if xbmcgui.getCurrentWindowId() in host_windows: return False
	# A key pressed since the show opened (back, a menu) means this request may be you opening a list: build it.
	idle_needed = int(elapsed) - 1
	if idle_needed >= 1 and not xbmc.getCondVisibility('System.IdleTime(%d)' % idle_needed): return False
	return True

def answer_placeholder(handle, query):
	import xbmcplugin
	listitem = xbmcgui.ListItem(' ', offscreen=True)
	# The video tag matters: Kodi only reloads a row on a library refresh when it holds video items.
	listitem.getVideoInfoTag().setMediaType('tvshow' if 'build_tvshow_list' in query else 'movie')
	xbmcplugin.addDirectoryItem(handle, 'plugin://plugin.video.fenlight.patched/?mode=kodi_refresh', listitem, False)
	xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
	xbmcgui.Window(10000).setProperty('fenlight.widgets_skipped', 'true')
	xbmc.log('###Fen Light Patched###: Widget skipped while focusing an episode: %s' % query[:160], 1)

def skip_if_focusing():
	query = sys.argv[2] if len(sys.argv) > 2 else ''
	if not should_skip(query): return False
	answer_placeholder(int(sys.argv[1]), query)
	return True
