# -*- coding: utf-8 -*-
import sys
from time import time
from modules import meta_lists
from modules import kodi_utils, settings, startup_gate
from modules.metadata import movie_meta, movieset_meta, digital_release_info, content_descriptors
from modules.utils import manual_function_import, get_datetime, make_thread_list_enumerate, make_thread_list_multi_arg, get_current_timestamp, paginate_list, jsondate_to_datetime
from modules.watched_status import get_database, watched_info_movie, get_watched_status_movie, get_bookmarks_movie, get_progress_status_movie
logger = kodi_utils.logger

make_listitem, build_url, nextpage_landscape = kodi_utils.make_listitem, kodi_utils.build_url, kodi_utils.nextpage_landscape
add_context_menu_items = kodi_utils.add_context_menu_items
string, external, add_items, add_dir, get_property = str, kodi_utils.external, kodi_utils.add_items, kodi_utils.add_dir, kodi_utils.get_property
set_content, end_directory, set_view_mode, folder_path = kodi_utils.set_content, kodi_utils.end_directory, kodi_utils.set_view_mode, kodi_utils.folder_path
poster_empty, fanart_empty, set_property = kodi_utils.empty_poster, kodi_utils.addon_fanart(), kodi_utils.set_property
sleep, xbmc_actor, set_category = kodi_utils.sleep, kodi_utils.xbmc_actor, kodi_utils.set_category
add_item, home = kodi_utils.add_item, kodi_utils.home
watched_indicators, widget_hide_next_page = settings.watched_indicators, settings.widget_hide_next_page
widget_hide_watched, media_open_action, page_limit, paginate = settings.widget_hide_watched, settings.media_open_action, settings.page_limit, settings.paginate
digital_release_indicators_movies = settings.digital_release_indicators_movies
tmdb_api_key, mpaa_region = settings.tmdb_api_key, settings.mpaa_region
run_plugin = 'RunPlugin(%s)'
tmdb_image_url = 'https://image.tmdb.org/t/p/%s%s'
main = ('tmdb_movies_popular', 'tmdb_movies_popular_today','tmdb_movies_blockbusters','tmdb_movies_in_theaters', 'tmdb_movies_upcoming', 'tmdb_movies_latest_releases',
'tmdb_movies_premieres', 'tmdb_movies_oscar_winners')
special = ('tmdb_movies_languages', 'tmdb_movies_providers', 'tmdb_movies_year', 'tmdb_movies_decade', 'tmdb_movies_certifications', 'tmdb_movies_recommendations',
'tmdb_movies_genres', 'tmdb_movies_search', 'tmdb_movies_search_sets', 'tmdb_movie_keyword_results', 'tmdb_movie_keyword_results_direct')
personal = {'favorites_movies': ('modules.favorites', 'get_favorites'), 'in_progress_movies': ('modules.watched_status', 'get_in_progress_movies'),
'watched_movies': ('modules.watched_status', 'get_watched_items'), 'recent_watched_movies': ('modules.watched_status', 'get_recently_watched')}
trakt_main = ('trakt_movies_trending', 'trakt_movies_trending_recent', 'trakt_movies_most_watched', 'trakt_movies_most_favorited', 'trakt_movies_top10_boxoffice')
omgwtf_main = ('omgwtf_movies_today', 'omgwtf_movies_week')
trakt_personal = ('trakt_collection', 'trakt_watchlist', 'trakt_collection_lists', 'trakt_watchlist_lists', 'trakt_favorites')
meta_list_dict = {'tmdb_movies_languages': meta_lists.languages, 'tmdb_movies_providers': meta_lists.watch_providers_movies, 'tmdb_movies_year': meta_lists.years_movies,
			'tmdb_movies_decade': meta_lists.decades_movies, 'tmdb_movies_certifications': meta_lists.movie_certifications, 'tmdb_movies_genres': meta_lists.movie_genres}
view_mode, content_type = 'view.movies', 'movies'

class Movies:
	def __init__(self, params):
		self.params = params
		self.params_get = self.params.get
		self.category_name = self.params_get('category_name', None) or self.params_get('name', None) or 'Movies'
		self.id_type, self.list, self.action = self.params_get('id_type', 'tmdb_id'), self.params_get('list', []), self.params_get('action', None)
		self.items, self.new_page, self.total_pages, self.is_external, self.is_home = [], {}, None, external(), home() or self.params_get('prefetch_token') is not None
		self.widget_hide_next_page = self.is_home and widget_hide_next_page()
		self.widget_hide_watched = self.is_home and widget_hide_watched()
		self.custom_order = self.params_get('custom_order', 'false') == 'true'
		self.paginate_start = int(self.params_get('paginate_start', '0'))
		self.prefetch = self.params_get('prefetch') == 'true'
		self.fetch_started = time()
		# worker() is also called directly (Trakt lists, random lists), without fetch_list() setting build_started
		self.build_started = self.fetch_started
		self.append = self.items.append
		self.movieset_list_active = False
		self.collection_search_active = False

	def fetch_list(self):
		handle = int(sys.argv[1])
		if not self.prefetch:
			# A home row that started just before you opened a show: still skip it if it has not been built yet.
			from modules.widget_gate import skip_if_focusing
			if skip_if_focusing(): return
			set_property('fenlight.last_activity', str(time()))
		try:
			try: page_no = int(self.params_get('new_page', '1'))
			except: page_no = self.params_get('new_page')
			if page_no == 1 and not self.is_external and not self.prefetch: set_property('fenlight.exit_params', folder_path())
			if self.action in personal: var_module, import_function = personal[self.action]
			else: var_module, import_function = 'apis.%s_api' % self.action.split('_')[0], self.action
			try: function = manual_function_import(var_module, import_function)
			except: pass
			if self.action in main:
				data = function(page_no)
				self.list = [i['id'] for i in data['results']]
				if data['total_pages'] > page_no: self.new_page = {'new_page': string(data['page'] + 1)}
			elif self.action == 'tmdb_movies_search_sets':
				key_id = self.params_get('key_id') or self.params_get('query')
				if not key_id: return
				self.collection_search_active = True
				data = function(key_id, page_no)
				self.list = data.get('results', [])
				if data['total_pages'] > page_no: self.new_page = {'new_page': string(data['page'] + 1), 'key_id': key_id}
			elif self.action in special:
				key_id = self.params_get('key_id') or self.params_get('query')
				if not key_id: return
				data = function(key_id, page_no)
				self.list = [i['id'] for i in data['results']]
				if data['total_pages'] > page_no: self.new_page = {'new_page': string(data['page'] + 1), 'key_id': key_id}
			elif self.action in personal:
				data = function('movie', page_no)
				if self.action == 'recent_watched_movies': total_pages = 1
				else: data, total_pages = self.paginate_list(data, page_no)
				self.list = [i['media_id'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'paginate_start': self.paginate_start}
			elif self.action in omgwtf_main:
				self.list = [i['id'] for i in function(page_no)]
			elif self.action in trakt_main:
				self.id_type = 'trakt_dict'
				data = function(page_no)
				try: self.list = [i['movie']['ids'] for i in data]
				except: self.list = [i['ids'] for i in data]
				if self.action not in ('trakt_movies_top10_boxoffice', 'trakt_recommendations'): self.new_page = {'new_page': string(page_no + 1)}
			elif self.action in trakt_personal:
				self.id_type = 'trakt_dict'
				data = function('movies', page_no)
				if self.action in ('trakt_collection_lists', 'trakt_watchlist_lists', 'trakt_favorites'): total_pages = 1
				else: data, total_pages = self.paginate_list(data, page_no)
				self.list = [i['media_ids'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				try:
					if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'paginate_start': self.paginate_start}
				except: pass
			elif self.action == 'trakt_recommendations':
				self.id_type = 'trakt_dict'
				data = function('movies')
				data, total_pages = self.paginate_list(data, page_no)
				self.list = [i['ids'] for i in data]
				if total_pages > 2: self.total_pages = total_pages
				try:
					if total_pages > page_no: self.new_page = {'new_page': string(page_no + 1), 'paginate_start': self.paginate_start}
				except: pass
			elif self.action == 'tmdb_movies_discover':
				url = self.params_get('url')
				data = function(url, page_no)
				self.list = [i['id'] for i in data['results']]
				if data['total_pages'] > page_no: self.new_page = {'url': url, 'new_page': string(data['page'] + 1)}
			elif self.action  == 'tmdb_movies_sets':
				self.movieset_list_active = True
				data = sorted(movieset_meta(self.params_get('key_id'), tmdb_api_key())['parts'], key=lambda k: k['release_date'] or '2050')
				self.list = [i['id'] for i in data]
			elif self.action == 'imdb_more_like_this':
				if self.params_get('get_imdb'):
					self.params['key_id'] = movie_meta('tmdb_id', self.params_get('key_id'), tmdb_api_key(), mpaa_region(), get_datetime(), get_current_timestamp())['imdb_id']
				self.id_type = 'imdb_id'
				self.list = function(self.params_get('key_id'))
			if self.prefetch: return self.prefetch_metadata()
			self.build_started = build_started = time()
			add_items(handle, self.worker())
			try: slowest = max(self.meta_times)
			except ValueError: slowest = 0
			logger('Fen Light Patched', 'Widget "%s" (%s): %d movies, list fetch %.1fs, build %.1fs [settings %.1fs, watched info %.1fs], metadata lookups slowest %.1fs, total %.1fs' % (
				self.category_name, self.action, len(self.items), build_started - self.fetch_started, time() - build_started,
				self.timing.get('settings', 0), self.timing.get('watched info', 0), slowest, sum(self.meta_times)))
			if self.new_page and not self.widget_hide_next_page:
					self.new_page.update({'mode': 'build_movie_list', 'action': self.action, 'category_name': self.category_name})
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
		self.prefetch_next_page()

	def prefetch_next_page(self):
		# Rolling prefetch for a next page you opened yourself: load the following page's list and movie metadata in the background.
		# Home screen widgets are prefetched centrally by the Prefetcher service instead.
		try:
			if self.prefetch or self.is_home or not self.new_page or self.widget_hide_next_page: return
			sleep(3000)
			if kodi_utils.getCurrentWindowId() != 10025: return
			# Only for the list on screen: a home row Kodi built after you left the home screen (into a show, say) is not.
			if 'action=%s' % self.action not in kodi_utils.get_infolabel('Container.FolderPath'): return
			params = dict(self.params)
			params.update(self.new_page)
			params['prefetch'] = 'true'
			Movies(params).fetch_list()
		except: pass

	def prefetch_metadata(self):
		# Prefetch mode of fetch_list: the list is known now, load the metadata of its movies into the cache and stop.
		try:
			from threading import Thread
			started = time()
			api_key, region, current_date, current_time = tmdb_api_key(), mpaa_region(), get_datetime(), get_current_timestamp()
			release_dates = digital_release_indicators_movies()
			ids = [] if self.collection_search_active or self.movieset_list_active else list(self.list or [])[:40]
			threads = [Thread(target=movie_meta, args=(self.id_type, i, api_key, region, current_date, current_time, release_dates)) for i in ids]
			[i.start() for i in threads]
			[i.join() for i in threads]
			logger('Fen Light Patched', 'Prefetched page %s of "%s" (%s): %d movies in %.1fs' % (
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

	def build_movie_content(self, _position, _id):
		try:
			meta_started = time()
			meta = movie_meta(self.id_type, _id, self.tmdb_api_key, self.mpaa_region, self.current_date, self.current_time, self.digital_release_indicators)
			self.meta_times.append(time() - meta_started)
			if not meta or 'blank_entry' in meta: return
			listitem = make_listitem()
			cm = []
			cm_append = cm.append
			set_properties = listitem.setProperties
			clearprog_params, watched_status_params = '', ''
			meta_get = meta.get
			premiered = meta_get('premiered')
			title, year = meta_get('title'), meta_get('year') or '2050'
			tmdb_id, imdb_id = meta_get('tmdb_id'), meta_get('imdb_id')
			str_tmdb_id = string(tmdb_id)
			poster, fanart, clearlogo, landscape = meta_get('poster') or poster_empty, meta_get('fanart') or fanart_empty, meta_get('clearlogo') or '', meta_get('landscape') or ''
			thumb = poster or landscape or fanart
			movieset_id, movieset_name = meta_get('extra_info').get('collection_id', None), meta_get('extra_info').get('collection_name', None)
			first_airdate = jsondate_to_datetime(premiered, '%Y-%m-%d', True)
			if not first_airdate or self.current_date < first_airdate: unaired = True
			else: unaired = False
			progress = get_progress_status_movie(self.bookmarks, str_tmdb_id)
			playcount = get_watched_status_movie(self.watched_info, str_tmdb_id)
			play_params = build_url({'mode': 'playback.media', 'media_type': 'movie', 'tmdb_id': tmdb_id})
			extras_params = build_url({'mode': 'extras_menu_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'is_external': self.is_external})
			rescrape_params = build_url({'mode': 'playback_choice', 'media_type': 'movie', 'meta': tmdb_id, 'choice': 'clear_and_rescrape'})
			select_source_params = build_url({'mode': 'playback_choice', 'media_type': 'movie', 'meta': tmdb_id, 'choice': 'scrape'})
			options_params = build_url({'mode': 'options_menu_choice', 'content': 'movie', 'tmdb_id': tmdb_id, 'poster': poster, 'is_external': self.is_external})
			more_like_this_params = build_url({'mode': 'build_movie_list', 'action': 'imdb_more_like_this', 'key_id': imdb_id,
											'name': 'More Like This based on %s' % title, 'is_external': self.is_external})
			belongs_to_movieset = 'true' if all([movieset_id, movieset_name]) else 'false'
			movieset_active = self.open_movieset and belongs_to_movieset == 'true'
			if self.open_extras or movieset_active: cm_append(('[B]Playback[/B]', run_plugin % play_params))
			if not self.open_extras or movieset_active: cm_append(('[B]Extras[/B]', run_plugin % extras_params))
			cm.insert(0, ('[B]Add to favourites[/B]', run_plugin % build_url({'mode': 'kodi_favourites.add', 'name': title, 'title': title, 'path': play_params, 'thumb': poster, 'media_type': 'movie', 'tmdb_id': tmdb_id})))
			try:
				rescrape_index = [i[0] for i in cm].index('[B]Extras[/B]') + 1
				cm.insert(rescrape_index, ('[B]Rescrape & Select Source[/B]', run_plugin % rescrape_params))
				cm.insert(rescrape_index + 1, ('[B]Select Source[/B]', run_plugin % select_source_params))
				if getattr(self, 'usenet_scrape', False):
					usenet_params = build_url({'mode': 'playback_choice', 'media_type': 'movie', 'meta': tmdb_id, 'choice': 'scrape_usenet'})
					cm.insert(rescrape_index + 2, ('[B]Scrape Usenet[/B]', run_plugin % usenet_params))
			except: pass
			if movieset_active: url_params = build_url({'mode': 'open_movieset_choice', 'key_id': movieset_id, 'name': movieset_name, 'is_external': self.is_external})
			elif self.open_extras: url_params = extras_params
			else: url_params = play_params
			cm_append(('[B]Options[/B]', run_plugin % options_params))
			cm_append(('[B]Playback Options[/B]', run_plugin % build_url({'mode': 'playback_choice', 'media_type': 'movie', 'meta': tmdb_id})))
			cm_append(('[B]Check for Kodi Updates[/B]', run_plugin % build_url({'mode': 'check_kodi_updates'})))
			cm_append(('[B]Download Manager[/B]', run_plugin % build_url({'mode': 'downloader.manager'})))
			if belongs_to_movieset == 'true' and not self.movieset_list_active and not self.open_movieset:
				cm_append(('[B]Browse Movie Set[/B]', self.window_command % \
					build_url({'mode': 'build_movie_list', 'action': 'tmdb_movies_sets', 'key_id': movieset_id, 'name': movieset_name})))
			cm_append(('[B]Browse Recommended[/B]', self.window_command % \
					build_url({'mode': 'build_movie_list', 'action': 'tmdb_movies_recommendations', 'key_id': tmdb_id, 'name': 'Recommended based on %s' % title})))
			cm_append(('[B]Browse More Like This[/B]', self.window_command % more_like_this_params))
			if imdb_id: cm_append(('[B]In Trakt Lists[/B]', self.window_command % \
							build_url({'mode': 'trakt.list.get_trakt_lists_with_media', 'media_type': 'movie', 'imdb_id': imdb_id, 'category_name': '%s In Trakt Lists' % title})))
			cm_append(('[B]Trakt Lists Manager[/B]', run_plugin % \
				build_url({'mode': 'trakt_manager_choice', 'tmdb_id': tmdb_id, 'imdb_id': imdb_id, 'tvdb_id': 'None', 'media_type': 'movie', 'icon': poster})))
			cm_append(('[B]Favorites Manager[/B]', run_plugin % \
				build_url({'mode': 'favorites_choice', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'title': title})))
			if playcount:
				if self.widget_hide_watched: return
				cm_append(('[B]Mark Unwatched %s[/B]' % self.watched_title, run_plugin % build_url({'mode': 'watched_status.mark_movie', 'action': 'mark_as_unwatched',
							'tmdb_id': tmdb_id, 'title': title})))
			elif not unaired:
				cm_append(('[B]Mark Watched %s[/B]' % self.watched_title, run_plugin % build_url({'mode': 'watched_status.mark_movie', 'action': 'mark_as_watched',
							'tmdb_id': tmdb_id, 'title': title})))
			if progress:
				cm_append(('[B]Clear Progress[/B]', run_plugin % build_url({'mode': 'watched_status.erase_bookmark', 'media_type': 'movie', 'tmdb_id': tmdb_id, 'refresh': 'true'})))
			if self.is_external:
				cm_append(('[B]Refresh Widgets[/B]', run_plugin % build_url({'mode': 'refresh_widgets'})))
				cm_append(('[B]Reload Widgets[/B]', run_plugin % build_url({'mode': 'kodi_refresh'})))
			else: cm_append(('[B]Exit Movie List[/B]', run_plugin % build_url({'mode': 'navigator.exit_media_menu'})))
			info_tag = listitem.getVideoInfoTag()
			info_tag.setMediaType('movie'), info_tag.setTitle(title), info_tag.setOriginalTitle(meta_get('original_title')), info_tag.setGenres(meta_get('genre'))
			info_tag.setDuration(meta_get('duration')), info_tag.setPlaycount(playcount), info_tag.setPlot(meta_get('plot'))
			info_tag.setUniqueIDs({'imdb': imdb_id, 'tmdb': str_tmdb_id}), info_tag.setIMDBNumber(imdb_id), info_tag.setPremiered(premiered)
			info_tag.setYear(int(year)), info_tag.setRating(meta_get('rating')), info_tag.setVotes(meta_get('votes')), info_tag.setMpaa(meta_get('mpaa'))
			info_tag.setCountries(meta_get('country')), info_tag.setTrailer(meta_get('trailer'))
			info_tag.setTagLine(meta_get('tagline')), info_tag.setStudios(meta_get('studio'))
			info_tag.setWriters(meta_get('writer')), info_tag.setDirectors(meta_get('director'))
			info_tag.setCast([xbmc_actor(name=item['name'], role=item['role'], thumbnail=item['thumbnail']) for item in meta_get('cast', [])])
			if progress:
				info_tag.setResumePoint(float(progress))
				set_properties({'WatchedProgress': progress})
			listitem.setLabel(title)
			add_context_menu_items(listitem, cm, True)
			listitem.setArt({'poster': poster, 'fanart': fanart, 'icon': poster, 'clearlogo': clearlogo, 'landscape': landscape, 'thumb': thumb})
			properties = {'fenlight.extras_params': extras_params, 'fenlight.options_params': options_params,
							'belongs_to_collection': belongs_to_movieset, 'fenlight.more_like_this_params': more_like_this_params,
							'content_descriptors': content_descriptors(meta)}
			if self.digital_release_indicators:
				digital_status, digital_label, digital_date = digital_release_info(meta_get('release_dates'), self.current_date)
				properties.update({'DigitalReleaseStatus': digital_status, 'DigitalReleaseLabel': digital_label})
				if digital_date: properties['DigitalReleaseDate'] = digital_date
			if url_params == play_params:
				properties['IsPlayable'] = 'true'
			set_properties(properties)
			self.append(((url_params, listitem, False), _position))
		except: pass

	def build_collection_content(self, _position, data):
		try:
			collection_id = data.get('id')
			title = data.get('name')
			if not collection_id or not title: return
			overview = data.get('overview') or title
			poster_path, fanart_path = data.get('poster_path'), data.get('backdrop_path')
			poster = tmdb_image_url % ('w780', poster_path) if poster_path else poster_empty
			fanart = tmdb_image_url % ('w1280', fanart_path) if fanart_path else fanart_empty
			thumb = poster or fanart
			url_params = build_url({'mode': 'build_movie_list', 'action': 'tmdb_movies_sets', 'key_id': collection_id, 'name': title})
			listitem = make_listitem()
			info_tag = listitem.getVideoInfoTag()
			info_tag.setMediaType('video')
			info_tag.setTitle(title)
			info_tag.setPlot(overview)
			listitem.setLabel(title)
			listitem.setArt({'poster': poster, 'fanart': fanart, 'icon': poster, 'thumb': thumb, 'landscape': fanart})
			self.append(((url_params, listitem, True), _position))
		except: pass

	def worker(self):
		self.current_date, self.current_time, self.watched_indicators = get_datetime(), get_current_timestamp(), watched_indicators()
		self.digital_release_indicators = digital_release_indicators_movies()
		self.tmdb_api_key, self.mpaa_region = tmdb_api_key(), mpaa_region()
		self.watched_title = 'Trakt' if self.watched_indicators == 1 else 'Fen Light Patched'
		self.timing = {'settings': time() - self.build_started}
		info_started = time()
		watched_db = get_database(self.watched_indicators)
		self.watched_info, self.bookmarks = watched_info_movie(watched_db), get_bookmarks_movie(watched_db)
		self.timing['watched info'] = time() - info_started
		self.meta_times = []
		self.window_command = 'ActivateWindow(Videos,%s,return)' if self.is_external else 'Container.Update(%s)'
		open_action = media_open_action('movie')
		self.open_movieset = open_action in (2, 3) and not self.movieset_list_active
		self.open_extras = open_action in (1, 3)
		self.usenet_scrape = settings.usenet_scrape_available()
		if self.collection_search_active:
			threads = list(make_thread_list_enumerate(self.build_collection_content, self.list))
			[i.join() for i in threads]
			self.items.sort(key=lambda k: k[1])
			self.items = [i[0] for i in self.items]
		elif self.custom_order:
			threads = list(make_thread_list_multi_arg(self.build_movie_content, self.list))
			[i.join() for i in threads]
		else:
			threads = list(make_thread_list_enumerate(self.build_movie_content, self.list))
			[i.join() for i in threads]
			self.items.sort(key=lambda k: k[1])
			self.items = [i[0] for i in self.items]
		return self.items

	def paginate_list(self, data, page_no):
		if paginate(self.is_home):
			limit = page_limit(self.is_home)
			data, total_pages = paginate_list(data, page_no, limit, self.paginate_start)
			if self.is_home: self.paginate_start = limit
		else: total_pages = 1
		return data, total_pages
