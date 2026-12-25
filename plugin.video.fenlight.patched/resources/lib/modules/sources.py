# -*- coding: utf-8 -*-
import json
import os
import re
import sys
import time
import traceback
from threading import Thread
import itertools
from windows.base_window import open_window, create_window
from caches.episode_groups_cache import episode_groups_cache
from caches.settings_cache import get_setting
from scrapers import external, folders
from modules import debrid, kodi_utils, settings, metadata, watched_status
from modules.player import FenLightPlayer
from modules.source_utils import get_cache_expiry, make_alias_dict, multi_episode_span
from modules.subtitle_language import detect_dutch_srt, detect_srt_language
from modules.torrent_subtitles import kodi_language_name
from modules.utils import source_display_name, clean_file_name, string_to_float, safe_string, remove_accents, get_datetime, append_module_to_syspath, manual_function_import, manual_module_import
logger = kodi_utils.logger

get_icon, notification, sleep, xbmc_monitor = kodi_utils.get_icon, kodi_utils.notification, kodi_utils.sleep, kodi_utils.xbmc_monitor
select_dialog, confirm_dialog, close_all_dialog = kodi_utils.select_dialog, kodi_utils.confirm_dialog, kodi_utils.close_all_dialog
show_busy_dialog, hide_busy_dialog, xbmc_player = kodi_utils.show_busy_dialog, kodi_utils.hide_busy_dialog, kodi_utils.xbmc_player
get_property, set_property, clear_property = kodi_utils.get_property, kodi_utils.set_property, kodi_utils.clear_property
jsonrpc_get_system_setting = kodi_utils.jsonrpc_get_system_setting
auto_play, active_internal_scrapers, provider_sort_ranks, audio_filters = settings.auto_play, settings.active_internal_scrapers, settings.provider_sort_ranks, settings.audio_filters
check_prescrape_sources, external_scraper_info, auto_resume = settings.check_prescrape_sources, settings.external_scraper_info, settings.auto_resume
store_resolved_to_cloud, source_folders_directory, watched_indicators = settings.store_resolved_to_cloud, settings.source_folders_directory, settings.watched_indicators
quality_filter, sort_to_top, tmdb_api_key, mpaa_region = settings.quality_filter, settings.sort_to_top, settings.tmdb_api_key, settings.mpaa_region
scraping_settings, include_prerelease_results, auto_rescrape_with_all = settings.scraping_settings, settings.include_prerelease_results, settings.auto_rescrape_with_all
auto_tb_usenet_search = settings.auto_tb_usenet_search
ignore_results_filter, results_sort_order, results_format, filter_status = settings.ignore_results_filter, settings.results_sort_order, settings.results_format, settings.filter_status
autoplay_next_episode, autoscrape_next_episode, limit_resolve = settings.autoplay_next_episode, settings.autoscrape_next_episode, settings.limit_resolve
auto_episode_group, preferred_autoplay, debrid_enabled = settings.auto_episode_group, settings.preferred_autoplay, debrid.debrid_enabled
get_progress_status_movie, get_bookmarks_movie, erase_bookmark = watched_status.get_progress_status_movie, watched_status.get_bookmarks_movie, watched_status.erase_bookmark
get_progress_status_episode, get_bookmarks_episode = watched_status.get_progress_status_episode, watched_status.get_bookmarks_episode
internal_include_list = ['easynews', 'rd_cloud', 'pm_cloud', 'ad_cloud', 'oc_cloud', 'tb_cloud']
external_exclude_list = ['easynews', 'gdrive', 'library', 'filepursuit', 'plexshare']
sd_check = ('SD', 'CAM', 'TELE', 'SYNC')
rd_info, pm_info, ad_info = ('apis.real_debrid_api', 'RealDebridAPI'), ('apis.premiumize_api', 'PremiumizeAPI'), ('apis.alldebrid_api', 'AllDebridAPI')
oc_info, ed_info, tb_info = ('apis.offcloud_api', 'OffcloudAPI'), ('apis.easydebrid_api', 'EasyDebridAPI'), ('apis.torbox_api', 'TorBoxAPI')
debrids = {'Real-Debrid': rd_info, 'rd_cloud': rd_info, 'rd_browse': rd_info, 'Premiumize.me': pm_info, 'pm_cloud': pm_info, 'pm_browse': pm_info,
			'AllDebrid': ad_info, 'ad_cloud': ad_info, 'ad_browse': ad_info, 'Offcloud': oc_info, 'oc_cloud': oc_info, 'oc_browse': oc_info,
			'EasyDebrid': ed_info, 'ed_cloud': ed_info, 'ed_browse': ed_info, 'TorBox': tb_info, 'tb_cloud': tb_info, 'tb_browse': tb_info}
debrid_providers = ('Real-Debrid', 'Premiumize.me', 'AllDebrid', 'Offcloud', 'EasyDebrid', 'TorBox')
debrid_token_dict = {'Real-Debrid': 'rd.token', 'Premiumize.me': 'pm.token', 'AllDebrid': 'ad.token', 'Offcloud': 'oc.token', 'EasyDebrid': 'ed.token', 'TorBox': 'tb.token'}
quality_ranks = {'4K': 1, '1080p': 2, '720p': 3, 'SD': 4, 'SCR': 5, 'CAM': 5, 'TELE': 5}
cloud_scrapers, folder_scrapers = ('rd_cloud', 'pm_cloud', 'ad_cloud', 'oc_cloud', 'tb_cloud'), ('folder1', 'folder2', 'folder3', 'folder4', 'folder5')
default_internal_scrapers = ('easynews', 'rd_cloud', 'pm_cloud', 'ad_cloud', 'oc_cloud', 'tb_cloud', 'folders')
main_line = '%s[CR]%s[CR]%s'
int_window_prop = 'fenlight.internal_results.%s'
scraper_timeout = 25
a4k_subtitles_addon_path = 'special://home/addons/service.subtitles.a4ksubtitles.patched'
subtitle_selector_shadow_dir = 'special://profile/addon_data/plugin.video.fenlight/subtitle_selector_shadow'
subtitle_selector_shadow_enable_path = 'special://profile/addon_data/plugin.video.fenlight.patched/enable_selector_shadow'
subtitle_fallback_candidate_limit = 10
subtitle_selector_results_limit = 100
filter_keys = {'hevc': '[B]HEVC[/B]', '3d': '[B]3D[/B]', 'hdr': '[B]HDR[/B]', 'dv': '[B]D/VISION[/B]', 'av1': '[B]AV1[/B]', 'enhanced_upscaled': '[B]AI ENHANCED/UPSCALED[/B]'}
preference_values = {0:100, 1:50, 2:20, 3:10, 4:5, 5:2}

class Sources():
	def __init__(self):
		self.params = {}
		self.prescrape_scrapers, self.prescrape_threads, self.prescrape_sources, self.uncached_results = [], [], [], []
		self.threads, self.providers, self.sources, self.internal_scraper_names, self.remove_scrapers = [], [], [], [], ['external']
		self.rescrape_with_all, self.rescrape_with_episode_group, self.rescrape_with_tb_usenet_search = False, False, False
		self.force_tb_usenet_search, self.usenet_only = False, False
		self.clear_properties, self.filters_ignored, self.active_folders, self.resolve_dialog_made, self.episode_group_used = True, False, False, False, False
		self.sources_total = self.sources_4k = self.sources_1080p = self.sources_720p = self.sources_sd = 0
		self.prescrape, self.disabled_ext_ignored, self.default_ext_only = 'true', 'false', 'false'
		self.ext_name, self.ext_folder, self.provider_defaults, self.ext_sources = '', '', [], None
		self.progress_dialog, self.progress_thread = None, None
		self.playing_filename = ''
		self.a4k_subtitles_api, self.a4k_subtitles_checked, self.subtitle_search_cache = None, False, {}
		self.subtitle_selector_integration, self.subtitle_selector_checked = None, False
		self.count_tuple = (('sources_4k', '4K', self._quality_length), ('sources_1080p', '1080p', self._quality_length), ('sources_720p', '720p', self._quality_length),
							('sources_sd', '', self._quality_length_sd), ('sources_total', '', self._quality_length_final))

	def playback_prep(self, params=None):
		hide_busy_dialog()
		if params: self.params = params
		params_get = self.params.get
		self.play_type, self.background, self.prescrape = params_get('play_type', ''), params_get('background', 'false') == 'true', params_get('prescrape', self.prescrape) == 'true'
		self.random, self.random_continual = params_get('random', 'false') == 'true', params_get('random_continual', 'false') == 'true'
		if self.play_type:
			if self.play_type == 'autoplay_nextep': self.autoplay_nextep, self.autoscrape_nextep = True, False
			elif self.play_type == 'random_continual': self.autoplay_nextep, self.autoscrape_nextep = False, False
			else: self.autoplay_nextep, self.autoscrape_nextep = False, True
		else: self.autoplay_nextep, self.autoscrape_nextep = autoplay_next_episode(), autoscrape_next_episode()
		self.autoscrape = self.autoscrape_nextep and self.background
		self.auto_rescrape_with_all, self.auto_episode_group = auto_rescrape_with_all(), auto_episode_group()
		self.auto_tb_usenet_search = auto_tb_usenet_search()
		self.nextep_settings, self.disable_autoplay_next_episode = params_get('nextep_settings', {}), params_get('disable_autoplay_next_episode', 'false') == 'true'
		self.ignore_scrape_filters = params_get('ignore_scrape_filters', 'false') == 'true'
		self.disabled_ext_ignored = params_get('disabled_ext_ignored', self.disabled_ext_ignored) == 'true'
		self.default_ext_only = params_get('default_ext_only', self.default_ext_only) == 'true'
		# Scrape Usenet (context menu): only Usenet results, always a source list, no "no results, retry with..." chain.
		self.usenet_only = params_get('usenet_only', 'false') == 'true'
		if self.usenet_only:
			self.prescrape, self.force_tb_usenet_search = False, True
			self.rescrape_with_all = self.rescrape_with_episode_group = self.rescrape_with_tb_usenet_search = True
		self.folders_ignore_filters = get_setting('fenlight.results.folders_ignore_filters', 'false') == 'true'
		self.filter_size_method = int(get_setting('fenlight.results.filter_size_method', '0'))
		self.media_type, self.tmdb_id = params_get('media_type'), params_get('tmdb_id')		
		self.custom_title, self.custom_year = params_get('custom_title', None), params_get('custom_year', None)
		self.episode_group_label = params_get('episode_group_label', '')
		if self.media_type == 'episode':
			self.season, self.episode = int(params_get('season')), int(params_get('episode'))
			self.custom_season, self.custom_episode = params_get('custom_season', None), params_get('custom_episode', None)
			self.check_episode_group()
		else: self.season, self.episode, self.custom_season, self.custom_episode = '', '', '', ''
		if self.usenet_only: self.autoplay = False
		elif 'autoplay' in self.params: self.autoplay = params_get('autoplay', 'false') == 'true'
		else: self.autoplay = auto_play(self.media_type)
		self.get_meta()
		self.determine_scrapers_status()
		self.sleep_time, self.provider_sort_ranks, self.scraper_settings = 100, provider_sort_ranks(), scraping_settings()
		self.include_prerelease_results, self.ignore_results_filter, self.limit_resolve = include_prerelease_results(), ignore_results_filter(), limit_resolve()
		self.sort_function, self.quality_filter = results_sort_order(), self._quality_filter()
		self.include_unknown_size = get_setting('fenlight.results.size_unknown', 'false') == 'true'
		self.make_search_info()
		if self.autoscrape: self.autoscrape_nextep_handler()
		else: return self.get_sources()

	def check_episode_group(self):
		try:
			if any([self.custom_season, self.custom_episode]) or 'skip_episode_group_check' in self.params: return
			group_info = episode_groups_cache.get(self.tmdb_id)
			if not group_info: return
			group_details = metadata.group_episode_data(metadata.group_details(group_info['id']), None, self.season, self.episode)
			if group_details:
				self.custom_season, self.custom_episode, self.episode_group_used = group_details['season'], group_details['episode'], True
				self.episode_group_label = '[B]CUSTOM GROUP: S%02dE%02d[/B]' % (self.custom_season, self.custom_episode)
		except: self.custom_season, self.custom_episode = None, None

	def determine_scrapers_status(self):
		if self.usenet_only:
			self.active_internal_scrapers, self.remove_scrapers, self.active_external = settings.usenet_scrapers(), [], False
			return
		self.active_internal_scrapers = active_internal_scrapers()
		if not 'external' in self.active_internal_scrapers and (self.disabled_ext_ignored or self.default_ext_only): self.active_internal_scrapers.append('external')
		self.active_external = 'external' in self.active_internal_scrapers
		if self.active_external:
			self.debrid_enabled = debrid_enabled()
			if not self.debrid_enabled: return self.disable_external('No Debrid Services Enabled')
			self.ext_folder, self.ext_name = external_scraper_info()
			if not self.ext_folder or not self.ext_name: return self.disable_external('Error Importing External Module')

	def get_sources(self):
		if not self.progress_dialog and not self.background: self._make_progress_dialog()
		results = []
		if self.prescrape and any(x in self.active_internal_scrapers for x in default_internal_scrapers):
			if self.prepare_internal_scrapers():
				results = self.collect_prescrape_results()
				if results: results = self.process_results(results)
		if not results:
			self.prescrape = False
			self.prepare_internal_scrapers()
			if self.active_external: self.activate_external_providers()
			elif not self.active_internal_scrapers: self._kill_progress_dialog()
			self.orig_results = self.collect_results()
			if not self.orig_results and not self.active_external: self._kill_progress_dialog()
			results = self.process_results(self.orig_results)
		if not results: return self._process_post_results()
		if self.autoscrape: return results
		else: return self.play_source(results)

	def collect_results(self):
		self.sources.extend(self.prescrape_sources)
		threads_append = self.threads.append
		if self.active_folders: self.append_folder_scrapers(self.providers)
		self.providers.extend(self.internal_sources())
		if self.providers:
			for i in self.providers: threads_append(Thread(target=self.activate_providers, args=(i[0], i[1], False), name=i[2]))
			[i.start() for i in self.threads]
		if self.active_external or self.background:
			if self.active_external:
				if any((i[0] == 'comet' for i in self.external_providers)):
					debrid_service = self.debrid_enabled[0]
					debrid_token = get_setting('fenlight.%s' % debrid_token_dict[debrid_service])
				else: debrid_service, debrid_token = '', ''
				self.external_args = (self.meta, self.external_providers, self.debrid_enabled, debrid_service, debrid_token, self.internal_scraper_names,
										self.prescrape_sources, self.progress_dialog, self.disabled_ext_ignored)
				self.activate_providers('external', external, False)
			if self.background: [i.join() for i in self.threads]
		elif self.active_internal_scrapers: self.scrapers_dialog()
		return self.sources

	def collect_prescrape_results(self):
		threads_append = self.prescrape_threads.append
		if self.active_folders:
			if self.autoplay or check_prescrape_sources('folders', self.media_type):
				self.append_folder_scrapers(self.prescrape_scrapers)
				self.remove_scrapers.append('folders')
		self.prescrape_scrapers.extend(self.internal_sources(True))
		if not self.prescrape_scrapers: return []
		for i in self.prescrape_scrapers: threads_append(Thread(target=self.activate_providers, args=(i[0], i[1], True), name=i[2]))
		[i.start() for i in self.prescrape_threads]
		self.remove_scrapers.extend(i[2] for i in self.prescrape_scrapers)
		if self.background: [i.join() for i in self.prescrape_threads]
		else: self.scrapers_dialog()
		return self.prescrape_sources

	def process_results(self, results):
		if self.prescrape: self.all_scrapers = self.active_internal_scrapers
		else:
			self.all_scrapers = list(set(self.active_internal_scrapers + self.remove_scrapers))
			clear_property('fs_filterless_search')
		self.uncached_results = self.sort_results([i for i in results if 'Uncached' in i.get('cache_provider', '')])
		results = [i for i in results if not i in self.uncached_results]
		if self.ignore_scrape_filters:
			self.filters_ignored = True
			results = self.sort_results(results)
		else:
			results = self.sort_results(results)
			results = self.filter_results(results)
			results = self.filter_audio(results)
			for file_type in filter_keys: results = self.special_filter(results, file_type)
		results = self.sort_preferred_autoplay(results)
		results = self.sort_subtitle_ready_autoplay(results)
		results = self.sort_first(results)
		results = self.sort_multi_episode_last(results)
		return results

	def sort_multi_episode_last(self, results):
		"""A source that is one file covering several episodes (S01E01E02, S01.e01.e02.e03) is a last resort.

		Playback starts at its first episode and matching subtitles are rare, so every
		other source, in its existing order, comes first. A range in a torrent name
		(S01E01-E08) is a pack of separate files and keeps its place. So does a file
		whose extra episodes TMDB does not list: there TMDB counts the file as this one
		episode (Abbott Elementary S03E01 "Career Day (1) / Career Day (2)" has no E02).
		"""
		if self.media_type != 'episode' or not results: return results
		try:
			listed = getattr(self, 'season_episode_numbers', None) or set()
			season, episode = self.get_season(), self.get_episode()

			def last_resort(item):
				span = multi_episode_span(item.get('name') or '', release=True)
				if not span: return False
				span_season, first, last = span
				if listed and span_season == season and first == episode and not any(e in listed for e in range(first + 1, last + 1)):
					return False
				return True
			multi = [i for i in results if last_resort(i)]
			kept = [i for i in results if not i in multi and multi_episode_span(i.get('name') or '', release=True)]
			if kept:
				logger('Fen Light Patched', 'Multi-episode sources kept in place: TMDB lists them as one episode | count=%s | names=%s' % (
					len(kept), ' | '.join((i.get('name') or '')[:80] for i in kept[:5])))
			if not multi: return results
			logger('Fen Light Patched', 'Multi-episode sources moved last | count=%s | names=%s' % (
				len(multi), ' | '.join((i.get('name') or '')[:80] for i in multi[:5])))
			return [i for i in results if not i in multi] + multi
		except: return results

	def sort_results(self, results):
		for item in results:
			provider = item['scrape_provider']
			if provider == 'external': account_type = item['debrid'].lower()
			else: account_type = provider.lower()
			item['provider_rank'] = self._get_provider_rank(account_type)
			item['quality_rank'] = self._get_quality_rank(item.get('quality', 'SD'))
		results.sort(key=self.sort_function)
		results = self._sort_uncached_results(results)
		return results

	def filter_results(self, results):
		if self.folders_ignore_filters:
			folder_results = [i for i in results if i['scrape_provider'] == 'folders']
			results = [i for i in results if not i in folder_results]
		else: folder_results = []
		results = [i for i in results if self._personal_cloud_result(i) or i['quality'] in self.quality_filter]
		if self.filter_size_method:
			min_size = string_to_float(get_setting('fenlight.results.%s_size_min' % self.media_type, '0'), '0') / 1000
			if min_size == 0.0 and not self.include_unknown_size: min_size = 0.02
			if self.filter_size_method == 1:
				duration = self.meta['duration'] or (5400 if self.media_type == 'movie' else 2400)
				max_size = ((0.125 * (0.90 * string_to_float(get_setting('results.line_speed', '25'), '25'))) * duration)/1000
			elif self.filter_size_method == 2:
				max_size = string_to_float(get_setting('fenlight.results.%s_size_max' % self.media_type, '10000'), '10000') / 1000
			results = [i for i in results if self._personal_cloud_result(i) or i['scrape_provider'] == 'folders' or min_size <= i['size'] <= max_size]
		results += folder_results
		return results

	def _personal_cloud_result(self, item):
		provider = item.get('scrape_provider')
		if not provider in cloud_scrapers: return False
		return not (provider == 'tb_cloud' and item.get('direct_debrid_link') in ('usenet_search', 'aiostreams_usenet'))

	def filter_audio(self, results):
		return [i for i in results if self._personal_cloud_result(i) or not any(x in i['extraInfo'] for x in audio_filters())]

	def special_filter(self, results, file_type):
		enable_setting, key = filter_status(file_type), filter_keys[file_type]
		if key == '[B]HEVC[/B]' and enable_setting == 0:
			hevc_max_quality = self._get_quality_rank(get_setting('fenlight.filter.hevc.%s' % ('max_autoplay_quality' if self.autoplay else 'max_quality'), '4K'))
			results = [i for i in results if self._personal_cloud_result(i) or not key in i['extraInfo'] or i['quality_rank'] >= hevc_max_quality]
		if enable_setting == 1:
			if key == '[B]D/VISION[/B]' and filter_status('hdr') == 0:
				results = [i for i in results if self._personal_cloud_result(i) or all(x in i['extraInfo'] for x in (key, '[B]HDR[/B]')) or not key in i['extraInfo']]
			else: results = [i for i in results if self._personal_cloud_result(i) or not key in i['extraInfo']]
		return results

	def sort_first(self, results):
		try:
			sort_first_scrapers = []
			if 'folders' in self.all_scrapers and sort_to_top('folders'): sort_first_scrapers.append('folders')
			sort_first_scrapers.extend([i for i in self.all_scrapers if i in cloud_scrapers and sort_to_top(i)])
			sort_first = [i for i in results if self._personal_cloud_result(i) or (i['scrape_provider'] in sort_first_scrapers
						and not (i.get('scrape_provider') == 'tb_cloud' and i.get('direct_debrid_link') in ('usenet_search', 'aiostreams_usenet')))]
			if not sort_first: return results
			sort_first.sort(key=lambda k: (self._sort_folder_to_top(k['scrape_provider']), k['quality_rank']))
			sort_last = [i for i in results if not i in sort_first]
			results = sort_first + sort_last
		except: pass
		return results

	def sort_preferred_autoplay(self, results):
		if not self.autoplay: return results
		try:
			preferences = preferred_autoplay()
			if not preferences: return results
			preference_results = [i for i in results if any(x in i['extraInfo'] for x in preferences)]
			if not preference_results: return results
			results = [i for i in results if not i in preference_results]
			preference_results = sorted([dict(item, **{'pref_includes': sum([preference_values[preferences.index(x)] for x in [i for i in preferences if i in item['extraInfo']]])}) \
						for item in preference_results], key=lambda k: k['pref_includes'], reverse=True)
			return preference_results + results
		except: return results

	def sort_subtitle_ready_autoplay(self, results):
		if not self.autoplay or not results: return results
		self._write_source_shadow_snapshot(results)
		a4k_api = self._get_a4k_subtitles_api()
		if not a4k_api:
			logger('Fen Light Patched', 'Subtitle retry pool skipped: a4kSubtitles Patched API unavailable')
			return results
		search_params = self._a4k_search_params(a4k_api)
		if not search_params:
			logger('Fen Light Patched', 'Subtitle retry pool skipped: no subtitle language settings available')
			return results
		selector_integration = self._get_subtitle_selector_integration()
		if not selector_integration:
			logger('Fen Light Patched', 'Subtitle retry pool skipped: bundled selector integration unavailable')
			return results
		try:
			subtitle_results = self._gather_a4k_subtitles_once(a4k_api, search_params)
			ranked_results = selector_integration.rank_kodi_sources_by_subtitles(results, subtitle_results or [])
			self._apply_selector_playback_metadata(results, ranked_results, selector_integration)
			subtitle_matches = [item for item in ranked_results if item.get('matched_subtitle') is not None]
			if not subtitle_matches:
				english_fallback = self._build_english_ai_subtitle_fallback(a4k_api, search_params, results, selector_integration)
				if not english_fallback:
					logger('Fen Light Patched', 'Subtitle retry pool found no subtitle-backed autoplay sources | subtitle_results=%s' % len(subtitle_results or []))
					return self._prefer_mkv_for_ai_translation(results, a4k_api, search_params)
				ranked_results, subtitle_matches, subtitle_results = english_fallback
				self._apply_selector_playback_metadata(results, ranked_results, selector_integration)
			promoted_matches = subtitle_matches[:subtitle_fallback_candidate_limit]
			promoted_source_ids = {id(item.get('source')) for item in promoted_matches}
			remaining_results = [item for item in results if not id(item) in promoted_source_ids]
			pool_summary = []
			for item in promoted_matches:
				source = item.get('source') or {}
				matched_subtitle = item.get('matched_subtitle') or {}
				matched_subtitle_name = matched_subtitle.get('name') or (matched_subtitle.get('action_args') or {}).get('filename') or matched_subtitle.get('filename')
				summary = '%s(score=%s reason=%s' % (source.get('name', source.get('display_name', 'UNKNOWN')), item.get('score', 0), item.get('match_reason', 'unknown'))
				if item.get('matched_subtitle_translation_kind'): summary += ' translated=%s' % item.get('matched_subtitle_translation_kind')
				if item.get('selector_requires_ai_translation'): summary += ' ai_translate=%s->%s' % (item.get('selector_ai_translation_source_language', ''), item.get('selector_ai_translation_target_language', ''))
				if matched_subtitle_name: summary += ' subtitle=%s' % matched_subtitle_name
				summary += ')'
				pool_summary.append(summary)
			logger('Fen Light Patched', 'Subtitle retry pool promoted %s/%s source(s) before raw order fallback | pool=%s' % (
				len(promoted_matches), len(subtitle_matches), ' | '.join(pool_summary) or 'None'))
			return [item.get('source') for item in promoted_matches] + remaining_results
		except:
			logger('Fen Light Patched', 'Subtitle retry pool exception | error=%s' % traceback.format_exc().replace('\n', ' | '))
			return results

	def _prefer_mkv_for_ai_translation(self, results, a4k_api, search_params):
		"""No Dutch subtitle and no English one for any source's release: AI translation needs English text from the video itself.

		a4kSubtitles reads an English track only from a Matroska file, and MKV rips are the ones that tend to
		ship an English .srt in the torrent, so MKV sources move up, unknown containers keep the middle and
		MP4/AVI/other bare containers go last. Order within each group is kept.
		"""
		try:
			if not self._a4k_ai_translation_enabled(a4k_api): return results
			target_language = str(search_params.get('preferredlanguage') or '').strip().lower()
			if not target_language or target_language in ('english', 'eng', 'en'): return results
			def _container_rank(source):
				name = str(source.get('name') or source.get('display_name') or '').lower()
				if name.endswith('.mkv'): return 0
				if name.endswith(('.mp4', '.m4v', '.avi', '.wmv', '.mpg', '.mpeg', '.ts', '.m2ts', '.mov')): return 2
				info = [i.strip().upper() for i in str(source.get('extraInfo') or '').replace('[B]', '').replace('[/B]', '').split('|')]
				if 'MKV' in info: return 0
				if any(i in info for i in ('AVI', 'MPEG', 'WMV')): return 2
				return 1
			ranked = sorted(results, key=_container_rank)
			if [id(i) for i in ranked] != [id(i) for i in results]:
				logger('Fen Light Patched', 'AI translation will need English text from the video: MKV sources moved up | first=%s' % (
					ranked[0].get('name') or ranked[0].get('display_name') or 'UNKNOWN'))
			return ranked
		except:
			logger('Fen Light Patched', 'MKV preference skipped | error=%s' % traceback.format_exc().replace('\n', ' | '))
			return results

	def _build_english_ai_subtitle_fallback(self, a4k_api, primary_search_params, results, selector_integration):
		if not self._a4k_ai_translation_enabled(a4k_api): return None
		target_language = primary_search_params.get('preferredlanguage') or ''
		if str(target_language or '').strip().lower() in ('english', 'eng', 'en'): return None
		english_search_params = self._a4k_search_params(
			a4k_api,
			languages=['English'],
			preferred_language='English',
			strip_english_for_ai=False,
		)
		if not english_search_params: return None
		subtitle_results = self._gather_a4k_subtitles_once(
			a4k_api,
			english_search_params,
			service_names=('opensubtitles',),
			cache_label='english_ai_fallback',
		)
		if not subtitle_results:
			logger('Fen Light Patched', 'English AI subtitle fallback found no OpenSubtitles results')
			return None
		ranked_results = selector_integration.rank_kodi_sources_by_subtitles(results, subtitle_results)
		subtitle_matches = [item for item in ranked_results if item.get('matched_subtitle') is not None]
		if not subtitle_matches:
			logger('Fen Light Patched', 'English AI subtitle fallback found no subtitle-backed autoplay sources | subtitle_results=%s' % len(subtitle_results))
			return None
		for item in subtitle_matches:
			item['selector_requires_ai_translation'] = True
			item['selector_ai_translation_source_language'] = 'English'
			item['selector_ai_translation_target_language'] = target_language
			item['selector_ai_translation_reason'] = 'opensubtitles_english_fallback'
		logger('Fen Light Patched', 'English AI subtitle fallback using OpenSubtitles results | matches=%s results=%s target=%s' % (
			len(subtitle_matches), len(subtitle_results), target_language))
		return (ranked_results, subtitle_matches, subtitle_results)

	def _get_a4k_subtitles_api(self):
		if self.a4k_subtitles_checked: return self.a4k_subtitles_api
		self.a4k_subtitles_checked = True
		try:
			append_module_to_syspath(a4k_subtitles_addon_path)
			self.a4k_subtitles_api = manual_function_import('a4kSubtitles.api', 'A4kSubtitlesApi')()
			logger('Fen Light Patched', 'Subtitle retry pool connected to a4kSubtitles Patched API')
		except: self.a4k_subtitles_api = None
		return self.a4k_subtitles_api

	def _get_subtitle_selector_integration(self):
		if self.subtitle_selector_checked: return self.subtitle_selector_integration
		self.subtitle_selector_checked = True
		try:
			module_names = ('fenlightsubs.integration', 'fenlightsubs.subtitle_selector', 'fenlightsubs')
			for module_name in module_names:
				sys.modules.pop(module_name, None)
			self.subtitle_selector_integration = manual_module_import('fenlightsubs.integration')
			subtitle_selector_module = manual_module_import('fenlightsubs.subtitle_selector')
			logger('Fen Light Patched', 'Subtitle retry pool connected to bundled selector integration | module=%s | selector=%s' % (
				getattr(self.subtitle_selector_integration, '__file__', 'unknown'),
				getattr(subtitle_selector_module, '__file__', 'unknown')))
		except:
			self.subtitle_selector_integration = None
			logger('Fen Light Patched', 'Subtitle retry pool failed to connect to bundled selector integration | error=%s' % traceback.format_exc().replace('\n', ' | '))
		return self.subtitle_selector_integration

	def _clear_selector_playback_metadata(self, source):
		for key in (
			'selector_source_key',
			'selector_match_score',
			'selector_match_reason',
			'selector_used_comments_fallback',
			'selector_matched_subtitle',
			'selector_matched_subtitle_translation_kind',
			'selector_requires_ai_translation',
			'selector_ai_translation_source_language',
			'selector_ai_translation_target_language',
			'selector_ai_translation_reason',
			'selector_should_notify_translated_subtitle_fallback',
			'selector_translated_subtitle_notification',
			'selector_subtitle_payload',
		):
			source.pop(key, None)

	def _apply_selector_playback_metadata(self, results, ranked_results, selector_integration):
		ranked_by_source_id = {id(item.get('source')): item for item in ranked_results}
		for source in results:
			self._clear_selector_playback_metadata(source)
			source.update(selector_integration.build_kodi_selector_playback_metadata(source, ranked_by_source_id.get(id(source))))

	def _a4k_ai_translation_enabled(self, a4k_api):
		try:
			core = getattr(a4k_api, 'core', None)
			if not core or not core.kodi.get_bool_setting('general', 'use_ai'): return False
			ai_api_key = core.kodi.get_setting('general', 'ai_api_key')
			ai_model = core.kodi.get_setting('general', 'ai_model')
			return bool(ai_api_key and ai_model)
		except:
			return False

	def _remove_english_subtitle_search_languages(self, languages, preferred_language):
		if str(preferred_language or '').strip().lower() in ('english', 'eng', 'en'): return languages
		filtered = [item for item in languages if str(item or '').strip().lower() not in ('english', 'eng', 'en')]
		if len(filtered) != len(languages):
			logger('Fen Light Patched', 'Subtitle retry pool removed English search language while AI translation is enabled')
		return filtered or [preferred_language]

	def _a4k_search_params(self, a4k_api=None, languages=None, preferred_language=None, strip_english_for_ai=True):
		try:
			if languages is None:
				languages = jsonrpc_get_system_setting('subtitles.languages', [])
			if preferred_language is None:
				preferred_language = jsonrpc_get_system_setting('locale.subtitlelanguage', 'default')
			if isinstance(languages, str): languages = [languages]
			languages = [i for i in languages if i not in (None, '', 'none')]
			if not languages and preferred_language not in (None, '', 'none'): languages = [preferred_language]
			if not languages: return None
			if preferred_language in (None, '', 'none'): preferred_language = languages[0]
			if strip_english_for_ai and a4k_api and self._a4k_ai_translation_enabled(a4k_api):
				languages = self._remove_english_subtitle_search_languages(languages, preferred_language)
			return {'action': 'search', 'languages': ','.join(languages), 'preferredlanguage': preferred_language}
		except: return None

	def _gather_a4k_subtitles_once(self, a4k_api, search_params, service_names=None, cache_label=''):
		cache_key = self._subtitle_search_cache_key(search_params, service_names, cache_label)
		if cache_key in self.subtitle_search_cache:
			cached_results = self.subtitle_search_cache[cache_key]
			logger('Fen Light Patched', 'Subtitle retry pool cache hit | results=%s' % self._a4k_results_debug_summary(cached_results))
			return cached_results
		video_meta = self._a4k_search_video_meta()
		search_settings = self._a4k_search_settings(a4k_api, service_names)
		results = a4k_api.search(search_params, settings=search_settings, video_meta=video_meta)
		if not isinstance(results, list): results = []
		if service_names:
			service_names = set(service_names)
			results = [item for item in results if item.get('service_name') in service_names]
		logger('Fen Light Patched', 'Subtitle retry pool gathered subtitles once | filename=%s | languages=%s | services=%s | results=%s' % (
			video_meta.get('filename', ''), search_params.get('languages', ''), ','.join(service_names or []) or 'enabled', self._a4k_results_debug_summary(results)))
		self.subtitle_search_cache[cache_key] = results
		return results

	def _a4k_search_settings(self, a4k_api, service_names=None):
		search_settings = {'general.results_limit': str(subtitle_selector_results_limit)}
		if not service_names: return search_settings
		enabled_services = set(service_names)
		try:
			available_services = getattr(getattr(a4k_api, 'core', None), 'services', {}) or {}
			for service_name in available_services:
				search_settings['%s.enabled' % service_name] = 'true' if service_name in enabled_services else 'false'
		except:
			pass
		return search_settings

	def _subtitle_search_cache_key(self, search_params, service_names=None, cache_label=''):
		return '%s|%s|%s|%s|%s|%s|%s|%s|%s' % (
			self.media_type,
			self.meta.get('imdb_id', '') or '',
			self.meta.get('tmdb_id', '') or self.tmdb_id or '',
			self.meta.get('season', '') or '',
			self.meta.get('episode', '') or '',
			search_params.get('languages', '') or '',
			search_params.get('preferredlanguage', '') or '',
			','.join(service_names or []),
			cache_label or '',
		)

	def _a4k_result_names(self, result):
		names = []
		for key in ('name', 'release', 'filename'):
			value = result.get(key, '')
			if value and not value in names: names.append(value)
		action_args = result.get('action_args', {})
		if action_args:
			for key in ('filename', 'release'):
				value = action_args.get(key, '')
				if value and not value in names: names.append(value)
		return names

	def _a4k_results_debug_summary(self, results):
		try:
			if results is None: return 'type=None count=0'
			if not isinstance(results, list): return 'type=%s' % type(results).__name__
			if not results: return 'type=list count=0'
			sample_names = []
			for result in results[:3]:
				for name in self._a4k_result_names(result):
					if name and not name in sample_names:
						sample_names.append(name)
				if len(sample_names) >= 3: break
			first_keys = ','.join(sorted(results[0].keys())[:6]) if isinstance(results[0], dict) else type(results[0]).__name__
			return 'type=list count=%s sample_keys=%s sample_names=%s' % (len(results), first_keys or 'None', ' | '.join(sample_names[:3]) or 'None')
		except:
			return 'debug_error=%s' % traceback.format_exc().replace('\n', ' | ')

	def _a4k_search_video_meta(self):
		release_name = self._subtitle_search_filename()
		imdb_id = str(self.meta.get('imdb_id', '') or '')
		tmdb_id = str(self.meta.get('tmdb_id', '') or self.tmdb_id or '')
		meta = {'version': kodi_utils.get_infolabel('System.BuildVersionCode') or '20.0.0', 'year': str(self.meta.get('year', '') or ''),
				'season': str(self.meta.get('season', '') or ''), 'episode': str(self.meta.get('episode', '') or ''), 'tvshow': '', 'title': '', '_title': '',
					'imdb_id': imdb_id, 'tmdb_id': tmdb_id, 'parent_imdb_id': '', 'parent_tmdb_id': '', 'tv_show_imdb_id': '', 'tv_show_tmdb_id': '',
					'url': '', 'filename': release_name, 'filesize': '', 'filehash': ''}
		if self.media_type == 'movie':
			title = self.meta.get('original_title') or self.meta.get('title') or ''
			meta.update({'title': title, '_title': title})
		else:
			tvshow_title = self.meta.get('original_title') or self.meta.get('english_title') or self.meta.get('title') or ''
			episode_title = self.meta.get('ep_name') or ''
			parent_imdb_id = str(self.meta.get('parent_imdb_id') or self.meta.get('tv_show_imdb_id') or imdb_id or '')
			parent_tmdb_id = str(self.meta.get('parent_tmdb_id') or self.meta.get('tv_show_tmdb_id') or tmdb_id or '')
			meta.update({'tvshow': tvshow_title, 'title': episode_title, '_title': episode_title or tvshow_title,
				'parent_imdb_id': parent_imdb_id, 'tv_show_imdb_id': parent_imdb_id,
				'parent_tmdb_id': parent_tmdb_id, 'tv_show_tmdb_id': parent_tmdb_id})
		return meta

	def _subtitle_search_filename(self):
		def clean_part(value):
			cleaned = clean_file_name(safe_string(remove_accents(value or '')))
			return '.'.join([part for part in cleaned.split() if part])
		if self.media_type == 'movie':
			title = clean_part(self.meta.get('original_title') or self.meta.get('title') or '')
			year = str(self.meta.get('year', '') or '').strip()
			filename_parts = [part for part in (title, year) if part]
		else:
			show_title = clean_part(self.meta.get('original_title') or self.meta.get('english_title') or self.meta.get('title') or '')
			episode_title = clean_part(self.meta.get('ep_name') or '')
			try: season_episode = 'S%02dE%02d' % (int(self.meta.get('season') or 0), int(self.meta.get('episode') or 0))
			except: season_episode = ''
			filename_parts = [part for part in (show_title, season_episode, episode_title) if part]
		filename = '.'.join(filename_parts).strip('.')
		if not filename: filename = str(self.meta.get('imdb_id', '') or self.meta.get('title', '') or 'subtitle_search')
		if '.' not in filename: filename = '%s.mkv' % filename
		return filename

	def _shadow_snapshot_dir(self):
		return kodi_utils.translatePath(subtitle_selector_shadow_dir)

	def _shadow_snapshot_enabled(self):
		return os.path.exists(kodi_utils.translatePath(subtitle_selector_shadow_enable_path))

	def _shadow_snapshot_match_key(self):
		season = self.meta.get('season')
		episode = self.meta.get('episode')
		if season in (None, '', -1, '-1'): season = ''
		if episode in (None, '', -1, '-1'): episode = ''
		return '%s|%s|%s|%s|%s' % (
			self.media_type,
			self.meta.get('imdb_id', '') or '',
			season,
			episode,
			self.meta.get('title') or '',
		)

	def _shadow_snapshot_safe_name(self, value):
		return ''.join(i if i.isalnum() else '_' for i in value).strip('_') or 'latest'

	def _shadow_snapshot_meta(self):
		return {
			'media_type': self.media_type,
			'title': self.meta.get('title') or '',
			'english_title': self.meta.get('english_title') or '',
			'year': str(self.meta.get('year') or ''),
			'imdb_id': self.meta.get('imdb_id') or '',
			'tmdb_id': self.meta.get('tmdb_id') or self.tmdb_id,
			'season': self.meta.get('season'),
			'episode': self.meta.get('episode'),
			'ep_name': self.meta.get('ep_name'),
		}

	def _shadow_snapshot_result(self, result):
		return {
			'name': result.get('name'),
			'display_name': result.get('display_name'),
			'quality': result.get('quality'),
			'size': result.get('size'),
			'size_label': result.get('size_label'),
			'extraInfo': result.get('extraInfo'),
			'scrape_provider': result.get('scrape_provider'),
			'source': result.get('source'),
			'provider': result.get('provider'),
			'debrid': result.get('debrid'),
			'cache_provider': result.get('cache_provider'),
		}

	def _write_source_shadow_snapshot(self, results):
		if not self._shadow_snapshot_enabled(): return
		try:
			directory = self._shadow_snapshot_dir()
			os.makedirs(directory, exist_ok=True)
			timestamp = int(time.time() * 1000)
			match_key = self._shadow_snapshot_match_key()
			serialized_results = [self._shadow_snapshot_result(item) for item in results]
			payload = {
				'snapshot_type': 'fenlight_sources',
				'timestamp': timestamp,
				'match_key': match_key,
				'meta': self._shadow_snapshot_meta(),
				'results': serialized_results,
			}
			json_data = json.dumps(payload, indent=2)
			history_path = os.path.join(directory, 'sources_%s.json' % timestamp)
			latest_path = os.path.join(directory, 'latest_sources.json')
			match_latest_path = os.path.join(directory, 'latest_sources_%s.json' % self._shadow_snapshot_safe_name(match_key))
			for target in (history_path, latest_path, match_latest_path):
				with open(target, 'w') as file_handle:
					file_handle.write(json_data)
			logger('Fen Light Patched', 'Source shadow snapshot saved | path=%s | count=%s' % (history_path, len(serialized_results)))
		except:
			logger('Fen Light Patched', 'Source shadow snapshot write failed | error=%s' % traceback.format_exc().replace('\n', ' | '))

	def prepare_internal_scrapers(self):
		if self.active_external and len(self.active_internal_scrapers) == 1: return
		active_internal_scrapers = [i for i in self.active_internal_scrapers if not i in self.remove_scrapers]
		if self.prescrape and not self.active_external and all([check_prescrape_sources(i, self.media_type) for i in active_internal_scrapers]): return False
		if 'folders' in active_internal_scrapers:
			self.folder_info = [i for i in self.get_folderscraper_info() if source_folders_directory(self.media_type, i[1])]
			if self.folder_info:
				self.active_folders = True
				self.internal_scraper_names = [i for i in active_internal_scrapers if not i == 'folders'] + [i[0] for i in self.folder_info]
			else: self.internal_scraper_names = [i for i in active_internal_scrapers if not i == 'folders']
		else:
			self.folder_info = []
			self.internal_scraper_names = active_internal_scrapers[:]
		self.active_internal_scrapers = active_internal_scrapers
		if self.clear_properties: self._clear_properties()
		return True

	def activate_providers(self, module_type, function, prescrape):
		sources = self._get_module(module_type, function).results(self.search_info)
		if not sources: return
		if prescrape: self.prescrape_sources.extend(sources)
		else: self.sources.extend(sources)

	def activate_external_providers(self):
		if not self.import_external_scrapers(): return self.disable_external('Error Importing External Module')
		self.external_providers = self.external_sources()
		if not self.external_providers: self.disable_external('No External Providers Enabled')
	
	def import_external_scrapers(self):
		try:
			append_module_to_syspath('special://home/addons/%s/lib' % self.ext_folder)
			try: self.ext_sources = manual_module_import('%s.sources_%s' % (self.ext_name, self.ext_name))
			except:
				manual_function_import(self.ext_name, 'sources')
				self.ext_sources = None
			self.provider_defaults = [k.split('.')[1] for k, v in manual_function_import('%s.modules.control' % self.ext_name, 'getProviderDefaults')().items() if v == 'true']
		except: return False
		return True

	def disable_external(self, line1=''):
		if line1: notification(line1, 2000)
		try: self.active_internal_scrapers.remove('external')
		except: pass
		self.active_external, self.external_providers = False, []

	def internal_sources(self, prescrape=False):
		active_sources = [i for i in self.active_internal_scrapers if i in internal_include_list]
		try: sourceDict = [('internal', manual_function_import('scrapers.%s' % i, 'source'), i) for i in active_sources \
												if not (prescrape and not check_prescrape_sources(i, self.media_type))]
		except: sourceDict = []
		return sourceDict

	def external_sources(self):
		try:
			all_sources = self.ext_sources.total_providers['torrents']
			if self.disabled_ext_ignored: active_sources = all_sources
			elif self.default_ext_only: active_sources = [i for i in self.provider_defaults if i in all_sources]
			else: active_sources = [i for i in all_sources if json.loads(get_property('%s_settings' % self.ext_name)).get('provider.%s' % i, 'false') == 'true']
			sourceDict = [(i, manual_function_import('%s.sources_%s.%s.%s' % (self.ext_name, self.ext_name, 'torrents', i), 'source')) for i in active_sources]
		except: sourceDict = self.legacy_external_sources()
		return sourceDict

	def legacy_external_sources(self):
		try: sourceDict = manual_function_import(self.ext_name, 'sources')(specified_folders=['torrents'], ret_all=self.disabled_ext_ignored)
		except: sourceDict = []
		return sourceDict

	def folder_sources(self):
		def import_info():
			for item in self.folder_info:
				scraper_name = item[0]
				module = manual_function_import('scrapers.folders', 'source')
				yield ('folders', (module, (item[1], scraper_name, item[2])), scraper_name)
		sourceDict = list(import_info())
		try: sourceDict = list(import_info())
		except: sourceDict = []
		return sourceDict

	def play_source(self, results):
		if self.background or self.autoplay: return self.play_file(results)
		return self.display_results(results)

	def append_folder_scrapers(self, current_list):
		current_list.extend(self.folder_sources())

	def get_folderscraper_info(self):
		folder_info = [(get_setting('fenlight.%s.display_name' % i), i, source_folders_directory(self.media_type, i)) for i in folder_scrapers]
		return [i for i in folder_info if not i[0] in (None, 'None', '') and i[2]]

	def scrapers_dialog(self):
		def _scraperDialog():
			monitor = xbmc_monitor()
			start_time = time.time()
			while not self.progress_dialog.iscanceled() and not monitor.abortRequested():
				try:
					remaining_providers = [x.getName() for x in _threads if x.is_alive() is True]
					self._process_internal_results()
					current_progress = max((time.time() - start_time), 0)
					line1 = ', '.join(remaining_providers).upper()
					percent = int((current_progress/float(scraper_timeout))*100)
					self.progress_dialog.update_scraper(self.sources_sd, self.sources_720p, self.sources_1080p, self.sources_4k, self.sources_total, line1, percent)
					sleep(self.sleep_time)
					if len(remaining_providers) == 0: break
					if percent >= 100: break
				except Exception as exc:
					logger('Fen Light Patched', 'Scraper progress failed | error=%s' % type(exc).__name__)
					return self._kill_progress_dialog()
		if self.prescrape: scraper_list, _threads = self.prescrape_scrapers, self.prescrape_threads
		else: scraper_list, _threads = self.providers, self.threads
		self.internal_scrapers = self._get_active_scraper_names(scraper_list)
		if not self.internal_scrapers: return
		_scraperDialog()

	def display_results(self, results):
		window_format, window_number = results_format()
		action, chosen_item = open_window(('windows.sources', 'SourcesResults'), 'sources_results.xml',
				window_format=window_format, window_id=window_number, results=results, meta=self.meta, episode_group_label=self.episode_group_label,
				scraper_settings=self.scraper_settings, prescrape=self.prescrape, filters_ignored=self.filters_ignored, uncached_results=self.uncached_results)
		if not action: return self._cancel_manual_source_browse()
		elif action == 'play': return self.play_file(results, chosen_item)
		elif self.prescrape and action == 'perform_full_search':
			self.prescrape, self.clear_properties = False, False
			return self.get_sources()

	def _cancel_manual_source_browse(self):
		try:
			from modules.kodi_utils import addon_path, container_refresh, make_listitem, path_join, set_resolved_url
			playback_state = watched_status.local_playback_state(self.media_type, self.tmdb_id, self.season, self.episode)
			self._kill_progress_dialog()
			listitem = make_listitem()
			listitem.setPath(path_join(addon_path(), 'resources/media/playback_cancelled.mp4'))
			listitem.setContentLookup(False)
			set_resolved_url(listitem)
			for _ in range(4):
				sleep(500)
				watched_status.restore_local_playback_state(playback_state)
			container_refresh()
		except: pass
		return

	def _get_active_scraper_names(self, scraper_list):
		return [i[2] for i in scraper_list]

	def _process_post_results(self):
		if self.auto_rescrape_with_all in (1, 2) and self.active_external and not self.rescrape_with_all:
			self.rescrape_with_all = True
			if self.auto_rescrape_with_all == 1 or confirm_dialog(heading=self.meta.get('rootname', ''), text='No results.[CR]Retry With All Scrapers?'):
				self.threads, self.disabled_ext_ignored, self.prescrape = [], True, False
				return self.get_sources()
		if self.media_type == 'episode' and self.auto_episode_group in (1, 2) and not self.rescrape_with_episode_group:
			self.rescrape_with_episode_group = True
			if self.auto_episode_group == 1 or confirm_dialog(heading=self.meta.get('rootname', ''), text='No results.[CR]Retry With Custom Episode Group if Possible?'):
				if self.episode_group_used:
					self.params.update({'custom_season': None, 'custom_episode': None, 'episode_group_label': '[B]CUSTOM GROUP: S%02dE%02d[/B]' % (self.season, self.episode),
										'skip_episode_group_check': True})
					self.threads, self.rescrape_with_all, self.disabled_ext_ignored, self.prescrape = [], True, True, False
					return self.playback_prep()
				if self.auto_episode_group == 2:
					from indexers.dialogs import episode_groups_choice
					try: group_id = episode_groups_choice({'meta': self.meta})
					except: group_id = None
				else:
					try: group_id = metadata.episode_groups(self.tmdb_id)[0]['id']
					except: group_id = None
				if group_id:
					try: group_details = metadata.group_episode_data(metadata.group_details(group_id), None, self.season, self.episode)
					except: group_details = None
					if group_details:
						season, episode = group_details['season'], group_details['episode']
						self.params.update({'custom_season': season, 'custom_episode': episode, 'episode_group_label': '[B]CUSTOM GROUP: S%02dE%02d[/B]' % (season, episode)})
						self.threads, self.rescrape_with_episode_group, self.rescrape_with_all, self.disabled_ext_ignored, self.prescrape = [], True, True, True, False
						return self.playback_prep()
		if self._usenet_retry('No results.'): return self.get_sources()
		if self.orig_results and not self.background:
			if self.ignore_results_filter == 0: return self._no_results()
			if self.ignore_results_filter == 1 or confirm_dialog(heading=self.meta.get('rootname', ''), text='No results. Access Filtered Results?'):
				return self._process_ignore_filters()
		return self._no_results()

	def _usenet_retry(self, reason):
		# Usenet as the last resort, once per playback: when a scrape found nothing, or nothing it found would play.
		# Only Usenet the user switched on: Easynews kept for Usenet only (a normal scrape already searched it otherwise).
		if self.auto_tb_usenet_search not in (1, 2) or self.rescrape_with_tb_usenet_search or self.usenet_only: return False
		usenet_scrapers = settings.usenet_scrapers()
		if 'easynews' in usenet_scrapers and not settings.easynews_usenet_only(): usenet_scrapers.remove('easynews')
		if not usenet_scrapers: return False
		if self.auto_tb_usenet_search == 2 and not confirm_dialog(heading=self.meta.get('rootname', ''), text='%s[CR]Retry With Usenet?' % reason): return False
		logger('Fen Light Patched', 'Usenet retry | reason=%s | scrapers=%s' % (reason, ','.join(usenet_scrapers)))
		self.rescrape_with_tb_usenet_search, self.force_tb_usenet_search = True, True
		self.threads, self.providers, self.sources, self.prescrape = [], [], [], False
		self.sources_total = self.sources_4k = self.sources_1080p = self.sources_720p = self.sources_sd = 0
		self.active_external, self.active_folders = False, False
		self.active_internal_scrapers, self.remove_scrapers = usenet_scrapers, []
		self.make_search_info()
		return True

	def _process_ignore_filters(self):
		if self.autoplay: notification('Filters Ignored & Autoplay Disabled')
		self.filters_ignored, self.autoplay = True, False
		results = self.sort_results(self.orig_results)
		results = self.sort_preferred_autoplay(results)
		results = self.sort_first(results)
		results = self.sort_multi_episode_last(results)
		return self.play_source(results)

	def _no_results(self):
		self._kill_progress_dialog()
		hide_busy_dialog()
		if self.background: return notification('[B]Next Up:[/B] No Results', 5000)
		notification('No Results', 2000)

	def get_search_title(self):
		search_title = self.meta.get('custom_title', None) or self.meta.get('english_title') or self.meta.get('title')
		return search_title

	def get_search_year(self):
		year = self.meta.get('custom_year', None) or self.meta.get('year')
		return year

	def get_season(self):
		season = self.meta.get('custom_season', None) or self.meta.get('season')
		try: season = int(season)
		except: season = None
		return season

	def get_episode_premiered(self):
		try:
			if (getattr(self, 'media_type', None) or (getattr(self, 'meta', None) or {}).get('media_type')) != 'episode': return None
			search_info = getattr(self, 'search_info', None) or {}
			return search_info.get('premiered') or getattr(self, 'episode_premiered', None)
		except: return None

	def get_episode(self):
		episode = self.meta.get('custom_episode', None) or self.meta.get('episode')
		try: episode = int(episode)
		except: episode = None
		return episode

	def get_ep_name(self):
		ep_name = None
		if self.meta['media_type'] == 'episode':
			ep_name = self.meta.get('ep_name')
			try: ep_name = safe_string(remove_accents(ep_name))
			except: ep_name = safe_string(ep_name)
		return ep_name

	def _process_internal_results(self):
		for i in self.internal_scrapers:
			win_property = get_property(int_window_prop % i)
			if win_property in ('checked', '', None): continue
			try: sources = json.loads(win_property)
			except: continue
			set_property(int_window_prop % i, 'checked')
			self._sources_quality_count(sources)
	
	def _sources_quality_count(self, sources):
		for item in self.count_tuple: setattr(self, item[0], getattr(self, item[0]) + item[2](sources, item[1]))

	def _quality_filter(self):
		setting = 'results_quality_%s' % self.media_type if not self.autoplay else 'autoplay_quality_%s' % self.media_type
		filter_list = quality_filter(setting)
		if self.include_prerelease_results and 'SD' in filter_list: filter_list += ['SCR', 'CAM', 'TELE']
		return filter_list

	def _get_quality_rank(self, quality):
		return quality_ranks[quality]

	def _get_provider_rank(self, account_type):
		return self.provider_sort_ranks[account_type] or 11

	def _sort_folder_to_top(self, provider):
		if provider == 'folders': return 0
		else: return 1

	def _sort_uncached_results(self, results):
		uncached = [i for i in results if 'Uncached' in i.get('cache_provider', '')]
		cached = [i for i in results if not i in uncached]
		return cached + uncached

	def get_meta(self):
		self.episode_premiered = None
		if self.media_type == 'movie': self.meta = metadata.movie_meta('tmdb_id', self.tmdb_id, tmdb_api_key(), mpaa_region(), get_datetime())
		else:
			try:
				self.meta = metadata.tvshow_meta('tmdb_id', self.tmdb_id, tmdb_api_key(), mpaa_region(), get_datetime())
				episodes_data = metadata.episodes_meta(self.season, self.meta)
				self.season_episode_numbers = set(i['episode'] for i in episodes_data)
				episode_data = [i for i in episodes_data if i['episode'] == self.episode][0]
				ep_thumb = episode_data.get('thumb', None) or self.meta.get('fanart') or ''
				episode_type = episode_data.get('episode_type', '')
				# The episode's own air date, for releases named by date. Kept apart from meta['premiered'],
				# which holds the show's first air date whenever this lookup fails.
				self.episode_premiered = episode_data.get('premiered') or None
				self.meta.update({'season': episode_data['season'], 'episode': episode_data['episode'], 'premiered': episode_data['premiered'], 'episode_type': episode_type,
								'ep_name': episode_data['title'], 'ep_thumb': ep_thumb, 'plot': episode_data['plot'], 'tvshow_plot': self.meta['plot'],
								'custom_season': self.custom_season, 'custom_episode': self.custom_episode})
			except: pass
		self.meta.update({'media_type': self.media_type, 'background': self.background, 'custom_title': self.custom_title, 'custom_year': self.custom_year})

	def make_search_info(self):
		title, year, ep_name = self.get_search_title(), self.get_search_year(), self.get_ep_name()
		aliases = make_alias_dict(self.meta, title)
		expiry_times = get_cache_expiry(self.media_type, self.meta, self.season)
		self.search_info = {'media_type': self.media_type, 'title': title, 'year': year, 'tmdb_id': self.tmdb_id, 'imdb_id': self.meta.get('imdb_id'), 'aliases': aliases,
							'season': self.get_season(), 'episode': self.get_episode(), 'tvdb_id': self.meta.get('tvdb_id'), 'ep_name': ep_name, 'expiry_times': expiry_times,
							'total_seasons': self.meta.get('total_seasons', 1), 'force_tb_usenet_search': self.force_tb_usenet_search,
							'usenet_only': self.usenet_only,
							'premiered': self.get_episode_premiered()}

	def _get_module(self, module_type, function):
		if module_type == 'external': module = function.source(*self.external_args)
		elif module_type == 'folders': module = function[0](*function[1])
		else: module = function()
		return module

	def _clear_properties(self):
		for item in default_internal_scrapers: clear_property(int_window_prop % item)
		if self.active_folders:
			for item in self.folder_info: clear_property(int_window_prop % item[0])

	def _make_progress_dialog(self):
		self.progress_dialog = create_window(('windows.sources', 'SourcesPlayback'), 'sources_playback.xml', meta=self.meta)
		self.progress_thread = Thread(target=self.progress_dialog.run)
		self.progress_thread.start()

	def _make_resolve_dialog(self):
		self.resolve_dialog_made = True
		if not self.progress_dialog: self._make_progress_dialog()
		self.progress_dialog.enable_resolver()

	def _make_resume_dialog(self, percent):
		if not self.progress_dialog: self._make_progress_dialog()
		self.progress_dialog.enable_resume(percent)
		return self.progress_dialog.resume_choice

	def _make_nextep_dialog(self, default_action='cancel'):
		try: action = open_window(('windows.next_episode', 'NextEpisode'), 'next_episode.xml', meta=self.meta, default_action=default_action)
		except: action = 'cancel'
		return action

	def _kill_progress_dialog(self):
		success = 0
		try:
			self.progress_dialog.close()
			success += 1
		except: pass
		try:
			self.progress_thread.join()
			success += 1
		except: pass
		if not success == 2: close_all_dialog()
		del self.progress_dialog
		del self.progress_thread
		self.progress_dialog, self.progress_thread = None, None

	def debridPacks(self, debrid_provider, name, magnet_url, info_hash, download=False):
		show_busy_dialog()
		debrid_info = {'Real-Debrid': 'rd_browse', 'Premiumize.me': 'pm_browse', 'AllDebrid': 'ad_browse',
						'Offcloud': 'oc_browse', 'EasyDebrid': 'ed_browse', 'TorBox': 'tb_browse'}[debrid_provider]
		debrid_function = self.debrid_importer(debrid_info)
		try:
			if debrid_provider == 'TorBox': debrid_files = debrid_function().display_magnet_pack(magnet_url, info_hash, download=download)
			else: debrid_files = debrid_function().display_magnet_pack(magnet_url, info_hash)
		except: debrid_files = None
		hide_busy_dialog()
		if not debrid_files: return notification('Error')
		debrid_files.sort(key=lambda k: k['filename'].lower())
		if download: return debrid_files, debrid_function
		list_items = [{'line1': '%.2f GB | %s' % (float(item['size'])/1073741824, clean_file_name(item['filename']).upper())} for item in debrid_files]
		kwargs = {'items': json.dumps(list_items), 'heading': name, 'enumerate': 'true', 'narrow_window': 'true'}
		chosen_result = select_dialog(debrid_files, **kwargs)
		if chosen_result is None: return None
		link = self.resolve_internal(debrid_info, chosen_result['link'], '')
		name = chosen_result['filename']
		self._kill_progress_dialog()
		return FenLightPlayer().run(link, 'video')

	def _sports_event_autoplay_choice(self, results):
		try:
			if not self.autoplay or self.background or not results: return None
			top_result = results[0]
			if not top_result.get('sports_event_cloud'): return None
			pack_id = top_result.get('sports_event_pack_id')
			if not pack_id: return None
			choices = [i for i in results if i.get('sports_event_cloud') and i.get('sports_event_pack_id') == pack_id]
			if len(choices) < 2: return None
			choices.sort(key=self._sports_event_choice_sort)
			list_items = [{'line1': '%s | %s | %s' % (i.get('sports_event_part') or 'Event Video', i.get('quality', ''), i.get('size_label', '')),
						'line2': clean_file_name(i.get('name', '')).upper()} for i in choices]
			kwargs = {'items': json.dumps(list_items), 'heading': 'Choose Event Video', 'enumerate': 'false', 'multi_line': 'true'}
			chosen_result = select_dialog(choices, **kwargs)
			if chosen_result is None: return 'cancel'
			return chosen_result
		except:
			logger('Fen Light Patched', 'sports_event_autoplay_choice exception | error=%s' % traceback.format_exc().strip())
			return None

	def _sports_event_choice_sort(self, item):
		part = (item.get('sports_event_part') or '').lower()
		part_rank = {'main card': 0, 'prelims': 1, 'early prelims': 2, 'event video': 3}.get(part, 9)
		try: size_rank = -float(item.get('size') or 0)
		except: size_rank = 0
		return (part_rank, size_rank, item.get('name', '').lower())

	def _sports_event_results_after_choice(self, results, source):
		pack_id = source.get('sports_event_pack_id')
		source_id = source.get('id')
		if not pack_id or not source_id: return results
		return [i for i in results if not (i.get('sports_event_cloud') and i.get('sports_event_pack_id') == pack_id and i.get('id') != source_id)]

	def _preferred_cloud_subtitle_languages(self):
		preferred = str(jsonrpc_get_system_setting('locale.subtitlelanguage', '') or '').strip()
		languages = {preferred.lower()} if preferred else set()
		for language_format in (getattr(kodi_utils.xbmc, 'ISO_639_1', None), getattr(kodi_utils.xbmc, 'ISO_639_2', None)):
			if language_format is None: continue
			try:
				converted = kodi_utils.convertLanguage(preferred, language_format)
				if converted: languages.add(str(converted).lower())
			except: pass
		language_aliases = {
			'dutch': ('nl', 'nld', 'dut', 'nederlands'),
			'english': ('en', 'eng'),
			'german': ('de', 'deu', 'ger'),
			'french': ('fr', 'fra', 'fre'),
			'spanish': ('es', 'spa'),
		}
		for language in tuple(languages):
			for name, aliases in language_aliases.items():
				if language == name or language in aliases: languages.update((name,) + aliases)
		return languages

	def _prepare_torrent_subtitles(self, item):
		"""Download the subtitle files shipped in the resolved torrent; sidecar paths and a4k hand-off entries."""
		subtitles = item.get('torrent_subtitles') or []
		if not subtitles: return [], []
		subtitle_dir = kodi_utils.translate_path('special://profile/addon_data/plugin.video.fenlight.patched/torrent_subtitles')
		try:
			kodi_utils.make_directories(subtitle_dir)
			for old_file in os.listdir(subtitle_dir): os.remove(os.path.join(subtitle_dir, old_file))
		except: pass
		paths, sidecars = [], []
		for subtitle in subtitles:
			try:
				file_name = kodi_language_name(re.sub(r'[^A-Za-z0-9._ -]+', '_', subtitle['name']))
				downloaded = os.path.join(subtitle_dir, file_name)
				if not kodi_utils.copy_file(subtitle['url'], downloaded): continue
				# The text decides; the file's own language tag only when the text is not clear enough.
				language = {'nl': 'Dutch', 'en': 'English'}.get(detect_srt_language(downloaded)) or subtitle.get('language') or ''
				destination = downloaded
				if language:
					destination = '%s.%s.srt' % (downloaded[:-4], 'nl' if language == 'Dutch' else 'en')
					os.replace(downloaded, destination)
					sidecars.append({'path': destination, 'language': language, 'name': subtitle['name'], 'origin': 'torrent'})
				paths.append(destination)
			except: continue
		logger('Fen Light Patched', 'TorBox torrent subtitles prepared | source=%s | downloaded=%s | languages=%s | first=%s' % (
			item.get('name', ''), len(paths), ','.join(i['language'] for i in sidecars) or 'unknown', subtitles[0].get('name', '')))
		return paths, sidecars

	def _cloud_sidecars(self, paths):
		sidecars = []
		for path in paths or []:
			try:
				if not os.path.isfile(path) or not path.lower().endswith('.srt'): continue
				language = {'nl': 'Dutch', 'en': 'English'}.get(detect_srt_language(path))
				if language: sidecars.append({'path': path, 'language': language, 'name': os.path.basename(path), 'origin': 'cloud'})
			except: continue
		return sidecars

	def _prepare_cloud_subtitles(self, item):
		if item.get('scrape_provider') != 'tb_cloud': return []
		subtitles = item.get('cloud_subtitles') or []
		if not subtitles: return []
		preferred_languages = self._preferred_cloud_subtitle_languages()
		subtitles = sorted(subtitles, key=lambda subtitle: (
			0 if subtitle.get('language', '').lower() in preferred_languages else 1,
			0 if subtitle.get('same_stem') else 1,
			0 if subtitle.get('language') else 1,
			subtitle.get('name', '').lower(),
		))
		subtitle_dir = kodi_utils.translate_path('special://profile/addon_data/plugin.video.fenlight.patched/cloud_subtitles')
		try: kodi_utils.make_directories(subtitle_dir)
		except: pass
		debrid_function = self.debrid_importer('tb_cloud')()
		prepared = []
		for subtitle in subtitles[:3]:
			try:
				file_id = '%d,%d' % (int(subtitle['folder_id']), int(subtitle['id']))
				direct_debrid_link = subtitle.get('direct_debrid_link')
				if direct_debrid_link == 'usenet': subtitle_url = debrid_function.unrestrict_usenet(file_id)
				elif direct_debrid_link == 'webdl': subtitle_url = debrid_function.unrestrict_webdl(file_id)
				else: subtitle_url = debrid_function.unrestrict_link(file_id)
				if not subtitle_url: continue
				file_name = os.path.basename((subtitle.get('name') or 'cloud.srt').replace('\\', '/'))
				file_name = re.sub(r'[^A-Za-z0-9._ -]+', '_', file_name)
				destination = os.path.join(subtitle_dir, '%s_%s_%s' % (subtitle['folder_id'], subtitle['id'], file_name))
				if not kodi_utils.path_exists(destination):
					if not kodi_utils.copy_file(subtitle_url, destination): destination = subtitle_url
				if not subtitle.get('language') and destination.lower().endswith('.srt') and detect_dutch_srt(destination):
					dutch_destination = '%s.nl.srt' % destination[:-4]
					if kodi_utils.path_exists(dutch_destination) or kodi_utils.copy_file(destination, dutch_destination):
						destination = dutch_destination
						logger('Fen Light Patched', 'TorBox cloud sidecar identified as Dutch | file=%s' % file_name)
				prepared.append(destination)
			except: continue
		if prepared:
			logger('Fen Light Patched', 'TorBox cloud sidecar subtitles prepared | source=%s | count=%s | first=%s' % (
				item.get('name', ''), len(prepared), subtitles[0].get('name', '')))
		return prepared

	def play_file(self, results, source={}):
		self.playback_successful, self.cancel_all_playback = None, False
		all_failed = False
		try:
			hide_busy_dialog()
			url = None
			results = [i for i in results if not 'Uncached' in i.get('cache_provider', '')]
			if not source:
				sports_event_choice = self._sports_event_autoplay_choice(results)
				if sports_event_choice == 'cancel': return self._kill_progress_dialog()
				if sports_event_choice:
					source = sports_event_choice
					results = self._sports_event_results_after_choice(results, source)
			if not source: source = results[0]
			items = [source]
			if not self.limit_resolve: 
				source_index = results.index(source)
				results.remove(source)
				items_prev = results[:source_index]
				items_prev.reverse()
				items_next = results[source_index:]
				items = items + items_next + items_prev
			items = self._cap_newznab_attempts(items)
			items = self._usenet_passes(items)
			processed_items = []
			processed_items_append = processed_items.append
			for count, item in enumerate(items, 1):
				resolve_item = dict(item)
				provider = item['scrape_provider']
				if provider == 'external': provider = item['debrid'].replace('.me', '')
				elif provider == 'folders': provider = item['source']
				provider_text = self._source_kind(item, provider)
				extra_info = '[B]%s[/B] | [B]%s[/B] | %s' %  (item['quality'], item['size_label'], item['extraInfo'])
				display_name = source_display_name(item).upper()
				resolve_item['resolve_display'] = '%02d. [B]%s[/B][CR]%s[CR]%s' % (count, provider_text, extra_info, display_name)
				processed_items_append(resolve_item)
				if provider == 'easynews':
					for retry in range(1, 2):
						resolve_item = dict(item)
						resolve_item['resolve_display'] = '%02d. [B]%s (RETRYx%s)[/B][CR]%s[CR]%s' % (count, provider_text, retry, extra_info, display_name)
						processed_items_append(resolve_item)
			items = list(processed_items)
			if not self.continue_resolve_check(): return self._kill_progress_dialog()
			hide_busy_dialog()
			self.playback_percent = self.get_playback_percent()
			if self.playback_percent == None: return self._kill_progress_dialog()
			if not self.resolve_dialog_made: self._make_resolve_dialog()
			if self.background: sleep(1000)
			monitor = xbmc_monitor()
			for count, item in enumerate(items, 1):
				try:
					hide_busy_dialog()
					if not self.progress_dialog: break
					self.progress_dialog.reset_is_cancelled()
					self.progress_dialog.update_resolver(text=item['resolve_display'])
					self.progress_dialog.busy_spinner()
					if count > 1:
						sleep(200)
						try: del player
						except: pass
					url, self.playback_successful, self.cancel_all_playback = None, None, False
					self.playing_filename = item['name']
					self.playing_item = item
					player = FenLightPlayer()
					try:
						if self.progress_dialog.iscanceled() or monitor.abortRequested(): break
						url = self.resolve_sources(item)
						if url:
							cloud_subtitle_paths = self._prepare_cloud_subtitles(item)
							torrent_subtitle_paths, torrent_sidecars = self._prepare_torrent_subtitles(item)
							item['cloud_subtitle_paths'] = cloud_subtitle_paths + torrent_subtitle_paths
							item['sidecar_subtitles'] = self._cloud_sidecars(cloud_subtitle_paths) + torrent_sidecars
							resolve_percent = 0
							self.progress_dialog.busy_spinner('false')
							self.progress_dialog.update_resolver(percent=resolve_percent)
							sleep(50)
							# For the player's subtitle source skip: is there another source to go on to?
							self.sources_left = len(items) - count
							player.run(url, self)
						else: continue
						if self.cancel_all_playback: break
						if self.playback_successful: break
						if count == len(items):
							all_failed, self.cancel_all_playback = True, True
							player.stop()
							break
					except: pass
				except: pass
			else: all_failed = not self.playback_successful and bool(items)
		except: self._kill_progress_dialog()
		if all_failed and self._retry_usenet_after_failed_playback(): return
		if self.cancel_all_playback: return self._kill_progress_dialog()
		if not self.playback_successful or not url: self.playback_failed_action()
		try: del monitor
		except: pass

	def _cap_newznab_attempts(self, items, cap=3):
		# Each NZBGeek release tried is an NZB download. Trying a whole list in seconds is what indexers flag
		# as broken automation, so one play tries at most three of them; pick another from the list to go on.
		kept, seen = [], 0
		for item in items:
			if item.get('newznab'):
				seen += 1
				if seen > cap: continue
			kept.append(item)
		if seen > cap: logger('Fen Light Patched', 'Usenet attempts capped | tried=%s | skipped=%s' % (cap, seen - cap))
		return kept

	def _source_kind(self, item, provider=''):
		# First line of the resolve window: where this attempt plays from.
		scrape_provider, link = item.get('scrape_provider'), item.get('direct_debrid_link')
		if scrape_provider == 'tb_cloud' and link in ('usenet_search', 'aiostreams_usenet'):
			return 'TORBOX USENET DIRECT' if item.get('usenet_pass') == 'direct' else 'TORBOX USENET CACHED'
		if scrape_provider == 'tb_cloud': return 'TORBOX CLOUD'
		cloud = {'rd_cloud': 'REAL-DEBRID', 'pm_cloud': 'PREMIUMIZE', 'ad_cloud': 'ALLDEBRID', 'oc_cloud': 'OFFCLOUD', 'ed_cloud': 'EASYDEBRID'}
		if scrape_provider in cloud: return '%s CLOUD' % cloud[scrape_provider]
		if scrape_provider == 'easynews': return 'EASYNEWS'
		if scrape_provider == 'folders': return (provider or 'LOCAL').upper()
		return '%s CACHED' % (provider or item.get('debrid') or 'DEBRID').replace('.me', '').upper()

	def _usenet_passes(self, items):
		# Indexer releases: TorBox's cached copy of every one of them first (fast, plays like a cached torrent),
		# then direct streaming from the news server for the same releases. The NZBs are reused from disk,
		# so the second pass downloads nothing more from the indexer.
		if not any(i.get('newznab') for i in items): return items
		try:
			from usenet import fen as usenet_direct
			direct = usenet_direct.enabled()
		except: direct = False
		if not direct: return items
		cached = [dict(i, usenet_pass='cached') if i.get('newznab') else i for i in items]
		return cached + [dict(i, usenet_pass='direct') for i in items if i.get('newznab')]

	def get_playback_percent(self):
		# Kodi also maintains a resume bookmark for the plugin URL. Keep an
		# explicit marker for this playback so the player can override that
		# separate bookmark when the user chooses Start Over.
		self.force_start_over = False
		if self.media_type == 'movie': percent = get_progress_status_movie(get_bookmarks_movie(), str(self.tmdb_id))
		elif any((self.random, self.random_continual)): return 0.0
		else: percent = get_progress_status_episode(get_bookmarks_episode(self.tmdb_id, self.season), self.episode)
		if not percent: return 0.0
		action = self.get_resume_status(percent)
		if action == 'cancel': return None
		if action == 'start_over':
			self.force_start_over = True
			erase_bookmark(self.media_type, self.tmdb_id, self.season, self.episode)
			return 0.0
		return float(percent)

	def get_resume_status(self, percent):
		if auto_resume(self.media_type): return float(percent)
		return self._make_resume_dialog(percent)

	def _retry_usenet_after_failed_playback(self):
		# Every source was tried and none played (not a cancel): search Usenet once, as when nothing is found.
		# After a prescrape the full scrape comes first (playback_failed_action); Usenet follows if that fails too.
		if self.prescrape: return False
		cancel_all_playback = self.cancel_all_playback
		self._kill_progress_dialog()
		try: retry = self._usenet_retry('No source would play.')
		except: retry = False
		if not retry:
			self.cancel_all_playback = cancel_all_playback
			return False
		self.cancel_all_playback, self.resolve_dialog_made = False, False
		self.get_sources()
		return True

	def playback_failed_action(self):
		logger('Fen Light Patched', 'playback_failed_action | successful=%s | cancelled=%s | prescrape=%s | autoplay=%s' % (
			self.playback_successful, self.cancel_all_playback, self.prescrape, self.autoplay))
		self._kill_progress_dialog()
		if self.prescrape and self.autoplay:
			self.resolve_dialog_made, self.prescrape, self.prescrape_sources = False, False, []
			self.get_sources()

	def continue_resolve_check(self):
		try:
			if not self.background or self.autoscrape_nextep: return True
			if self.autoplay_nextep: return self.autoplay_nextep_handler()
			return self.random_continual_handler()
		except: return False

	def random_continual_handler(self):
		notification('[B]Next Up:[/B] %s S%02dE%02d' % (self.meta.get('title'), self.meta.get('season'), self.meta.get('episode')), 6500, self.meta.get('poster'))
		player = xbmc_player()
		while player.isPlayingVideo(): sleep(100)
		self._make_resolve_dialog()
		return True

	def autoplay_nextep_handler(self):
		if not self.nextep_settings: return False
		player = xbmc_player()
		if player.isPlayingVideo():
			total_time = player.getTotalTime()
			use_window, window_time, default_action = self.nextep_settings['use_window'], self.nextep_settings['window_time'], self.nextep_settings['default_action']
			action = None if use_window else 'close'
			continue_nextep = False
			while player.isPlayingVideo():
				try:
					remaining_time = round(total_time - player.getTime())
					if remaining_time <= window_time:
						continue_nextep = True
						break
					sleep(100)
				except: pass
			if continue_nextep:
				if use_window: action = self._make_nextep_dialog(default_action=default_action)
				else: notification('[B]Next Up:[/B] %s S%02dE%02d' % (self.meta.get('title'), self.meta.get('season'), self.meta.get('episode')), 6500, self.meta.get('poster'))
				if not action: action = default_action
				if action == 'cancel': return False
				elif action == 'pause':
					player.stop()
					return False
				elif action == 'play':
					self._make_resolve_dialog()
					player.stop()
					return True
				else:
					remaining_at_stop = None
					while player.isPlayingVideo():
						try: remaining_at_stop = max(0, total_time - player.getTime())
						except: pass
						sleep(100)
					if remaining_at_stop is None or remaining_at_stop > 5:
						logger('Fen Light Patched', 'Next episode after-close canceled because playback stopped early | remaining=%s' % remaining_at_stop)
						return False
					self._make_resolve_dialog()
					return True
			else: return False
		else: return False

	def autoscrape_nextep_handler(self):
		player = xbmc_player()
		if player.isPlayingVideo():
			results = self.get_sources()
			if not results: return notification(33092, 3000)
			else:
				notification('[B]Next Episode Ready:[/B] %s S%02dE%02d' % (self.meta.get('title'), self.meta.get('season'), self.meta.get('episode')), 6500, self.meta.get('poster'))
				while player.isPlayingVideo(): sleep(100)
			self.display_results(results)
		else: return

	def debrid_importer(self, debrid_provider):
		return manual_function_import(*debrids[debrid_provider])

	def resolve_sources(self, item, meta=None, download=False):
		if meta: self.meta = meta
		url = None
		try:
			if 'cache_provider' in item:
				cache_provider = item['cache_provider']
				if self.meta['media_type'] == 'episode':
					if hasattr(self, 'search_info'):
						title, season, episode, pack = self.search_info['title'], self.search_info['season'], self.search_info['episode'], 'package' in item
					else: title, season, episode, pack = self.get_ep_name(), self.get_season(), self.get_episode(), 'package' in item
				else: title, season, episode, pack = self.get_search_title(), None, None, False
				if cache_provider in debrid_providers: url = self.resolve_cached(cache_provider, item['url'], item['hash'], title, season, episode, pack, download, item,
																				premiered=self.get_episode_premiered())
			elif item.get('scrape_provider', None) in default_internal_scrapers:
				if self.meta['media_type'] == 'episode':
					if hasattr(self, 'search_info'): title, season, episode = self.search_info['title'], self.search_info['season'], self.search_info['episode']
					else: title, season, episode = self.get_search_title(), self.get_season(), self.get_episode()
				else: title, season, episode = self.get_search_title(), None, None
				url = self.resolve_internal(item['scrape_provider'], item['id'], item['url_dl'], item.get('direct_debrid_link', False), title, season, episode,
											premiered=self.get_episode_premiered(), package=item.get('nzb_package'), usenet_pass=item.get('usenet_pass'))
			else: url = item['url']
		except: pass
		return url

	def _newznab_link(self, url):
		# Any NZB link that carries an API key stays on this device.
		if 'apikey=' in str(url or '').lower(): return True
		try:
			from apis.newznab_api import NewznabAPI
			return NewznabAPI().owns(url)
		except: return False

	def resolve_usenet_cached(self, url_dl, item_id, title, season, episode, premiered):
		# TorBox's cached copy of a Usenet release; TorBox downloads nothing new (add_only_if_cached).
		nzb_bytes = None
		if self._newznab_link(url_dl):
			# Your indexer's links carry your API key: TorBox gets the NZB Fen already downloaded, never the link.
			from usenet import fen as usenet_direct
			nzb_bytes = usenet_direct.read_nzb(url_dl)
			if not nzb_bytes:
				logger('Fen Light Patched', 'TorBox Usenet Search skipped: the NZB could not be downloaded from your indexer')
				return None
		logger('Fen Light Patched', 'TorBox Usenet Search source resolve start | item_id=%s | title=%s | season=%s | episode=%s | upload=%s' % (
			item_id, title, season, episode, bool(nzb_bytes)))
		debrid_function = self.debrid_importer('tb_cloud')()
		url = debrid_function.resolve_usenet_search(url_dl, item_id, title, season, episode, premiered=premiered, nzb_bytes=nzb_bytes)
		logger('Fen Light Patched', 'TorBox Usenet Search source resolve done | success=%s' % bool(url))
		return url

	def resolve_usenet_direct(self, nzb_url, name, season, episode, package):
		# Direct Usenet (NNTP) streaming from the TorBox news server, when it is switched on.
		# None means: let TorBox resolve the NZB as before.
		try:
			from usenet import fen as usenet_direct
			if not usenet_direct.enabled(): return None
			try: runtime = int((getattr(self, 'meta', None) or {}).get('duration') or 0) or None
			except: runtime = None
			logger('Fen Light Patched', 'Direct Usenet resolve start | season=%s | episode=%s | package=%s' % (season, episode, package or ''))
			url, reason = usenet_direct.resolve(nzb_url, name, season, episode, package, runtime)
			if url:
				logger('Fen Light Patched', 'Direct Usenet resolve done | success=True')
				return url
			logger('Fen Light Patched', 'Direct Usenet resolve failed | reason=%s' % reason)
		except Exception as e:
			logger('Fen Light Patched', 'Direct Usenet resolve exception | error=%s' % str(e))
		return None

	def resolve_cached(self, debrid_provider, item_url, _hash, title, season, episode, pack, download=False, item=None, premiered=None):
		debrid_function = self.debrid_importer(debrid_provider)
		store_to_cloud = True if download and debrid_provider == 'TorBox' else store_resolved_to_cloud(debrid_provider, pack)
		# TorBox picks a movie's file inside a multi-video torrent by name; it needs the year and alternative titles.
		movie_match = self._movie_match_info(title) if debrid_provider == 'TorBox' and not season else {}
		try:
			debrid = debrid_function()
			if download and debrid_provider == 'TorBox':
				url = debrid.resolve_magnet(item_url, _hash, store_to_cloud, title, season, episode, temporary_download=True, premiered=premiered, **movie_match)
				if item is not None: item['_torbox_download_id'] = debrid.temporary_download_id
			else: url = debrid.resolve_magnet(item_url, _hash, store_to_cloud, title, season, episode, premiered=premiered, **movie_match)
			if item is not None: item['torrent_subtitles'] = getattr(debrid, 'torrent_subtitles', None) or []
		except: url = None
		return url

	def _movie_match_info(self, title):
		try:
			meta = getattr(self, 'meta', None) or {}
			if meta.get('media_type') != 'movie': return {}
			aliases = [i['title'] for i in make_alias_dict(meta, title)]
			for key in ('title', 'english_title', 'original_title'):
				if meta.get(key) and meta[key] not in aliases: aliases.append(meta[key])
			return {'year': self.get_search_year(), 'aliases': aliases}
		except: return {}

	def resolve_internal(self, scrape_provider, item_id, url_dl, direct_debrid_link=False, title='', season=None, episode=None, premiered=None, package=None, usenet_pass=None):
		url = None
		try:
			if scrape_provider == 'tb_cloud' and direct_debrid_link == 'usenet_search':
				# TorBox's cached copy first, then direct streaming from the news server.
				# usenet_pass 'cached' or 'direct' does only that step (autoplay runs them as two passes).
				if usenet_pass != 'direct':
					url = self.resolve_usenet_cached(url_dl, item_id, title, season, episode, premiered)
					if url: return url
				if usenet_pass != 'cached': url = self.resolve_usenet_direct(url_dl, item_id, season, episode, package)
			elif scrape_provider == 'tb_cloud' and direct_debrid_link in ('usenet', 'webdl'):
				logger('Fen Light Patched', 'TorBox Cloud source resolve start | direct=%s | item_id=%s' % (direct_debrid_link, item_id))
				debrid_function = self.debrid_importer(scrape_provider)()
				if direct_debrid_link == 'usenet': url = debrid_function.unrestrict_usenet(url_dl)
				else: url = debrid_function.unrestrict_webdl(url_dl)
				logger('Fen Light Patched', 'TorBox Cloud source resolve done | direct=%s | success=%s' % (direct_debrid_link, bool(url)))
			elif direct_debrid_link or scrape_provider == 'folders': url = url_dl
			elif scrape_provider == 'easynews':
				from indexers.easynews import resolve_easynews
				url = resolve_easynews({'url_dl': url_dl, 'play': 'false'})
			else:
				debrid_function = self.debrid_importer(scrape_provider)
				if any(i in scrape_provider for i in ('rd_', 'ad_', 'tb_')):
					url = debrid_function().unrestrict_link(item_id)
				else:
					if '_cloud' in scrape_provider: item_id = debrid_function().get_item_details(item_id)['link']
					url = debrid_function().add_headers_to_url(item_id)
		except Exception as e:
			logger('Fen Light Patched', 'resolve_internal exception | scrape_provider=%s | direct=%s | error=%s' % (scrape_provider, direct_debrid_link, str(e)))
		return url

	def _quality_length(self, items, quality):
		return len([i for i in items if i['quality'] == quality])

	def _quality_length_sd(self, items, dummy):
		return len([i for i in items if i['quality'] in sd_check])

	def _quality_length_final(self, items, dummy):
		return len(items)
