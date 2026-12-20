# -*- coding: utf-8 -*-
import sys
from time import time
from modules import meta_lists
from modules import kodi_utils, settings, startup_gate
from modules.metadata import tvshow_meta, content_descriptors
from modules.utils import manual_function_import, get_datetime, make_thread_list_enumerate, make_thread_list_multi_arg, get_current_timestamp, paginate_list
from modules.watched_status import get_database, watched_info_tvshow, watched_info_episode, get_watched_status_tvshow, get_progress_status_tvshow, get_next
# logger = kodi_utils.logger

string, external, add_items, add_dir = str, kodi_utils.external, kodi_utils.add_items, kodi_utils.add_dir
add_context_menu_items = kodi_utils.add_context_menu_items
sleep, add_item, xbmc_actor, home, tmdb_api_key = kodi_utils.sleep, kodi_utils.add_item, kodi_utils.xbmc_actor, kodi_utils.home, settings.tmdb_api_key
set_category, make_listitem, build_url, set_property = kodi_utils.set_category, kodi_utils.make_listitem, kodi_utils.build_url, kodi_utils.set_property
set_content, end_directory, set_view_mode, folder_path = kodi_utils.set_content, kodi_utils.end_directory, kodi_utils.set_view_mode, kodi_utils.folder_path
poster_empty, fanart_empty, nextpage_landscape = kodi_utils.empty_poster, kodi_utils.addon_fanart(), kodi_utils.nextpage_landscape
media_open_action, default_all_episodes, page_limit, paginate = settings.media_open_action, settings.default_all_episodes, settings.page_limit, settings.paginate
widget_hide_next_page, widget_hide_watched, watched_indicators = settings.widget_hide_next_page, settings.widget_hide_watched, settings.watched_indicators
mpaa_region = settings.mpaa_region
run_plugin, container_update = 'RunPlugin(%s)', 'Container.Update(%s)'
main = ('tmdb_tv_popular', 'tmdb_tv_popular_today', 'tmdb_tv_premieres', 'tmdb_tv_airing_today','tmdb_tv_on_the_air','tmdb_tv_upcoming',
'tmdb_anime_popular', 'tmdb_anime_popular_recent', 'tmdb_anime_premieres', 'tmdb_anime_upcoming', 'tmdb_anime_on_the_air')
special = ('tmdb_tv_languages', 'tmdb_tv_networks', 'tmdb_tv_providers', 'tmdb_tv_year', 'tmdb_tv_decade', 'tmdb_tv_recommendations', 'tmdb_tv_genres',
'tmdb_tv_search', 'tmdb_tv_keyword_results', 'tmdb_tv_keyword_results_direct', 'tmdb_anime_year', 'tmdb_anime_decade', 'tmdb_anime_genres',
'tmdb_anime_providers', 'tmdb_anime_search')
personal = {'in_progress_tvshows': ('modules.watched_status', 'get_in_progress_tvshows'), 'favorites_tvshows': ('modules.favorites', 'get_favorites'),
'favorites_anime_tvshows': ('modules.favorites', 'get_favorites'), 'watched_tvshows': ('modules.watched_status', 'get_watched_items')}
omgwtf_main = ('omgwtf_tv_today', 'omgwtf_tv_week')
trakt_main = ('trakt_tv_trending', 'trakt_tv_trending_recent', 'trakt_tv_most_watched', 'trakt_tv_most_favorited',
'trakt_anime_trending', 'trakt_anime_trending_recent', 'trakt_anime_most_watched', 'trakt_anime_most_favorited')
trakt_special = ('trakt_tv_certifications', 'trakt_anime_certifications')
trakt_personal = ('trakt_collection', 'trakt_watchlist', 'trakt_collection_lists', 'trakt_watchlist_lists', 'trakt_favorites')
view_mode, content_type = 'view.tvshows', 'tvshows'
internal_nav_check = ('build_season_list', 'build_episode_list')

class TVShows:
	def __init__(self, params):
		self.params = params
		self.params_get = self.params.get
		self.category_name = self.params_get('category_name', None) or self.params_get('name', None) or 'TV Shows'
		self.id_type, self.list, self.action = self.params_get('id_type', 'tmdb_id'), self.params_get('list', []), self.params_get('action', None)
		self.items, self.new_page, self.total_pages, self.is_external, self.is_home = [], {}, None, external(), home() or self.params_get('prefetch_token') is not None
		self.widget_hide_next_page = self.is_home and widget_hide_next_page()
		self.widget_hide_watched = self.is_home and widget_hide_watched()
		self.custom_order = self.params_get('custom_order', 'false') == 'true'
		self.paginate_start = int(self.params_get('paginate_start', '0'))
		self.prefetch = self.params_get('prefetch') == 'true'
		self.append = self.items.append
		self.warm_targets = {}
		self.meta_times, self.fetch_started, self.worker_started, self.worker_done = [], time(), None, None
		try: self.is_anime = '_anime_' in self.action
		except: self.is_anime = False
	
	def fetch_list(self):
		handle = int(sys.argv[1])
		if not self.prefetch:
			# A home row that started just before you opened a show: still skip it if it has not been built yet.
			from modules.widget_gate import skip_if_focusing
			if skip_if_focusing(): return
			set_property('fenlight.last_activity', str(time()))
		try:
			is_random = self.params_get('random', 'false') == 'true'
			try: page_no = int(self.params_get('new_page', '1'))
			except: page_no = self.params_get('new_page')
			if page_no == 1 and not self.is_external and not self.prefetch:
				folderpath = folder_path()
				if not any([x in folderpath for x in internal_nav_check]): set_property('fenlight.exit_params', folderpath)
			if self.action in personal: var_module, import_function = personal[self.action]
			else: var_module, import_function = 'apis.%s_api' % self.action.split('_')[0], self.action
			try: function = manual_function_import(var_module, import_function)
			except: pass
			if self.action in main:
				data = function(page_no)
				self.list = [i['id'] for i in data['results']]
				if not is_random and  data['total_pages'] > page_no: self.new_page = {'new_page': string(page_no + 1)}
			elif self.action in special:
				key_id = self.params_get('key_id') or self.params_get('query')
				if not key_id: return
				data = function(key_id, page_no)
				self.list = [i['id'] for i in data['results']]
				if not is_random and data['total_pages'] > page_no: self.new_page = {'new_page': string(page_no + 1), 'key_id': key_id}
			elif self.action in personal:
				if self.action == 'in_progress_tvshows': data = function('tvshow', page_no, self.is_home or self.paginate_start > 0 or self.prefetch)
				else: data = function('anime' if self.is_anime else 'tvshow', page_no)
				data, total_pages = self.paginate_list(data, page_no)
				self.list = [i['media_id'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'paginate_start': self.paginate_start}
			elif self.action in omgwtf_main:
				self.list = [i['id'] for i in function(page_no)]
			elif self.action in trakt_main:
				self.id_type = 'trakt_dict'
				data = function(page_no)
				try: self.list = [i['show']['ids'] for i in data]
				except: self.list = [i['ids'] for i in data]
				if not is_random and self.action != 'trakt_recommendations': self.new_page = {'new_page': string(page_no + 1)}
			elif self.action in trakt_special:
				self.id_type = 'trakt_dict'
				key_id = self.params_get('key_id', None)
				if not key_id: return
				data = function(key_id, page_no)
				self.list = [i['show']['ids'] for i in data]
				if not is_random: self.new_page = {'new_page': string(page_no + 1), 'key_id': key_id}
			elif self.action in trakt_personal:
				self.id_type = 'trakt_dict'
				data = function('shows', page_no)
				if self.action in ('trakt_collection_lists', 'trakt_watchlist_lists', 'trakt_favorites'): total_pages = 1
				else: data, total_pages = self.paginate_list(data, page_no)
				self.list = [i['media_ids'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				try:
					if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'paginate_start': self.paginate_start}
				except: pass
			elif self.action == 'trakt_recommendations':
				self.id_type = 'trakt_dict'
				data = function('shows')
				data, total_pages = self.paginate_list(data, page_no)
				self.list = [i['ids'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				try:
					if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'paginate_start': self.paginate_start}
				except: pass
			elif self.action == 'tmdb_tv_discover':
				url = self.params_get('url')
				data = function(url, page_no)
				self.list = [i['id'] for i in data['results']]
				if data['total_pages'] > page_no: self.new_page = {'url': url, 'new_page': string(data['page'] + 1)}
			elif self.action == 'imdb_more_like_this':
				if self.params_get('get_imdb'):
					self.params['key_id'] = tvshow_meta('tmdb_id', self.params_get('key_id'), tmdb_api_key(), mpaa_region(), get_datetime(), get_current_timestamp())['imdb_id']
				self.id_type = 'imdb_id'
				self.list = function(self.params_get('key_id'))
			if self.prefetch: return self.prefetch_metadata()
			add_items(handle, self.worker())
			if self.new_page and not self.widget_hide_next_page:
						self.new_page.update({'mode': 'build_tvshow_list', 'action': self.action, 'category_name': self.category_name})
						add_dir(self.new_page, 'Next Page (%s) >>' % self.new_page['new_page'], handle, 'nextpage', nextpage_landscape)
		except:
			if self.prefetch: return self.finish_prefetch()
		set_content(handle, content_type)
		set_category(handle, self.category_name)
		end_directory(handle, cacheToDisc=False if self.is_external else True)
		if not self.is_external:
			if self.params_get('refreshed') == 'true': sleep(1000)
			set_view_mode(view_mode, content_type, self.is_external)
		startup_gate.mark_ready(self.action)
		self.log_build_timing()
		self.prefetch_next_page()
		self.warm_season_cache()

	def focus_ids(self):
		# TMDb ids of the shows in this list, or None when they are not all known yet (then the whole history is scanned, as before).
		try:
			if self.id_type == 'tmdb_id': ids = [string(i) for i in self.list]
			elif self.id_type == 'trakt_dict':
				ids = [string(i.get('tmdb')) for i in self.list]
				if any(i in ('None', '') for i in ids): return None
			else: return None
			return ids if len(ids) <= 500 else None
		except: return None

	def prefetch_next_page(self):
		# Rolling prefetch: once this page is on screen, fetch the next page's list and the metadata of its shows in the background.
		# Opening that page then triggers the prefetch of the one after it, so "Next Page" is always ready.
		try:
			# Home screen widgets are prefetched centrally by the Prefetcher service (in priority order), not by each widget itself.
			if self.prefetch or self.is_home or not self.new_page or self.widget_hide_next_page: return
			# Home screen widgets all build at once (startup, hourly refresh): wait until the first pages of all of them are done.
			# A next page you opened yourself prefetches the following one quickly.
			sleep(3000)
			if kodi_utils.getCurrentWindowId() != 10025: return
			# Only for the list on screen: a home row Kodi built after you left the home screen (into a show, say) is not.
			if 'action=%s' % self.action not in kodi_utils.get_infolabel('Container.FolderPath'): return
			params = dict(self.params)
			params.update(self.new_page)
			params['prefetch'] = 'true'
			TVShows(params).fetch_list()
		except: pass

	def prefetch_metadata(self):
		# Prefetch mode of fetch_list: the list of the next page is known now, load the metadata of its shows into the cache and stop.
		try:
			from threading import Thread
			started = time()
			api_key, region, current_date, current_time = tmdb_api_key(), mpaa_region(), get_datetime(), get_current_timestamp()
			ids = list(self.list or [])[:40]
			threads = [Thread(target=tvshow_meta, args=(self.id_type, i, api_key, region, current_date, current_time)) for i in ids]
			[i.start() for i in threads]
			[i.join() for i in threads]
			kodi_utils.logger('Fen Light Patched', 'Prefetched page %s of "%s" (%s): %d shows in %.1fs' % (
				self.params_get('new_page', '1'), self.category_name, self.action, len(ids), time() - started))
		except: pass
		self.finish_prefetch()

	def finish_prefetch(self):
		# Tell the Prefetcher service this request is done, and whether there is a further page.
		try:
			token = self.params_get('prefetch_token')
			if token:
				set_property('fenlight.prefetch_has_next', 'true' if self.new_page else 'false')
				set_property('fenlight.prefetch_done', token)
		except: pass

	def log_build_timing(self):
		# Where a widget's load time goes: fetching the list, then per-show metadata (slow lookups are cache misses fetched from TMDb).
		try:
			if not self.worker_started: return
			slow = [i for i in self.meta_times if i > 0.3]
			kodi_utils.logger('Fen Light Patched', 'Widget "%s" (%s): %d shows, list fetch %.1fs, build %.1fs [settings %.1fs, watched info %.1fs, focus queries %.1fs], %d slow metadata lookups (%.1fs slowest)' % (
				self.category_name, self.action, len(self.meta_times), self.worker_started - self.fetch_started,
				(self.worker_done or time()) - self.worker_started, self.settings_done - self.worker_started,
				self.watched_info_done - self.settings_done, self.setup_done - self.watched_info_done, len(slow), max(self.meta_times or [0])))
		except: pass

	def warm_season_cache(self):
		# The list is already on screen. Fetch the episode data of the season each show will open on, so that opening
		# a show (and focusing its next episode) hits the cache instead of waiting on TMDb. Cached seasons cost nothing.
		try:
			from threading import Thread
			from time import time
			from modules.metadata import episodes_meta
			def _warm(season, meta):
				try:
					started = time()
					episodes_meta(season, meta)
					taken = time() - started
					if taken > 0.5: kodi_utils.logger('Fen Light Patched', 'Warmed season %s of %s in %.1fs' % (season, meta.get('title'), taken))
				except: pass
			targets = list(self.warm_targets.values())[:8]
			threads = [Thread(target=_warm, args=target) for target in targets]
			[i.start() for i in threads]
			[i.join() for i in threads]
		except: pass

	def build_tvshow_content(self, _position, _id):
		try:
			meta_started = time()
			meta = tvshow_meta(self.id_type, _id, self.tmdb_api_key, self.mpaa_region, self.current_date, self.current_time)
			self.meta_times.append(time() - meta_started)
			if not meta or 'blank_entry' in meta: return
			cm = []
			cm_append = cm.append
			listitem = make_listitem()
			set_properties = listitem.setProperties
			meta_get = meta.get
			premiered = meta_get('premiered')
			trailer, title, year = meta_get('trailer'), meta_get('title'), meta_get('year') or '2050'
			tvdb_id, imdb_id = meta_get('tvdb_id'), meta_get('imdb_id')
			poster, fanart, clearlogo, landscape = meta_get('poster') or poster_empty, meta_get('fanart') or fanart_empty, meta_get('clearlogo') or '', meta_get('landscape') or ''
			thumb = poster or landscape or fanart
			tmdb_id, total_seasons, total_aired_eps = meta_get('tmdb_id'), meta_get('total_seasons'), meta_get('total_aired_eps')
			unaired = total_aired_eps == 0
			if unaired: progress, playcount, total_watched, total_unwatched = 0, 0, 0, total_aired_eps
			else:
				playcount, total_watched, total_unwatched = get_watched_status_tvshow(self.watched_info.get(string(tmdb_id), None), total_aired_eps)
				if total_watched: progress = get_progress_status_tvshow(total_watched, total_aired_eps)
				else: progress = 0
				visible_progress = '0' if progress == 100 else progress
			extras_params = build_url({'mode': 'extras_menu_choice', 'tmdb_id': tmdb_id, 'media_type': 'tvshow', 'is_external': self.is_external, 'is_anime': self.is_anime})
			options_params = build_url({'mode': 'options_menu_choice', 'content': 'tvshow', 'tmdb_id': tmdb_id, 'poster': poster,
										'is_external': self.is_external, 'is_anime': self.is_anime})
			more_like_this_params = build_url({'mode': 'build_tvshow_list', 'action': 'imdb_more_like_this', 'key_id': imdb_id,
											'name': 'More Like This based on %s' % title, 'is_external': self.is_external})
			if self.all_episodes:
				if self.all_episodes == 1 and total_seasons > 1: url_params = build_url({'mode': 'build_season_list', 'tmdb_id': tmdb_id})
				else: url_params = build_url({'mode': 'build_episode_list', 'tmdb_id': tmdb_id, 'season': 'all'})
			else: url_params = build_url({'mode': 'build_season_list', 'tmdb_id': tmdb_id})
			media_id = string(tmdb_id)
			focus_target = self.continue_focus.get(media_id)
			watched_target = self.last_watched_episodes.get(media_id)
			if watched_target and (not focus_target or watched_target >= focus_target):
				watched = watched_info_episode(tmdb_id, self.focus_db)
				focus_season, focus_episode = get_next(*watched_target, watched, meta_get('season_data'), settings.nextep_method())
				# Nothing newer to watch (caught up, or the "next" season/episode does not exist yet): land on the last played episode.
				try: next_exists = next(i['episode_count'] for i in meta_get('season_data') if i['season_number'] == focus_season) >= focus_episode
				except (StopIteration, TypeError): next_exists = False
				if not next_exists: focus_season, focus_episode = watched_target
			elif focus_target: focus_season, focus_episode = focus_target
			elif total_seasons == 1 and total_aired_eps and not total_watched: focus_season, focus_episode = 1, 1
			else: focus_season, focus_episode = None, None
			if focus_season and focus_episode:
				url_params = build_url({'mode': 'build_season_list', 'tmdb_id': tmdb_id,
						'focus_season': focus_season, 'focus_episode': focus_episode})
			if focus_season and focus_episode and (watched_target or focus_target): self.warm_targets[media_id] = (focus_season, meta)
			browse_params = url_params
			if self.open_extras:
				cm_append(('[B]Browse[/B]', container_update % url_params))
				url_params = extras_params
			else: cm_append(('[B]Extras[/B]', run_plugin % extras_params))
			cm.insert(0, ('[B]Add to favourites[/B]', run_plugin % build_url({'mode': 'kodi_favourites.add', 'name': title, 'title': title, 'path': browse_params, 'thumb': poster, 'is_folder': 'true', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'is_anime': self.is_anime})))
			cm_append(('[B]Options[/B]', run_plugin % options_params))
			cm_append(('[B]Binge Mode[/B]', run_plugin % build_url({'mode': 'settings_manager.toggle_binge_mode'})))
			cm_append(('[B]Check for Kodi Updates[/B]', run_plugin % build_url({'mode': 'check_kodi_updates'})))
			cm_append(('[B]Download Manager[/B]', run_plugin % build_url({'mode': 'downloader.manager'})))
			cm_append(('[B]Browse Recommended[/B]', self.window_command % \
					build_url({'mode': 'build_tvshow_list', 'action': 'tmdb_tv_recommendations', 'key_id': tmdb_id, 'name': 'Recommended based on %s' % title})))
			cm_append(('[B]Browse More Like This[/B]', self.window_command % more_like_this_params))
			if imdb_id: cm_append(('[B]In Trakt Lists[/B]', self.window_command % \
							build_url({'mode': 'trakt.list.get_trakt_lists_with_media', 'media_type': 'tvshow', 'imdb_id': imdb_id, 'category_name': '%s In Trakt Lists' % title})))
			cm_append(('[B]Trakt Lists Manager[/B]', run_plugin % \
				build_url({'mode': 'trakt_manager_choice', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': tvdb_id, 'media_type': 'tvshow', 'icon': poster})))
			cm_append(('[B]Favorites Manager[/B]', run_plugin % \
				build_url({'mode': 'favorites_choice', 'media_type': 'tvshow', 'tmdb_id': tmdb_id, 'title': title, 'is_anime': self.is_anime})))
			if playcount:
				if self.widget_hide_watched: return
			elif not unaired:
				cm_append(('[B]Mark Watched %s[/B]' % self.watched_title, run_plugin % build_url({'mode': 'watched_status.mark_tvshow', 'action': 'mark_as_watched',
																			'title': title,'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id})))
			if progress:
				cm_append(('[B]Mark Unwatched %s[/B]' % self.watched_title, run_plugin % build_url({'mode': 'watched_status.mark_tvshow', 'action': 'mark_as_unwatched',
																			'title': title, 'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id})))
			set_properties({'watchedepisodes': string(total_watched), 'unwatchedepisodes': string(total_unwatched)})
			set_properties({'watchedprogress': visible_progress, 'totalepisodes': string(total_aired_eps), 'totalseasons': string(total_seasons)})
			if self.is_external:
				cm_append(('[B]Refresh Widgets[/B]', run_plugin % build_url({'mode': 'refresh_widgets'})))
				cm_append(('[B]Reload Widgets[/B]', run_plugin % build_url({'mode': 'kodi_refresh'})))
			else: cm_append(('[B]Exit TV Show List[/B]', run_plugin % build_url({'mode': 'navigator.exit_media_menu'})))
			listitem.setLabel(title)
			add_context_menu_items(listitem, cm, True)
			listitem.setArt({'poster': poster, 'fanart': fanart, 'icon': poster, 'clearlogo': clearlogo, 'landscape': landscape, 'thumb': thumb, 'icon': landscape,
							'tvshow.poster': poster, 'tvshow.clearlogo': clearlogo})
			info_tag = listitem.getVideoInfoTag()
			info_tag.setMediaType('tvshow'), info_tag.setTitle(title), info_tag.setTvShowTitle(title), info_tag.setOriginalTitle(meta_get('original_title'))
			info_tag.setUniqueIDs({'imdb': imdb_id, 'tmdb': string(tmdb_id), 'tvdb': string(tvdb_id)}), info_tag.setIMDBNumber(imdb_id)
			info_tag.setPlot(meta_get('plot')), info_tag.setPlaycount(playcount), info_tag.setGenres(meta_get('genre')), info_tag.setYear(int(year))
			info_tag.setTagLine(meta_get('tagline')), info_tag.setStudios(meta_get('studio')), info_tag.setWriters(meta_get('writer')), info_tag.setDirectors(meta_get('director'))
			info_tag.setVotes(meta_get('votes')), info_tag.setMpaa(meta_get('mpaa')), info_tag.setDuration(meta_get('duration')), info_tag.setCountries(meta_get('country'))
			info_tag.setTrailer(meta_get('trailer')), info_tag.setPremiered(premiered)
			info_tag.setTvShowStatus(meta_get('status')), info_tag.setRating(meta_get('rating'))
			info_tag.setCast([xbmc_actor(name=item['name'], role=item['role'], thumbnail=item['thumbnail']) for item in meta_get('cast', [])])
			set_properties({'fenlight.extras_params': extras_params, 'fenlight.options_params': options_params, 'fenlight.more_like_this_params': more_like_this_params,
							'content_descriptors': content_descriptors(meta)})
			self.append(((url_params, listitem, self.is_folder), _position))
		except: pass

	def worker(self):
		self.worker_started = time()
		self.current_date, self.current_time = get_datetime(), get_current_timestamp()
		self.tmdb_api_key, self.mpaa_region = tmdb_api_key(), mpaa_region()
		self.all_episodes, self.open_extras = default_all_episodes(), media_open_action('tvshow') == 1
		self.is_folder = False if self.open_extras else True
		self.watched_indicators = watched_indicators()
		self.watched_title = 'Trakt' if self.watched_indicators == 1 else 'Fen Light Patched'
		self.settings_done = time()
		self.watched_info = watched_info_tvshow(get_database(self.watched_indicators))
		self.watched_info_done = time()
		self.continue_focus, self.last_watched_episodes = {}, {}
		self.focus_db = get_database(self.watched_indicators)
		# Only the shows on this page matter. Scanning the whole watch history takes seconds on the Shield, once per widget, all at the same moment.
		focus_ids = self.focus_ids()
		id_filter, id_args = (' AND media_id IN (%s)' % ','.join('?' * len(focus_ids)), tuple(focus_ids)) if focus_ids is not None else ('', ())
		for media_id, season, episode in self.focus_db.execute(
			"SELECT media_id, season, episode FROM progress WHERE db_type = ? AND CAST(resume_point AS REAL) > 0 AND typeof(season) = 'integer' AND typeof(episode) = 'integer'" + id_filter + " ORDER BY last_played DESC", ('episode',) + id_args).fetchall():
			self.continue_focus.setdefault(string(media_id), (int(season), int(episode)))
		for media_id, season, episode in self.focus_db.execute(
			"SELECT media_id, season, episode FROM watched WHERE db_type = ? AND typeof(season) = 'integer' AND typeof(episode) = 'integer'" + id_filter + " ORDER BY season DESC, episode DESC", ('episode',) + id_args).fetchall():
			media_id = string(media_id)
			if media_id in self.last_watched_episodes: continue
			self.last_watched_episodes[media_id] = (int(season), int(episode))
		self.setup_done = time()
		self.window_command = 'ActivateWindow(Videos,%s,return)' if self.is_external else 'Container.Update(%s)'
		if self.custom_order:
			threads = list(make_thread_list_multi_arg(self.build_tvshow_content, self.list))
			[i.join() for i in threads]
		else:
			threads = list(make_thread_list_enumerate(self.build_tvshow_content, self.list))
			[i.join() for i in threads]
			self.items.sort(key=lambda k: k[1])
			self.items = [i[0] for i in self.items]
		self.worker_done = time()
		return self.items

	def paginate_list(self, data, page_no):
		if paginate(self.is_home):
			limit = page_limit(self.is_home)
			data, total_pages = paginate_list(data, page_no, limit, self.paginate_start)
			if self.is_home: self.paginate_start = limit
		else: total_pages = 1
		return data, total_pages
