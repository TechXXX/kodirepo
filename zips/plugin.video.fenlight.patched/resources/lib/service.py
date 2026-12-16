# -*- coding: utf-8 -*-
import xbmc, xbmcgui
import json
from threading import Thread

pause_services_prop = 'fenlight.pause_services'
current_skin_prop = 'fenlight.current_skin'
trakt_service_string = 'TraktMonitor Service Update %s - %s'
trakt_success_line_dict = {'success': 'Trakt Update Performed', 'no account': '(Unauthorized) Trakt Update Performed'}
update_string = 'Next Update in %s minutes...'
old_trakt_client_id = '1038ef327e86e7f6d39d80d2eb5479bff66dd8394e813c5e0e387af0f84d89fb'
old_aiostreams_elfhosted_host = 'aiostreams.elfhosted.com'
default_aiostreams_midnight_url = 'https://aiostreamsfortheweebsstable.midnightignite.me'

def logger(heading, function):
	xbmc.log('###%s###: %s' % (heading, function), 1)

host_windows = (10000, 1101, 1102, 1103, 1104)

def focusing_episode(window):
	# True while a show you just opened is still focusing its episode (set by the season list, at most 75 seconds).
	try:
		from time import time
		return 0 <= time() - float(window.getProperty('fenlight.focusing') or 0) <= 75
	except ValueError: return False

class SetAddonConstants:
	def run(self):
		logger('Fen Light Patched', 'SetAddonConstants Service Starting')
		import xbmcgui, xbmcaddon, xbmcvfs
		addon_object = xbmcaddon.Addon('plugin.video.fenlight.patched')
		self.window = xbmcgui.Window(10000)
		_info = addon_object.getAddonInfo
		addon_items = [('fenlight.addon_version', _info('version')),
					('fenlight.addon_path', _info('path')),
					('fenlight.addon_profile', xbmcvfs.translatePath(_info('profile'))),
					('fenlight.addon_icon', xbmcvfs.translatePath(_info('icon'))),
					('fenlight.addon_fanart', xbmcvfs.translatePath(_info('fanart')))]
		for item in addon_items: self.set_property(*item)
		return logger('Fen Light Patched', 'SetAddonConstants Service Finished')

	def set_property(self, prop, value):
		self.window.setProperty(prop, value)

class DatabaseMaintenance:
	def run(self):
		logger('Fen Light Patched', 'DatabaseMaintenance Service Starting')
		from caches.base_cache import make_databases
		make_databases()
		return logger('Fen Light Patched', 'DatabaseMaintenance Service Finished')

class TorBoxCleanup:
	def run(self):
		from apis.torbox_api import TorBoxAPI
		monitor = xbmc.Monitor()
		while not monitor.abortRequested():
			try: TorBoxAPI().retry_pending_cleanup()
			except Exception as exc: logger('Fen Light Patched', 'TorBox cleanup service failed: %s' % str(exc))
			monitor.waitForAbort(300)

class SyncSettings:
	def run(self):
		logger('Fen Light Patched', 'SyncSettings Service Starting')
		from caches.settings_cache import sync_settings
		sync_settings()
		try:
			from apis.trakt_api import sync_trakt_auth_state
			sync_trakt_auth_state()
		except: pass
		logger('Fen Light Patched', 'SyncSettings Service Finished')

class OnUpdateChanges:
	def run(self):
		logger('Fen Light Patched', 'OnUpdateChanges Service Starting')
		from caches.settings_cache import get_setting, set_setting
		try:
			migrations = (
				('disable_regular_tb_usenet_search', self.disable_regular_tb_usenet_search),
				('enable_digital_release_indicators_trakt_trending', self.enable_digital_release_indicators_trakt_trending),
				('refresh_addon_keys', self.refresh_addon_keys),
				('migrate_tb_usenet_aiostreams_url', self.migrate_tb_usenet_aiostreams_url),
				('default_ui_language_dutch', self.default_ui_language_dutch),
				('migrate_external_scraper_to_cocoscrapers', self.migrate_external_scraper_to_cocoscrapers),
				('always_resume_playback', self.always_resume_playback),
				('add_omgwtf_menu_items', self.add_omgwtf_menu_items)
			)
			for setting_id, migration in migrations:
				update_setting_id = 'updatechecks.%s' % setting_id
				if get_setting('fenlight.%s' % update_setting_id, 'false') == 'true': continue
				migration()
				set_setting(update_setting_id, 'true')
		except Exception as e: logger('Fen Light Patched', 'OnUpdateChanges Service Failed: %s' % str(e))
		return logger('Fen Light Patched', 'OnUpdateChanges Service Finished')

	def add_omgwtf_menu_items(self):
		from caches.navigator_cache import navigator_cache, main_menus
		for list_name in ('MovieList', 'TVShowList'):
			new_items = [i for i in main_menus[list_name] if i.get('action', '').startswith('omgwtf_')]
			navigator_cache.set_list(list_name, 'default', main_menus[list_name])
			edited = navigator_cache.get_list(list_name, 'edited')
			if not edited: continue
			actions = [i.get('action') for i in edited]
			missing = [i for i in new_items if i['action'] not in actions]
			if not missing: continue
			anchor = next((n for n, i in enumerate(edited) if i.get('action', '').endswith('_trending_recent')), None)
			if anchor is None: anchor = next((n for n, i in enumerate(edited) if i.get('action', '').endswith('_trending')), -1)
			position = anchor + 1 if anchor >= 0 else len(edited)
			edited[position:position] = missing
			navigator_cache.set_list(list_name, 'edited', edited)
		logger('Fen Light Patched', 'Omgwtf Today/Week added to the Movies and TV Shows menus.')

	def disable_regular_tb_usenet_search(self):
		from caches.settings_cache import set_setting
		set_setting('tb.usenet_search.movies', 'false')
		set_setting('tb.usenet_search.episodes', 'false')
		logger('Fen Light Patched', 'Regular TorBox Usenet Search disabled; no-results retry setting unchanged.')

	def refresh_addon_keys(self):
		from caches.settings_cache import get_setting, set_setting, restore_setting_default
		current_trakt_client = (get_setting('fenlight.trakt.client') or '').lower()
		if current_trakt_client != old_trakt_client_id: return
		from caches.trakt_cache import clear_all_trakt_cache_data
		from modules import kodi_utils
		restore_setting_default({'silent': 'true', 'setting_id': 'trakt.client'})
		restore_setting_default({'silent': 'true', 'setting_id': 'trakt.secret'})
		setting_resets = (
			('trakt.user', 'empty_setting'),
			('trakt.expires', ''),
			('trakt.token', ''),
			('trakt.refresh', ''),
			('trakt.next_daily_clear', '0'),
			('trakt.auth_state', 'not_authorized'),
			('trakt.auth_state_display_name', 'Not Authorized'),
			('watched_indicators', '0')
		)
		for setting_id, value in setting_resets: set_setting(setting_id, value)
		clear_all_trakt_cache_data(silent=True, refresh=False)
		logger('Fen Light Patched', 'Old Trakt client ID detected. Trakt credentials reset; reauthorization required.')
		kodi_utils.ok_dialog(
			heading='Trakt Credentials Reset',
			text='Fen Light Patched has replaced an old Trakt app key with the current default.[CR][CR]Please re-authorize your Trakt account.'
		)

	def migrate_tb_usenet_aiostreams_url(self):
		from urllib.parse import urlsplit
		from caches.settings_cache import get_setting, set_setting
		current_url = (get_setting('fenlight.tb.usenet_search.aiostreams_manifest', '') or '').strip()
		if not current_url: return
		try:
			test_url = current_url
			if test_url.startswith('stremio://'): test_url = 'https://%s' % test_url.split('://', 1)[1]
			elif test_url.startswith('://'): test_url = 'https%s' % test_url
			elif test_url.startswith('aiostreams.'): test_url = 'https://%s' % test_url
			host = urlsplit(test_url).netloc.lower()
			if host != old_aiostreams_elfhosted_host: return
			set_setting('tb.usenet_search.aiostreams_manifest', default_aiostreams_midnight_url)
			logger('Fen Light Patched', 'TorBox Usenet AIOStreams URL migrated from ElfHosted public instance to Midnight.')
		except Exception as e:
			logger('Fen Light Patched', 'TorBox Usenet AIOStreams URL migration failed: %s' % str(e))

	def default_ui_language_dutch(self):
		from caches.settings_cache import set_setting
		set_setting('ui_language', 'nl')
		logger('Fen Light Patched', 'Default UI language set to Dutch')

	def migrate_external_scraper_to_cocoscrapers(self):
		from caches.settings_cache import get_setting, set_setting
		current_module = get_setting('fenlight.external_scraper.module', '')
		if current_module != 'script.module.magneto': return
		try:
			import xbmcaddon
			xbmcaddon.Addon('script.module.cocoscrapers')
		except Exception as e:
			raise Exception('CocoScrapers module unavailable: %s' % str(e))
		set_setting('external_scraper.module', 'script.module.cocoscrapers')
		set_setting('external_scraper.name', 'CocoScrapers Module')
		logger('Fen Light Patched', 'External scraper migrated from Magneto to CocoScrapers.')

	def always_resume_playback(self):
		from caches.settings_cache import get_setting, set_setting
		for media_type in ('movie', 'episode'):
			setting_id = 'auto_resume_%s' % media_type
			if get_setting('fenlight.%s' % setting_id) != '1': set_setting(setting_id, '1')
		for setting_id in ('myvideos.selectaction', 'myvideos.playaction'):
			try:
				request = {'jsonrpc': '2.0', 'method': 'Settings.SetSettingValue',
					'params': {'setting': setting_id, 'value': 2}, 'id': 1}
				response = json.loads(xbmc.executeJSONRPC(json.dumps(request)))
				if response.get('result') not in (True, 'OK'):
					logger('Fen Light Patched', 'Kodi resume setting %s skipped: %s' % (setting_id, response.get('error', response)))
			except Exception as e:
				logger('Fen Light Patched', 'Kodi resume setting %s skipped: %s' % (setting_id, str(e)))
		logger('Fen Light Patched', 'Fen resume settings set to Always.')

	def enable_digital_release_indicators_trakt_trending(self):
		from caches.settings_cache import set_setting
		set_setting('digital_release_indicators_trakt_trending', 'true')
		logger('Fen Light Patched', 'Digital release indicators for Trakt Trending enabled by update.')

class CustomFonts:
	def run(self):
		logger('Fen Light Patched', 'CustomFonts Service Starting')
		from windows.base_window import FontUtils
		monitor, player, window = xbmc.Monitor(), xbmc.Player(), xbmcgui.Window(10000)
		wait_for_abort, is_playing = monitor.waitForAbort, player.isPlayingVideo
		window.clearProperty(current_skin_prop)
		font_utils = FontUtils()
		while not monitor.abortRequested():
			font_utils.execute_custom_fonts()
			if window.getProperty(pause_services_prop) == 'true' or is_playing(): sleep = 20
			else: sleep = 10
			wait_for_abort(sleep)
		try: del monitor
		except: pass
		try: del player
		except: pass
		return logger('Fen Light Patched', 'CustomFonts Service Finished')

class TraktMonitor:
	def run(self):
		logger('Fen Light Patched', 'TraktMonitor Service Starting')
		from apis.trakt_api import trakt_sync_activities
		from caches.settings_cache import get_setting
		from modules.kodi_utils import run_plugin
		from modules.settings import trakt_sync_interval
		monitor, player, window = xbmc.Monitor(), xbmc.Player(), xbmcgui.Window(10000)
		wait_for_abort, is_playing = monitor.waitForAbort, player.isPlayingVideo
		while not monitor.abortRequested():
			while is_playing() or window.getProperty(pause_services_prop) == 'true': wait_for_abort(10)
			wait_time = 1800
			try:
				sync_interval, wait_time = trakt_sync_interval()
				next_update_string = update_string % sync_interval
				status = trakt_sync_activities()
				if status == 'failed': logger('Fen Light Patched', trakt_service_string % ('Failed. Error from Trakt', next_update_string))
				else:
					if status in ('success', 'no account'): logger('Fen Light Patched', trakt_service_string % ('Success. %s' % trakt_success_line_dict[status], next_update_string))
					elif status == 'partial': logger('Fen Light Patched', trakt_service_string % ('Partial. Some Trakt data could not be fetched, retrying next update', next_update_string))
					else: logger('Fen Light Patched', trakt_service_string % ('Success. No Changes Needed', next_update_string))# 'not needed'
					if status == 'success' and get_setting('fenlight.trakt.refresh_widgets', 'false') == 'true':
						# A refresh now would reload the show you are opening and queue every home row ahead of its episodes.
						waited = 0
						while focusing_episode(window) and waited < 80 and not monitor.abortRequested():
							wait_for_abort(1)
							waited += 1
						run_plugin({'mode': 'kodi_refresh'})
			except Exception as e: logger('Fen Light Patched', trakt_service_string % ('Failed', 'The following Error Occured: %s' % str(e)))
			wait_for_abort(wait_time)
		try: del monitor
		except: pass
		try: del player
		except: pass
		return logger('Fen Light Patched', 'TraktMonitor Service Finished')

class WidgetRefresher:
	def run(self):
		logger('Fen Light Patched', 'WidgetRefresher Service Starting')
		from time import time
		from caches.settings_cache import get_setting
		from modules.kodi_utils import home, run_plugin
		monitor, player = xbmc.Monitor(), xbmc.Player()
		wait_for_abort, self.is_playing = monitor.waitForAbort, player.isPlayingVideo
		self.window = xbmcgui.Window(10000)
		self.get_setting = get_setting
		self.home = home
		self.window.setProperty('fenlight.refresh_widgets', 'true')
		self.set_next_refresh(time())
		wait_for_abort(20)
		while not monitor.abortRequested():
			try:
				wait_for_abort(10)
				self.window.clearProperty('fenlight.refresh_widgets')
				offset = int(self.get_setting('fenlight.widget_refresh_timer', '60'))
				if offset != self.offset:
					self.set_next_refresh(time())
					continue
				if self.condition_check(): continue
				if self.next_refresh < time():
					run_plugin({'mode': 'refresh_widgets', 'show_notification': self.get_setting('fenlight.widget_refresh_notification', 'false')}, block=True)
					logger('Fen Light Patched', 'WidgetRefresher Service - Widgets Refreshed')
					self.set_next_refresh(time())
			except: pass
		try: del monitor
		except: pass
		try: del player
		except: pass
		return logger('Fen Light Patched', 'WidgetRefresher Service Finished')

	def condition_check(self):
		if not self.home(): return True
		if self.next_refresh == None or self.is_playing() or self.window.getProperty(pause_services_prop) == 'true': return True
		if self.window.getProperty('fenlight.window_loaded') == 'true': return True 
		try:
			window_stack = json.loads(self.window.getProperty('fenlight.window_stack'))
			if window_stack or window_stack == []: return True
		except: pass
		return False

	def set_next_refresh(self, _time):
		self.offset = int(self.get_setting('fenlight.widget_refresh_timer', '60'))
		if self.offset: self.next_refresh = _time + (self.offset*60)
		else: self.next_refresh = None

class Prefetcher:
	# Warms the cache for the home screen widgets (TV Shows) and the Movies hub widgets, so opening them or their next page is instant.
	# Order: TV trending, TV in progress, movies trending, movies in progress, then the other widgets of the section that has focus,
	# then the other widgets of the other section. Every widget gets its first page and, when there is one, its second page.
	first_delay, repeat_delay, request_timeout = 40, 3300, 180
	sections = (('TV Shows', 'skinvariables-shortcut-homewidgets.json', 10000, 'build_tvshow_list', ('trakt_tv_trending', 'in_progress_tvshows')),
				('Movies', 'skinvariables-shortcut-1102widgets.json', 1102, 'build_movie_list', ('trakt_movies_trending', 'in_progress_movies')))

	def run(self):
		logger('Fen Light Patched', 'Prefetcher Service Starting')
		self.monitor, self.player, self.window = xbmc.Monitor(), xbmc.Player(), xbmcgui.Window(10000)
		self.counter = 0
		if self.monitor.waitForAbort(self.first_delay): return
		while not self.monitor.abortRequested():
			try: self.run_pass()
			except Exception as e: logger('Fen Light Patched', 'Prefetcher pass failed: %s' % str(e))
			if self.monitor.waitForAbort(self.repeat_delay): break
		return logger('Fen Light Patched', 'Prefetcher Service Finished')

	def load_widgets(self, node_file, mode):
		import os
		from urllib.parse import urlparse, parse_qsl
		import xbmcvfs
		path = xbmcvfs.translatePath('special://profile/addon_data/script.skinvariables/nodes/%s/%s' % (xbmc.getSkinDir(), node_file))
		if not os.path.exists(path): return []
		with open(path, 'r', encoding='utf-8') as f: data = json.load(f)
		widgets = []
		for item in data if isinstance(data, list) else []:
			try:
				if item.get('disabled') or not item.get('path'): continue
				url = urlparse(item['path'])
				if url.scheme != 'plugin' or url.netloc != 'plugin.video.fenlight.patched': continue
				params = dict(parse_qsl(url.query))
				if params.get('mode') != mode or not params.get('action'): continue
				widgets.append((item.get('label') or params.get('name') or params['action'], params))
			except: pass
		return widgets

	def build_queue(self):
		try: current = xbmcgui.getCurrentWindowId()
		except: current = 10000
		loaded = []
		for name, node_file, window_id, mode, priority_actions in self.sections:
			try: loaded.append((name, window_id, priority_actions, self.load_widgets(node_file, mode)))
			except Exception as e: logger('Fen Light Patched', 'Prefetcher could not read %s widgets: %s' % (name, str(e)))
		queue, seen = [], set()
		def add(widget_name, params):
			key = tuple(sorted(params.items()))
			if key in seen: return
			seen.add(key)
			queue.append((widget_name, params))
		# 1. The two priority widgets of each section, TV Shows before Movies
		for _, _, priority_actions, widgets in loaded:
			for action in priority_actions:
				for widget_name, params in widgets:
					if params['action'] == action: add(widget_name, params)
		priority_count = len(queue)
		# 2. Everything else: the focused section first (Movies when its hub is open, TV Shows otherwise), then the other one
		for _, window_id, _, widgets in sorted(loaded, key=lambda i: 0 if i[1] == current else 1):
			for widget_name, params in widgets: add(widget_name, params)
		return queue, priority_count

	def busy(self):
		from time import time
		if self.player.isPlayingVideo():
			self.played_at = time()
			return True
		# After playback Kodi reloads every home row; let those (and a show you open next) go first.
		if time() - getattr(self, 'played_at', 0) < 60: return True
		return self.window.getProperty(pause_services_prop) == 'true' or focusing_episode(self.window)

	def run_pass(self):
		from time import time
		queue, priority_count = self.build_queue()
		if not queue: return
		started = time()
		logger('Fen Light Patched', 'Prefetcher pass starting: %d widgets' % len(queue))
		# Small batches keep the pass responsive to playback and shutdown, and each batch is a single add-on process.
		priority, rest = queue[:priority_count], queue[priority_count:]
		batches = [priority[i:i + 2] for i in range(0, len(priority), 2)] + [rest[i:i + 4] for i in range(0, len(rest), 4)]
		for batch in batches:
			while self.busy():
				if self.monitor.waitForAbort(10): return
			if self.monitor.abortRequested(): return
			if not self.wait_for_quiet(): return
			if not self.run_batch(batch): return
		logger('Fen Light Patched', 'Prefetcher pass finished: %d widgets in %.1fs' % (len(queue), time() - started))

	def wait_for_quiet(self):
		# Browsing comes first: while widgets are being built for you (a widget started in the last 8 seconds), hold the prefetch back.
		from time import time
		waited = 0
		while waited < 60:
			try: last_activity = float(self.window.getProperty('fenlight.last_activity') or 0)
			except ValueError: last_activity = 0
			if time() - last_activity > 8: return True
			if self.monitor.waitForAbort(1): return False
			waited += 1
		return True

	def run_batch(self, batch):
		from urllib.parse import urlencode
		self.counter += 1
		token = str(self.counter)
		self.window.clearProperty('fenlight.prefetch_done')
		request = {'mode': 'prefetch_batch', 'prefetch_token': token, 'queue': json.dumps([params for _, params in batch])}
		xbmc.executebuiltin('RunPlugin(plugin://plugin.video.fenlight.patched/?%s)' % urlencode(request))
		waited = 0.0
		while self.window.getProperty('fenlight.prefetch_done') != token:
			if self.monitor.waitForAbort(0.1): return False
			waited += 0.1
			if waited > self.request_timeout:
				logger('Fen Light Patched', 'Prefetcher gave up on batch "%s" after %ds' % (', '.join(i[0] for i in batch), self.request_timeout))
				return True
		return True

class WidgetRecovery:
	# Home rows answered with a placeholder while a show was focusing its episode (see modules/widget_gate.py) are reloaded
	# as soon as you are back on the home screen or a hub.
	def run(self):
		monitor, player, window = xbmc.Monitor(), xbmc.Player(), xbmcgui.Window(10000)
		while not monitor.waitForAbort(0.5):
			try:
				if window.getProperty('fenlight.widgets_skipped') != 'true': continue
				# Kodi reloads every home row itself when playback starts or stops, placeholders included.
				if player.isPlaying():
					window.clearProperty('fenlight.widgets_skipped')
					continue
				if focusing_episode(window) or xbmcgui.getCurrentWindowId() not in host_windows: continue
				window.clearProperty('fenlight.widgets_skipped')
				logger('Fen Light Patched', 'Back on the home screen: reloading the rows skipped while focusing an episode')
				xbmc.executebuiltin('UpdateLibrary(video,special://skin/foo)')
			except: pass

class DatabaseGuard:
	# Checks the add-on databases, rebuilds damaged caches, backs up the data databases once a day and restores a damaged one.
	first_delay, repeat_delay = 25, 6 * 3600

	def run(self):
		logger('Fen Light Patched', 'DatabaseGuard Service Starting')
		monitor = xbmc.Monitor()
		if monitor.waitForAbort(self.first_delay): return
		while not monitor.abortRequested():
			try: self.run_pass(monitor)
			except Exception as e: logger('Fen Light Patched', 'DatabaseGuard pass failed: %s' % str(e))
			if monitor.waitForAbort(self.repeat_delay): break
		return logger('Fen Light Patched', 'DatabaseGuard Service Finished')

	def run_pass(self, monitor, repair=False):
		import os, xbmcvfs
		from time import time
		from caches import base_cache, database_guard
		started = time()
		backups_dir = os.path.join(xbmcvfs.translatePath(base_cache.userdata_path), 'database_backups')
		def notify(message): xbmcgui.Dialog().notification('Fen Light Patched', message, xbmcgui.NOTIFICATION_WARNING, 6000)
		repaired = database_guard.run_pass(base_cache.database_locations, backups_dir, monitor.waitForAbort,
										lambda message: logger('Fen Light Patched', message), notify, base_cache.make_database, repair=repair,
										required_tables=base_cache.integrity_check)
		if repaired is None:
			logger('Fen Light Patched', 'Database startup stopped to protect damaged files')
			return False
		logger('Fen Light Patched', 'DatabaseGuard pass finished in %.1fs%s' % (time() - started, ', repaired %s' % ', '.join(repaired) if repaired else ''))
		return True

class UsenetStreamServer:
	def run(self):
		# Direct Usenet (NNTP) streaming: a local server on 127.0.0.1 that only
		# opens NNTP connections when a Usenet source plays.
		try:
			from usenet.fen import start_service
			start_service()
		except Exception as exc: logger('Fen Light Patched', 'Usenet stream server failed to start: %s' % exc)

class FamilyCheckIn:
	def run(self):
		# A device linked to the DutchTech family asks for signed remote commands, a minute
		# after Kodi starts and then every few hours, never while something plays (it tries
		# again ten minutes later). Unlinked devices never call out.
		monitor = xbmc.Monitor()
		if monitor.waitForAbort(60): return
		while not monitor.abortRequested():
			try:
				from apis.family_api import family_token, check_in, CHECK_IN_SECONDS, PLAYING_RETRY_SECONDS
				if xbmc.Player().isPlaying(): wait = PLAYING_RETRY_SECONDS   # never during playback
				else:
					if family_token(): check_in()
					wait = CHECK_IN_SECONDS
			except Exception as exc:
				logger('Fen Light Patched', 'Family check-in failed: %s' % exc)
				wait = 3600
			if monitor.waitForAbort(wait): return

class AutoStart:
	def run(self):
		logger('Fen Light Patched', 'AutoStart Service Starting')
		from modules.settings import auto_start_fenlight
		if auto_start_fenlight():
			from modules.kodi_utils import run_addon
			run_addon()
		return logger('Fen Light Patched', 'AutoStart Service Finished')

class FenLightMonitor(xbmc.Monitor):
	def __init__ (self):
		xbmc.Monitor.__init__(self)
		self.startServices()

	def startServices(self):
		SetAddonConstants().run()
		guard = DatabaseGuard()
		try:
			if not guard.run_pass(self, repair=True): return
			if self.abortRequested(): return
			DatabaseMaintenance().run()
			SyncSettings().run()
		except Exception as exc:
			logger('Fen Light Patched', 'Database startup failed: %s' % exc)
			xbmcgui.Dialog().notification('Fen Light Patched', 'Database startup failed. Check the Kodi log.', xbmcgui.NOTIFICATION_WARNING, 6000)
			return
		OnUpdateChanges().run()
		Thread(target=TorBoxCleanup().run).start()
		Thread(target=CustomFonts().run).start()
		Thread(target=TraktMonitor().run).start()
		Thread(target=WidgetRefresher().run).start()
		Thread(target=Prefetcher().run).start()
		Thread(target=WidgetRecovery().run).start()
		Thread(target=guard.run).start()
		Thread(target=UsenetStreamServer().run).start()
		Thread(target=FamilyCheckIn().run).start()
		AutoStart().run()

	def onNotification(self, sender, method, data):
		if method in ('GUI.OnScreensaverActivated', 'System.OnSleep'):
			xbmcgui.Window(10000).setProperty(pause_services_prop, 'true')
			logger('OnNotificationActions', 'PAUSING Fen Light Patched Services Due to Device Sleep')
		elif method in ('GUI.OnScreensaverDeactivated', 'System.OnWake'):
			xbmcgui.Window(10000).clearProperty(pause_services_prop)
			logger('OnNotificationActions', 'UNPAUSING Fen Light Patched Services Due to Device Awake')

logger('Fen Light Patched', 'Main Monitor Service Starting')
FenLightMonitor().waitForAbort()
try:
	from usenet.fen import stop_service
	stop_service()
except Exception: pass
logger('Fen Light Patched', 'Main Monitor Service Finished')
