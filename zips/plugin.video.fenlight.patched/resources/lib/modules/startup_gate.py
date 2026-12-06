# -*- coding: utf-8 -*-
# The skin can hold back all but the four most important home rows at startup (trending and in progress, for shows
# and movies) so those load first. This tells the skin when they are all on screen, so it can release the rest.
from modules import kodi_utils

PRIORITY_ACTIONS = ('trakt_tv_trending', 'in_progress_tvshows', 'trakt_movies_trending', 'in_progress_movies')
ready_prefix, released_prop = 'fenlight.startup_ready.', 'fenlight.startup_gate_released'

def mark_ready(action):
	try:
		if action not in PRIORITY_ACTIONS: return
		kodi_utils.set_property(ready_prefix + action, 'true')
		if kodi_utils.get_property(released_prop) == 'true': return
		if all(kodi_utils.get_property(ready_prefix + i) == 'true' for i in PRIORITY_ACTIONS):
			kodi_utils.set_property(released_prop, 'true')
			kodi_utils.execute_builtin('ClearProperty(WidgetGate,1198)')
			kodi_utils.logger('Fen Light Patched', 'Startup gate released: the four priority widgets are loaded')
	except: pass
