# -*- coding: utf-8 -*-
import sys
from time import time
from modules import kodi_utils, settings
from modules.metadata import tvshow_meta, content_descriptors
from modules.utils import get_datetime, adjust_premiered_date, make_thread_list
from modules.watched_status import get_database, watched_info_season, get_watched_status_season, get_progress_status_season, get_bookmarks_all_episode
# logger = kodi_utils.logger

poster_empty, fanart_empty, xbmc_actor, set_category, home = kodi_utils.empty_poster, kodi_utils.addon_fanart(), kodi_utils.xbmc_actor, kodi_utils.set_category, kodi_utils.home
add_items, set_content, end_directory, set_view_mode = kodi_utils.add_items, kodi_utils.set_content, kodi_utils.end_directory, kodi_utils.set_view_mode
make_listitem, build_url, external, date_offset_info, tmdb_api_key = kodi_utils.make_listitem, kodi_utils.build_url, kodi_utils.external, settings.date_offset, settings.tmdb_api_key
add_context_menu_items = kodi_utils.add_context_menu_items
watched_indicators_info, widget_hide_watched, show_specials, mpaa_region = settings.watched_indicators, settings.widget_hide_watched, settings.show_specials, settings.mpaa_region
string, run_plugin, unaired_label, tmdb_poster = str, 'RunPlugin(%s)', '[COLOR red][I]%s[/I][/COLOR]', 'https://image.tmdb.org/t/p/w780%s'
view_mode, content_type = 'view.seasons', 'seasons'
season_name_str = 'Season %s'


def _focus_continue_episode(params, tmdb_id, season_data):
	try:
		target_season, target_episode = int(params['focus_season']), int(params['focus_episode'])
		season_index = next(i for i, item in enumerate(season_data) if item['season_number'] == target_season)
	except (KeyError, TypeError, ValueError, StopIteration): return
	if target_episode < 1: return
	# An airing show's newest season is often not cached, so the episode list can need a TMDb call and
	# take well over 8 seconds. Wait up to a minute for it instead of silently giving up on Season N.
	label = 'S%02dE%02d of %s' % (target_season, target_episode, tmdb_id)
	path_check = 'tmdb_id=%s' % tmdb_id
	started = time()
	def _on_this_show():
		path = kodi_utils.get_infolabel('Container.FolderPath')
		return 'mode=build_season_list' in path and path_check in path
	for _ in range(150):
		if (_on_this_show() and kodi_utils.get_visibility('Control.IsVisible(521)')
				and kodi_utils.get_infolabel('Container(521).NumItems')):
			kodi_utils.execute_builtin('SetFocus(521,%d,absolute)' % season_index)
			break
		kodi_utils.sleep(100)
	else: return kodi_utils.logger('Fen Light Patched', 'Focus %s: season list never appeared' % label)
	seasons_ready = time() - started
	episode_index = target_episode - 1
	for _ in range(600):
		if not _on_this_show(): return kodi_utils.logger('Fen Light Patched', 'Focus %s: left the show before the episodes loaded' % label)
		if kodi_utils.get_infolabel('Container(521).ListItem.Season') == str(target_season):
			# The usual position first, then a scan in case missing or hidden episodes shifted the list.
			candidates = [episode_index]
			try: candidates += [i for i in range(int(kodi_utils.get_infolabel('Container(531).NumItems') or 0) + 1) if i != episode_index]
			except ValueError: pass
			for index in candidates:
				item = 'Container(531).ListItemAbsolute(%d).' % index
				if (kodi_utils.get_infolabel(item + 'Episode') == str(target_episode)
						and kodi_utils.get_infolabel(item + 'Season') == str(target_season)):
					kodi_utils.execute_builtin('SetFocus(531,%d,absolute)' % index)
					return kodi_utils.logger('Fen Light Patched', 'Focus %s: season list %.1fs, episode list %.1fs more' % (label, seasons_ready, time() - started - seasons_ready))
		kodi_utils.sleep(100)
	kodi_utils.logger('Fen Light Patched', 'Focus %s: episode never appeared after %.0fs' % (label, time() - started))

recent_playback_seconds = 120

def _reloading_after_playback(tmdb_id):
	"""True when an episode of this show was playing moments ago: Kodi is reloading the season list on the way back
	from playback (or after the watched-status update), so the show card's focus target is stale."""
	try:
		played_id, played_at = kodi_utils.get_property('fenlight.recent_show_playback').split('|')
		return played_id == str(tmdb_id) and 0 <= time() - int(played_at) <= recent_playback_seconds
	except ValueError: return False

def build_season_list(params):
	def _process():
		total_aired_eps, episode_count = meta_get('total_aired_eps'), 0
		for item in season_data:
			try:
				cm = []
				cm_append = cm.append
				listitem = make_listitem()
				set_properties = listitem.setProperties
				item_get = item.get
				overview, poster_path, air_date = item_get('overview'), item_get('poster_path'), item_get('air_date')
				season_number, aired_eps = item_get('season_number'), item_get('episode_count')
				season_name = item_get('name', None)
				season_special = season_number == 0
				title = item_get('name', None) or season_name_str % season_number
				if custom_order is not None: title = '%s - %s' % (show_title, title)
				poster = tmdb_poster % poster_path if poster_path is not None else show_poster
				thumb = poster or show_landscape or show_fanart
				try: year = air_date.split('-')[0]
				except: year = show_year or '2050'
				plot = overview or show_plot
				try: premiered = adjust_premiered_date(air_date, adjust_hours)[1]
				except: premiered = ''
				unaired = aired_eps == 0
				if unaired or season_special:
					progress, playcount, total_watched, total_unwatched = 0, 0, 0, aired_eps
					if unaired: title = unaired_label % title
					else: title = 'Specials'
				else:
					if season_number < total_seasons:
						episode_count += aired_eps
					else: aired_eps = total_aired_eps - episode_count
					playcount, watched, unwatched = get_watched_status_season(watched_info.get(season_number, None), aired_eps)
					progress = get_progress_status_season(watched, aired_eps)
				visible_progress = 0 if progress == 100 else progress
				url_params = build_url({'mode': 'build_episode_list', 'tmdb_id': tmdb_id, 'season': season_number})
				extras_params = build_url({'mode': 'extras_menu_choice', 'tmdb_id': tmdb_id, 'media_type': 'tvshow', 'is_external': is_external})
				options_params = build_url({'mode': 'options_menu_choice', 'content': 'season', 'tmdb_id': tmdb_id, 'poster': show_poster, 'is_external': is_external})
				cm_append(('[B]Extras[/B]', run_plugin % extras_params))
				cm_append(('[B]Add to favourites[/B]', run_plugin % build_url({'mode': 'kodi_favourites.add', 'name': title, 'path': url_params, 'thumb': poster, 'is_folder': 'true'})))
				cm_append(('[B]Options[/B]', run_plugin % options_params))
				cm_append(('[B]Binge Mode[/B]', run_plugin % build_url({'mode': 'settings_manager.toggle_binge_mode'})))
				if playcount:
					if hide_watched: continue
				elif not unaired and not season_special:
						cm_append(('[B]Mark Watched %s[/B]' % watched_title, run_plugin % build_url({'mode': 'watched_status.mark_season', 'action': 'mark_as_watched',
															'title': show_title, 'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season_number})))
				if progress:
					cm_append(('[B]Mark Unwatched %s[/B]' % watched_title, run_plugin % build_url({'mode': 'watched_status.mark_season', 'action': 'mark_as_unwatched',
														'title': show_title, 'tmdb_id': tmdb_id, 'tvdb_id': tvdb_id, 'season': season_number})))
				set_properties({'watchedepisodes': string(watched), 'unwatchedepisodes': string(unwatched)})
				set_properties({'totalepisodes': string(aired_eps), 'watchedprogress': string(visible_progress),
								'fenlight.extras_params': extras_params, 'fenlight.options_params': options_params,
								'content_descriptors': content_descriptors(meta)})
				if is_external:
					cm_append(('[B]Refresh Widgets[/B]', run_plugin % build_url({'mode': 'refresh_widgets'})))
					cm_append(('[B]Reload Widgets[/B]', run_plugin % build_url({'mode': 'kodi_refresh'})))
				info_tag = listitem.getVideoInfoTag()
				info_tag.setMediaType('season'), info_tag.setTitle(title), info_tag.setOriginalTitle(orig_title), info_tag.setTvShowTitle(show_title), info_tag.setIMDBNumber(imdb_id)
				info_tag.setSeason(season_number), info_tag.setPlot(plot), info_tag.setDuration(episode_run_time), info_tag.setPlaycount(playcount), info_tag.setGenres(genre)
				info_tag.setUniqueIDs({'imdb': imdb_id, 'tmdb': str_tmdb_id, 'tvdb': str_tvdb_id})
				info_tag.setTvShowStatus(status), info_tag.setFirstAired(premiered), info_tag.setStudios(studio), info_tag.setYear(int(year))
				info_tag.setRating(rating), info_tag.setVotes(votes), info_tag.setMpaa(mpaa), info_tag.setCountries(country), info_tag.setTrailer(trailer)
				info_tag.setCast([xbmc_actor(name=item['name'], role=item['role'], thumbnail=item['thumbnail']) for item in cast])
				listitem.setLabel(title)
				listitem.setArt({'poster': poster, 'season.poster': poster, 'fanart': show_fanart, 'clearlogo': show_clearlogo, 'landscape': show_landscape, 'thumb': thumb,
								'icon': show_landscape, 'tvshow.poster': poster, 'tvshow.clearlogo': show_clearlogo})
				add_context_menu_items(listitem, cm, True)
				yield (url_params, listitem, True)
			except: pass
	build_started = time()
	reloading = _reloading_after_playback(params.get('tmdb_id'))
	# Opening a show: until its episode is focused, home screen rows still queued in Kodi answer at once (see modules/widget_gate.py).
	if not reloading and params.get('custom_order', None) is None: kodi_utils.set_property('fenlight.focusing', str(time()))
	handle, is_external, is_home, category_name = int(sys.argv[1]), external(), home(), 'Season'
	watched_indicators, adjust_hours, hide_watched = watched_indicators_info(), date_offset_info(), is_home and widget_hide_watched()
	current_date = get_datetime()
	watched_title = 'Trakt' if watched_indicators == 1 else 'Fen Light Patched'
	meta = tvshow_meta('tmdb_id', params['tmdb_id'], tmdb_api_key(), mpaa_region(), current_date)
	meta_get = meta.get
	tmdb_id, tvdb_id, imdb_id, show_title, show_year = meta_get('tmdb_id'), meta_get('tvdb_id'), meta_get('imdb_id'), meta_get('title'), meta_get('year') or '2050'
	orig_title, status, show_plot = meta_get('original_title', ''), meta_get('status'), meta_get('plot')
	str_tmdb_id, str_tvdb_id, rating, genre = string(tmdb_id), string(tvdb_id), meta_get('rating'), meta_get('genre')
	cast, mpaa, votes, trailer, studio, country = meta_get('cast', []), meta_get('mpaa'), meta_get('votes'), string(meta_get('trailer')), meta_get('studio'), meta_get('country')
	episode_run_time, season_data, total_seasons = meta_get('duration'), meta_get('season_data'), meta_get('total_seasons')
	show_poster, show_fanart = meta_get('poster') or poster_empty, meta_get('fanart') or fanart_empty
	show_clearlogo, show_landscape = meta_get('clearlogo') or '', meta_get('landscape') or ''
	custom_order = params.get('custom_order', None)
	if show_specials(): season_data.sort(key=lambda i: (i['season_number'] == 0, i['season_number']))
	elif custom_order is not None: season_data = [i for i in season_data if i['season_number'] == params['season']]
	else:
		season_data = [i for i in season_data if not i['season_number'] == 0]
		season_data.sort(key=lambda k: k['season_number'])
	watched_db = get_database(watched_indicators)
	watched_info = watched_info_season(tmdb_id, watched_db)
	focus_params = params
	if (meta_get('total_aired_eps') and not any(watched_info.values())
			and 'focus_season' not in params and 'focus_episode' not in params
			and not any(get_bookmarks_all_episode(tmdb_id, total_seasons, watched_db).values())):
		focus_params = dict(params, focus_season=1, focus_episode=1)
	list_items = list(list(_process()))
	if custom_order is not None: return (list_items[0], custom_order)
	add_items(handle, list_items)
	category_name = show_title
	set_content(handle, content_type)
	set_category(handle, category_name)
	end_directory(handle, cacheToDisc=False if is_external else True)
	set_view_mode(view_mode, content_type, is_external)
	kodi_utils.logger('Fen Light Patched', 'Season list for %s built in %.1fs' % (show_title, time() - build_started))
	if reloading: kodi_utils.logger('Fen Light Patched', 'Season list for %s reloaded after playback: kept the current position' % show_title)
	else:
		try: _focus_continue_episode(focus_params, tmdb_id, season_data)
		finally: kodi_utils.clear_property('fenlight.focusing')

def single_seasons(seasons_list):
	def _process(item): season_results_append(build_season_list(item))
	season_results = []
	season_results_append = season_results.append
	threads = make_thread_list(_process, seasons_list)
	[i.join() for i in threads]
	return [i for i in season_results if i]
