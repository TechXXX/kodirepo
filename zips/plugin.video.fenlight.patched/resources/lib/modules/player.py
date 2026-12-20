# -*- coding: utf-8 -*-
import json
import re
import traceback
from threading import Thread
from time import monotonic, time
from apis.trakt_api import make_trakt_slug
from apis.tmdb_api import movie_details, tvshow_details
from caches.settings_cache import get_setting
from modules import kodi_utils as ku, settings as st, watched_status as ws
logger = ku.logger

set_property, clear_property, get_visibility, hide_busy_dialog, xbmc_actor = ku.set_property, ku.clear_property, ku.get_visibility, ku.hide_busy_dialog, ku.xbmc_actor
xbmc_player, execute_builtin, sleep = ku.xbmc_player, ku.execute_builtin, ku.sleep
make_listitem, volume_checker, get_infolabel, xbmc_monitor = ku.make_listitem, ku.volume_checker, ku.get_infolabel, ku.xbmc_monitor
close_all_dialog, notification, poster_empty, fanart_empty = ku.close_all_dialog, ku.notification, ku.empty_poster, ku.get_addon_fanart()
set_resolved_url = ku.set_resolved_url
get_jsonrpc = ku.get_jsonrpc
auto_resume, auto_nextep_settings, store_resolved_to_cloud = st.auto_resume, st.auto_nextep_settings, st.store_resolved_to_cloud
set_bookmark, mark_movie, mark_episode = ws.set_bookmark, ws.mark_movie, ws.mark_episode
clear_local_bookmark = ws.clear_local_bookmark
total_time_errors = ('0.0', '', 0.0, None)
set_resume, set_watched = 5, 90
video_fullscreen_check = 'Window.IsActive(fullscreenvideo)'
dialog_close_settle_ms = 75
post_fullscreen_settle_ms = 250
post_stop_bookmark_clear_delay_ms = 750
post_stop_bookmark_clear_retry_ms = 500
post_stop_bookmark_clear_attempts = 3
audio_language_check_attempts_max = 8
audio_language_check_settle_ms = 150
preferred_audio_window_seconds = 30
playback_time_jump_threshold = 90
playback_time_jump_settle_checks = 8
nextep_near_end_confirmations = 3
introdb_skip_expiry_grace = 3
introdb_binge_skip_labels = {'intro': 'Intro overgeslagen', 'recap': 'Samenvatting overgeslagen'}
# a4kSubtitles Patched asks for the next source (`subs.skip_source`, its source_skip module) when
# the only Dutch subtitle cannot be made to fit a release whose own subtitles are all Russian
# (Miss Scarlet S04E03, 2026-12-19). Its verdict comes about 10 s into playback; later than
# this it is ignored, and at most this many sources are skipped in one play.
subtitle_skip_prop = 'subs.skip_source'
subtitle_skip_window_seconds = 120
subtitle_skip_max = 2
unwanted_audio_language_map = {
	'ru': 'Russian',
	'rus': 'Russian',
	'russian': 'Russian',
	'uk': 'Ukrainian',
	'ukr': 'Ukrainian',
	'ukrainian': 'Ukrainian',
	'zh': 'Chinese',
	'zho': 'Chinese',
	'chi': 'Chinese',
	'chinese': 'Chinese',
	'mandarin': 'Chinese',
	'cantonese': 'Chinese',
	'cmn': 'Chinese',
	'yue': 'Chinese',
}

class FenLightPlayer(xbmc_player):
	def __init__ (self):
		xbmc_player.__init__(self)

	def run(self, url=None, obj=None):
		hide_busy_dialog()
		self.clear_playback_properties()
		if not url: return self.run_error()
		try:
			return self.play_video(url, obj)
		except:
			logger('Fen Light Patched', 'Player.run exception')
			return self.run_error()

	def run_resolved(self, url=None, obj=None):
		hide_busy_dialog()
		self.clear_playback_properties()
		if not url: return self.run_error()
		try:
			self.set_constants(url, obj)
			volume_checker()
			set_resolved_url(self.make_listing())
			if not self.is_generic:
				self.check_playback_start()
				if self.playback_successful: self.monitor()
				else:
					self.sources_object.playback_successful = self.playback_successful
					self.sources_object.cancel_all_playback = self.cancel_all_playback
					if self.cancel_all_playback: self.kill_dialog()
					self.stop()
				try: del self.kodi_monitor
				except: pass
		except:
			return self.run_error()

	def play_video(self, url, obj):
		self.set_constants(url, obj)
		volume_checker()
		listing = self.make_listing()
		self.start_introdb_lookup()
		self._hybrid_resolve_handoff(listing)
		if not self.isPlayingVideo():
			self.play(self.url, listing)
		if not self.is_generic:
			self.check_playback_start()
			if self.playback_successful or self.playback_started:
				self.playback_successful = True
				self.monitor()
			else:
				self.sources_object.playback_successful = self.playback_successful
				self.sources_object.cancel_all_playback = self.cancel_all_playback
				if self.cancel_all_playback: self.kill_dialog()
				self.stop()
			try: del self.kodi_monitor
			except: pass

	def check_playback_start(self):
		resolve_percent = 0
		while self.playback_successful is None:
			hide_busy_dialog()
			if not self.sources_object.progress_dialog: self.playback_successful = True
			elif self.sources_object.progress_dialog.skip_resolved(): self.playback_successful = False
			elif self.sources_object.progress_dialog.iscanceled() or self.kodi_monitor.abortRequested(): self.cancel_all_playback, self.playback_successful = True, False
			elif resolve_percent >= 100: self.playback_successful = False
			elif get_visibility('Window.IsTopMost(okdialog)'):
				execute_builtin('SendClick(okdialog, 11)')
				self.playback_successful = False
			elif self.isPlayingVideo():
				self.playback_started = True
				try:
					total_time = self.getTotalTime()
					fullscreen = get_visibility(video_fullscreen_check)
					if total_time not in total_time_errors and fullscreen: self.playback_successful = True
				except: pass
			resolve_percent = round(resolve_percent + 26.0/100, 1)
			if self.sources_object.progress_dialog:
				self.sources_object.progress_dialog.update_resolver(percent=resolve_percent)
			sleep(50)

	def playback_close_dialogs(self):
		self.sources_object.playback_successful = True
		self.kill_dialog()
		sleep(dialog_close_settle_ms)
		close_all_dialog()

	def monitor(self):
		try:
			ensure_dialog_dead, total_check_time = False, 0
			if self.media_type == 'episode':
				play_random_continual = self.sources_object.random_continual
				play_random = self.sources_object.random
				disable_autoplay_next_episode = self.sources_object.disable_autoplay_next_episode
				if disable_autoplay_next_episode: notification('Scrape with Custom Values - Autoplay Next Episode Cancelled', 4500)
				if any((play_random_continual, play_random, disable_autoplay_next_episode)): self.autoplay_nextep, self.autoscrape_nextep = False, False
				else: self.autoplay_nextep, self.autoscrape_nextep = self.sources_object.autoplay_nextep, self.sources_object.autoscrape_nextep
			else: play_random_continual, self.autoplay_nextep, self.autoscrape_nextep = False, False, False
			while total_check_time <= 30 and not get_visibility(video_fullscreen_check):
				sleep(100)
				total_check_time += 0.10
			hide_busy_dialog()
			sleep(post_fullscreen_settle_ms)
			self.preferred_audio_deadline = monotonic() + preferred_audio_window_seconds
			self.preferred_audio_initial_index = None
			self.preferred_audio_done = False
			while self.isPlayingVideo():
				try:
					try: self.total_time, self.curr_time = self.getTotalTime(), self.getTime()
					except: sleep(250); continue
					if not ensure_dialog_dead:
						audio_language_decision = self.check_unwanted_audio_language()
						if audio_language_decision == 'retry': continue
						if audio_language_decision == 'skip': return
						ensure_dialog_dead = True
						self.playback_close_dialogs()
					if self.check_subtitle_source_skip(): return
					if not self.preferred_audio_done: self._prefer_audio_track()
					self.update_playback_time_guard()
					self.introdb_handle_skip_segments()
					self.mark_recent_show_playback()
					sleep(1000)
					self.current_point = round(float(self.curr_time/self.total_time * 100), 1)
					if self.current_point >= set_watched:
						if play_random_continual: self.run_random_continual(); break
						if not self.media_marked: self.media_watched_marker()
					if self.autoplay_nextep or self.autoscrape_nextep:
						if not self.nextep_info_gathered: self.info_next_ep()
						else: self.apply_introdb_next_episode_timing()
						if self.should_run_next_ep():
							playing_file = self.getPlayingFile()
							self.run_next_ep()
							if self.isPlayingVideo() and self.getPlayingFile() == playing_file:
								self.autoplay_nextep, self.autoscrape_nextep = False, False
								logger('Fen Light Patched', 'Next episode dismissed; keeping current playback active')
								continue
							break
				except: pass
			hide_busy_dialog()
			self.mark_recent_show_playback()
			if not self.media_marked: self.media_watched_marker()
			self.schedule_local_bookmark_clear()
			self.clear_playback_properties()
			self.clear_playing_item()
		except:
			hide_busy_dialog()
			logger('Fen Light Patched', 'Player.monitor exception | url=%s | error=%s' % (
				getattr(self, 'url', ''), traceback.format_exc().strip()))
			self.sources_object.playback_successful = False
			self.sources_object.cancel_all_playback = True
			return self.kill_dialog()

	def check_unwanted_audio_language(self):
		if self.audio_language_checked: return 'pass'
		should_skip, blocked_languages, stream_details = self._should_skip_unwanted_audio_language()
		if should_skip is None:
			self.audio_language_check_attempts += 1
			if self.audio_language_check_attempts < audio_language_check_attempts_max:
				sleep(audio_language_check_settle_ms)
				return 'retry'
			self.audio_language_checked = True
			return 'pass'
		selected_unwanted = None
		if not should_skip:
			audio_choice = self._avoid_unwanted_selected_audio()
			if audio_choice in ('waiting', 'retry_unwanted'):
				self.audio_language_check_attempts += 1
				if self.audio_language_check_attempts < audio_language_check_attempts_max:
					sleep(audio_language_check_settle_ms)
					return 'retry'
			if audio_choice not in ('reject', 'retry_unwanted'):
				self.audio_language_checked = True
				return 'pass'
			selected_unwanted = self.unwanted_audio_selected_name
			blocked_languages = (selected_unwanted,)
		self.audio_language_checked = True
		self.audio_language_rejected = True
		spoken_language = self.meta_get('spoken_language', '')
		logger('Fen Light Patched', 'Player.unwanted_audio_language_reject | blocked=%s | selected_unwanted=%s | spoken_language=%s | streams=%s | url=%s' % (
			', '.join(blocked_languages), selected_unwanted, spoken_language, ' || '.join(stream_details), self.url))
		if selected_unwanted: notification('Skipping source with %s audio' % selected_unwanted, 2500)
		else: notification('Skipping source with %s-only audio' % '/'.join(blocked_languages), 2500)
		self.playback_successful, self.cancel_all_playback = False, False
		self.sources_object.playback_successful, self.sources_object.cancel_all_playback = False, False
		self.clear_playback_properties()
		self.stop()
		return 'skip'

	def check_subtitle_source_skip(self):
		# The resolve window was closed once playback settled: reopen it, so the source loop in
		# Sources.play_file goes on to the next source, at the point playback had reached.
		if self.subtitle_skip_done: return False
		if monotonic() - self.subtitle_skip_started > subtitle_skip_window_seconds:
			self.subtitle_skip_done = True
			return False
		raw = ku.get_property(subtitle_skip_prop)
		if not raw: return False
		clear_property(subtitle_skip_prop)
		try: request = json.loads(raw)
		except: return False
		requested_url = request.get('playback_url') or ''
		try: playing_file = self.getPlayingFile()
		except: playing_file = ''
		if requested_url not in (self.url, playing_file):
			logger('Fen Light Patched', 'Player.subtitle_source_skip ignored: for another playback | requested=%s | playing=%s' % (requested_url[:80], (playing_file or self.url)[:80]))
			return False
		self.subtitle_skip_done = True
		sources = self.sources_object
		skips, left = getattr(sources, 'subtitle_source_skips', 0), getattr(sources, 'sources_left', 0)
		if skips >= subtitle_skip_max or left <= 0:
			logger('Fen Light Patched', 'Player.subtitle_source_skip declined: keeping this source | skips=%s | sources_left=%s | reason=%s' % (
				skips, left, request.get('reason')))
			return False
		percent = 0.0
		try: percent = round(float(self.getTime()) / float(self.getTotalTime()) * 100, 1)
		except: pass
		sources.subtitle_source_skips = skips + 1
		sources.playback_percent, sources.force_start_over = max(percent, 0.0), False
		logger('Fen Light Patched', 'Player.subtitle_source_skip | reason=%s | embedded_subtitles=%s | resume_percent=%s | sources_left=%s | file=%s' % (
			request.get('reason'), ','.join(request.get('embedded_subtitles') or []), percent, left, self.playing_filename))
		notification('Skipping source: the Dutch subtitle does not fit', 3000)
		self.playback_successful, self.cancel_all_playback = False, False
		sources.playback_successful, sources.cancel_all_playback = False, False
		try:
			if not getattr(sources, 'progress_dialog', None): sources.progress_dialog, sources.progress_thread = None, None
			sources._make_resolve_dialog()
		except Exception as exc:
			logger('Fen Light Patched', 'Player.subtitle_source_skip could not reopen the resolve window | error=%s' % str(exc))
		self.clear_playback_properties()
		self.stop()
		return True

	def _avoid_unwanted_selected_audio(self):
		self.unwanted_audio_selected_name = None
		try:
			result = get_jsonrpc({
				'jsonrpc': '2.0', 'id': 1, 'method': 'Player.GetProperties',
				'params': {'playerid': 1, 'properties': ['currentaudiostream', 'audiostreams']},
			}) or {}
			streams = result.get('audiostreams') or []
			current = result.get('currentaudiostream') or {}
			current_index = current.get('index')
			if not current: return 'waiting'
			current_language = self._audio_stream_language(current)
			if current_language == 'Russian': self.unwanted_audio_selected_name = 'Russian'
			elif current_language == 'German' and self._original_audio_language() != 'de':
				self.unwanted_audio_selected_name = 'German dub'
			else: return 'done'
			if current_index is None or not streams: return 'retry_unwanted'
			candidates, german_candidates = [], []
			for stream in streams:
				index = stream.get('index')
				language = self._audio_stream_language(stream)
				if not isinstance(index, int) or index == current_index: continue
				if language in (None, 'Russian', 'Ukrainian', 'Chinese'): continue
				if language == 'German':
					german_candidates.append((2, index, language))
					continue
				priority = 0 if language == 'English' else 1 if language == 'Dutch' else 2
				candidates.append((priority, index, language))
			if not candidates and german_candidates and self._original_audio_language() == 'de':
				candidates = german_candidates
			if not candidates: return 'reject'
			_, target_index, target_language = min(candidates)
			changed = get_jsonrpc({
				'jsonrpc': '2.0', 'id': 1, 'method': 'Player.SetAudioStream',
				'params': {'playerid': 1, 'stream': target_index},
			})
			if changed != 'OK': return 'retry_unwanted'
			confirmed = get_jsonrpc({
				'jsonrpc': '2.0', 'id': 1, 'method': 'Player.GetProperties',
				'params': {'playerid': 1, 'properties': ['currentaudiostream']},
			}) or {}
			if (confirmed.get('currentaudiostream') or {}).get('index') != target_index: return 'retry_unwanted'
			logger('Fen Light Patched', 'Player.audio_stream_selected | from=%s | to=%s | index=%s' % (
				self.unwanted_audio_selected_name, target_language, target_index))
		except Exception as exc:
			logger('Fen Light Patched', 'Player.audio_stream_selection_failed | error=%s' % str(exc))
			return 'retry_unwanted' if self.unwanted_audio_selected_name else 'waiting'
		return 'done'

	def _prefer_audio_track(self):
		if monotonic() >= self.preferred_audio_deadline:
			self.preferred_audio_done = True
			return
		try:
			preferences = st.preferred_audio()
			if not any(preferences.values()):
				self.preferred_audio_done = True
				return
			result = get_jsonrpc({
				'jsonrpc': '2.0', 'id': 1, 'method': 'Player.GetProperties',
				'params': {'playerid': 1, 'properties': ['currentaudiostream', 'audiostreams', 'currentsubtitle', 'subtitleenabled']},
			}) or {}
			current = result.get('currentaudiostream') or {}
			streams = result.get('audiostreams') or []
			current_index = current.get('index')
			if current_index is None or not streams: return
			if self.preferred_audio_initial_index is None:
				self.preferred_audio_initial_index = current_index
			elif current_index != self.preferred_audio_initial_index:
				self.preferred_audio_done = True
				return
			candidates = []
			for stream in streams:
				language = self._audio_stream_language(stream)
				if language not in ('Dutch', 'Swedish', 'Danish', 'German') or not preferences[language]: continue
				if not isinstance(stream.get('index'), int): continue
				priority = 0 if language == 'Dutch' else 1 if language == 'German' else 2
				candidates.append((priority, stream['index'], stream, language))
			if any(item[3] == 'Dutch' for item in candidates):
				candidates = [item for item in candidates if item[3] == 'Dutch']
			elif any(item[3] == 'German' for item in candidates) and self._original_audio_language() != 'de':
				candidates = [item for item in candidates if item[3] != 'German']
			if not candidates:
				self.preferred_audio_done = True
				return
			_, _, target, target_language = min(candidates, key=lambda item: (item[0], item[1]))
			target_index = target['index']
			if target_index == current_index:
				self.preferred_audio_done = True
				return
			dutch_subtitle = result.get('subtitleenabled') is True and self._is_dutch_subtitle(result.get('currentsubtitle') or {})
			if target_language != 'Dutch' and not dutch_subtitle: return
			changed = get_jsonrpc({
				'jsonrpc': '2.0', 'id': 1, 'method': 'Player.SetAudioStream',
				'params': {'playerid': 1, 'stream': target_index},
			})
			if changed != 'OK': return
			confirmed = get_jsonrpc({
				'jsonrpc': '2.0', 'id': 1, 'method': 'Player.GetProperties',
				'params': {'playerid': 1, 'properties': ['currentaudiostream']},
			}) or {}
			if (confirmed.get('currentaudiostream') or {}).get('index') != target_index: return
			self.preferred_audio_done = True
			logger('Fen Light Patched', 'Player.preferred_audio_selected | language=%s | index=%s | dutch_subtitle=%s' % (
				target_language, target_index, dutch_subtitle))
		except Exception as exc:
			logger('Fen Light Patched', 'Player.preferred_audio_selection_failed | error=%s' % str(exc))

	def _original_audio_language(self):
		if not hasattr(self, 'original_audio_language'):
			language = (self.meta_get('original_language', '') or '').strip().lower()
			if not language and self.media_type in ('movie', 'episode'):
				try:
					api_key = st.tmdb_api_key()
					if api_key:
						lookup = movie_details if self.media_type == 'movie' else tvshow_details
						data = lookup(self.tmdb_id, api_key) or {}
						language = (data.get('original_language') or '').strip().lower()
				except Exception as exc:
					logger('Fen Light Patched', 'Player.original_language_lookup_failed | error=%s' % str(exc))
			self.original_audio_language = language
		return self.original_audio_language

	def _is_dutch_subtitle(self, subtitle):
		language = (subtitle.get('language') or '').strip().lower().split('-')[0]
		if language in ('nl', 'nld', 'dut', 'dutch', 'nederlands'): return True
		if language not in ('', 'und', 'unknown', 'undetermined'): return False
		tokens = set(re.findall(r'\w+', (subtitle.get('name') or '').lower()))
		return bool(tokens.intersection(('nl', 'nld', 'dut', 'dutch', 'nederlands')))

	def _audio_stream_language(self, stream):
		language = (stream.get('language') or '').strip().lower().split('-')[0]
		if language in ('nl', 'nld', 'dut', 'dutch', 'nederlands'): return 'Dutch'
		if language in ('en', 'eng', 'english'): return 'English'
		if language in ('sv', 'swe', 'swedish', 'svenska'): return 'Swedish'
		if language in ('da', 'dan', 'danish', 'dansk'): return 'Danish'
		if language in ('de', 'deu', 'ger', 'german', 'deutsch'): return 'German'
		if language in ('ru', 'rus', 'russian') or language.startswith('рус'): return 'Russian'
		if language and language not in ('und', 'unknown', 'undetermined', 'mis', 'mul', 'zxx'):
			return self._normalize_unwanted_audio_language(language) or 'Other'
		tokens = set(re.findall(r'\w+', (stream.get('name') or '').lower()))
		matches = []
		for label, aliases in (
			('English', ('en', 'eng', 'english')),
			('Dutch', ('nl', 'nld', 'dut', 'dutch', 'nederlands')),
			('Swedish', ('sv', 'swe', 'swedish', 'svenska')),
			('Danish', ('da', 'dan', 'danish', 'dansk')),
			('German', ('de', 'deu', 'ger', 'german', 'deutsch')),
			('Russian', ('ru', 'rus', 'russian', 'русский', 'русская', 'рус')),
			('Ukrainian', ('uk', 'ukr', 'ukrainian')),
			('Chinese', ('zh', 'zho', 'chi', 'chinese', 'mandarin', 'cantonese')),
		):
			if tokens.intersection(aliases): matches.append(label)
		if len(matches) == 1: return matches[0]
		return None

	def _should_skip_unwanted_audio_language(self):
		streams = self._get_audio_streams()
		if not streams: return None, (), ()
		blocked_languages, stream_details, has_meaningful_stream_data, allowed_stream_found = [], [], False, False
		for stream in streams:
			description = self._describe_audio_stream(stream)
			if description:
				has_meaningful_stream_data = True
				stream_details.append(description)
			blocked_language = self._detect_unwanted_audio_language(stream)
			if blocked_language is None:
				if description: allowed_stream_found = True
				continue
			blocked_languages.append(blocked_language)
		if not has_meaningful_stream_data: return None, (), ()
		if allowed_stream_found or not blocked_languages: return False, (), tuple(stream_details)
		return True, tuple(sorted(set(blocked_languages))), tuple(stream_details)

	def _get_audio_streams(self):
		streams = []
		try:
			command = {
				'jsonrpc': '2.0',
				'id': 1,
				'method': 'Player.GetProperties',
				'params': {
					'playerid': 1,
					'properties': ['currentaudiostream', 'audiostreams'],
				},
			}
			result = get_jsonrpc(command) or {}
			current_audio_stream = result.get('currentaudiostream')
			if current_audio_stream: streams.append(current_audio_stream)
			streams.extend(result.get('audiostreams') or [])
		except: pass
		if streams: return streams
		try: return [{'language': i} for i in self.getAvailableAudioStreams() if i]
		except: return []

	def _describe_audio_stream(self, stream):
		language = (stream.get('language') or '').strip()
		name = (stream.get('name') or '').strip()
		parts = []
		if language: parts.append(language)
		if name and name != language: parts.append(name)
		return ' | '.join(parts)

	def _detect_unwanted_audio_language(self, stream):
		for value, allow_name in ((stream.get('language'), False), (stream.get('name'), True)):
			result = self._normalize_unwanted_audio_language(value, allow_name=allow_name)
			if result: return result
		return None

	def _normalize_unwanted_audio_language(self, value, allow_name=False):
		text = (value or '').strip().lower()
		if not text: return None
		if allow_name and any(i in text for i in ('/', '\\', '&', '+', ',', '|', '(', ')', '[', ']')): return None
		text = re.sub(r'[^a-z]+', ' ', text).strip()
		if not text or text in ('unknown', 'und', 'undetermined', 'default', 'original'): return None
		if text in unwanted_audio_language_map: return unwanted_audio_language_map[text]
		tokens = text.split()
		matches = {unwanted_audio_language_map[i] for i in tokens if i in unwanted_audio_language_map}
		if len(matches) == 1 and (not allow_name or len(tokens) <= 2):
			return next(iter(matches))
		return None

	def make_listing(self):
		listitem = make_listitem()
		listitem.setPath(self.url)
		listitem.setContentLookup(False)
		cloud_subtitle_paths = (getattr(self, 'playing_item', {}) or {}).get('cloud_subtitle_paths') or []
		if cloud_subtitle_paths:
			try: listitem.setSubtitles(cloud_subtitle_paths)
			except: pass
		if self.is_generic:
			info_tag = listitem.getVideoInfoTag()
			info_tag.setMediaType('video')
			info_tag.setFilenameAndPath(self.url)
		else:
			self.tmdb_id, self.imdb_id, self.tvdb_id = self.meta_get('tmdb_id', ''), self.meta_get('imdb_id', ''), self.meta_get('tvdb_id', '')
			self.media_type, self.title, self.year = self.meta_get('media_type'), self.meta_get('title'), self.meta_get('year')
			self.season, self.episode = self.meta_get('season', ''), self.meta_get('episode', '')
			self.auto_resume = auto_resume(self.media_type)
			poster = self.meta_get('poster') or poster_empty
			fanart = self.meta_get('fanart') or fanart_empty
			clearlogo = self.meta_get('clearlogo') or ''
			duration, plot, genre, trailer, mpaa = self.meta_get('duration'), self.meta_get('plot'), self.meta_get('genre', ''), self.meta_get('trailer'), self.meta_get('mpaa')
			rating, votes = self.meta_get('rating'), self.meta_get('votes')
			premiered, studio, tagline = self.meta_get('premiered'), self.meta_get('studio', ''), self.meta_get('tagline')
			director, writer, cast, country = self.meta_get('director', ''), self.meta_get('writer', ''), self.meta_get('cast', []), self.meta_get('country', '')
			listitem.setLabel(self.title)
			if self.media_type == 'movie':
				listitem.setArt({'poster': poster, 'fanart': fanart, 'icon': poster, 'clearlogo': clearlogo})
				info_tag = listitem.getVideoInfoTag()
				info_tag.setMediaType('movie'), info_tag.setTitle(self.title), info_tag.setOriginalTitle(self.meta_get('original_title')), info_tag.setPlot(plot)
				if str(self.year).isdigit(): info_tag.setYear(int(self.year))  # TMDb year is '' when the release date is missing
				info_tag.setRating(rating), info_tag.setVotes(votes), info_tag.setMpaa(mpaa)
				info_tag.setDuration(duration), info_tag.setCountries(country), info_tag.setTrailer(trailer), info_tag.setPremiered(premiered)
				info_tag.setTagLine(tagline), info_tag.setStudios(studio), info_tag.setIMDBNumber(self.imdb_id), info_tag.setGenres(genre)
				info_tag.setWriters(writer), info_tag.setDirectors(director), info_tag.setUniqueIDs({'imdb': self.imdb_id, 'tmdb': str(self.tmdb_id)})
				info_tag.setCast([xbmc_actor(name=item['name'], role=item['role'], thumbnail=item['thumbnail']) for item in cast])
			else:
				listitem.setArt({'poster': poster, 'fanart': fanart, 'icon': poster, 'clearlogo': clearlogo, 'tvshow.poster': poster, 'tvshow.clearlogo': clearlogo})
				info_tag = listitem.getVideoInfoTag()
				info_tag.setMediaType('episode'), info_tag.setTitle(self.meta_get('ep_name')), info_tag.setOriginalTitle(self.meta_get('original_title'))
				info_tag.setTvShowTitle(self.title), info_tag.setTvShowStatus(self.meta_get('status')), info_tag.setSeason(self.season), info_tag.setEpisode(self.episode)
				if str(self.year).isdigit(): info_tag.setYear(int(self.year))
				info_tag.setPlot(plot), info_tag.setRating(rating), info_tag.setVotes(votes)
				info_tag.setMpaa(mpaa), info_tag.setDuration(duration), info_tag.setTrailer(trailer), info_tag.setFirstAired(premiered)
				info_tag.setStudios(studio), info_tag.setIMDBNumber(self.imdb_id), info_tag.setGenres(genre), info_tag.setWriters(writer)
				info_tag.setDirectors(director), info_tag.setUniqueIDs({'imdb': self.imdb_id, 'tmdb': str(self.tmdb_id), 'tvdb': str(self.tvdb_id)})
				info_tag.setCast([xbmc_actor(name=item['name'], role=item['role'], thumbnail=item['thumbnail']) for item in cast])
				info_tag.setFilenameAndPath(self.url)
			self.set_resume_point(listitem)
			self.set_playback_properties()
		return listitem

	def _hybrid_resolve_handoff(self, listitem):
		try:
			set_resolved_url(listitem)
			for _ in range(10):
				if self.isPlayingVideo(): return
				sleep(50)
		except:
			pass

	def media_watched_marker(self, force_watched=False):
		self.media_marked = True
		try:
			if self.current_point >= set_watched or force_watched:
				if self.media_type == 'movie': watched_function = mark_movie
				else: watched_function = mark_episode
				try: logger('Fen Light Patched', 'Player marking watched | media_type=%s | tmdb_id=%s | season=%s | episode=%s | force=%s | point=%s | time=%.0f/%.0f' % (
					self.media_type, self.tmdb_id, self.season, self.episode, force_watched, self.current_point, float(self.curr_time), float(self.total_time)))
				except: pass
				watched_params = {'action': 'mark_as_watched', 'tmdb_id': self.tmdb_id, 'title': self.title, 'year': self.year, 'season': self.season, 'episode': self.episode,
									'tvdb_id': self.tvdb_id, 'from_playback': 'true'}
				Thread(target=self.run_media_progress, args=(watched_function, watched_params)).start()
			else:
				clear_property('fenlight.random_episode_history')
				if self.current_point >= set_resume:
					progress_params = {'media_type': self.media_type, 'tmdb_id': self.tmdb_id, 'curr_time': self.curr_time, 'total_time': self.total_time,
									'title': self.title, 'season': self.season, 'episode': self.episode, 'from_playback': 'true'}
					Thread(target=self.run_media_progress, args=(set_bookmark, progress_params)).start()
		except: pass

	def run_media_progress(self, function, params):
		try: function(params)
		except: pass

	def schedule_local_bookmark_clear(self):
		if self.is_generic: return
		Thread(target=self.clear_local_bookmark_after_stop, args=(self.media_type, self.tmdb_id, self.season, self.episode)).start()

	def clear_local_bookmark_after_stop(self, media_type, tmdb_id, season, episode):
		sleep(post_stop_bookmark_clear_delay_ms)
		for count in range(post_stop_bookmark_clear_attempts):
			try:
				clear_local_bookmark(media_type, tmdb_id, season, episode)
			except:
				logger('Fen Light Patched', 'Player.clear_local_bookmark_after_stop exception | attempt=%s/%s | media_type=%s | tmdb_id=%s | season=%s | episode=%s | error=%s' % (
					count + 1, post_stop_bookmark_clear_attempts, media_type, tmdb_id, season, episode, traceback.format_exc().strip()))
			if count < post_stop_bookmark_clear_attempts - 1: sleep(post_stop_bookmark_clear_retry_ms)

	def run_next_ep(self):
		from modules.episode_tools import EpisodeTools
		if not self.media_marked: self.media_watched_marker(force_watched=True)
		EpisodeTools(self.meta, self.nextep_settings).auto_nextep()

	def run_random_continual(self):
		from modules.episode_tools import EpisodeTools
		if not self.media_marked: self.media_watched_marker(force_watched=True)
		EpisodeTools(self.meta).play_random_continual(False)

	def update_playback_time_guard(self):
		try:
			current_time, total_time = float(self.curr_time), float(self.total_time)
			self.playback_time_unstable = False
			if total_time <= 0 or current_time < 0 or current_time > total_time + 15:
				self.playback_time_settle_checks = max(self.playback_time_settle_checks, playback_time_jump_settle_checks)
				self.nextep_near_end_count = 0
				self.playback_time_unstable = True
				return
			self.max_playback_time_seen = max(self.max_playback_time_seen, current_time)
			last_time = self.last_playback_time
			if last_time is not None and abs(current_time - last_time) > playback_time_jump_threshold:
				self.playback_time_settle_checks = playback_time_jump_settle_checks
				self.nextep_near_end_count = 0
				logger('Fen Light Patched', 'Player time jump detected; suppressing timed actions briefly | previous=%.1f | current=%.1f | total=%.1f' % (
					last_time, current_time, total_time))
			if self.playback_time_settle_checks > 0:
				self.playback_time_settle_checks -= 1
				self.playback_time_unstable = True
			self.last_playback_time = current_time
		except:
			self.playback_time_unstable = True

	def should_run_next_ep(self):
		try:
			if getattr(self, 'playback_time_unstable', False):
				self.nextep_near_end_count = 0
				return False
			total_time, current_time = float(self.total_time), float(self.curr_time)
			remaining = total_time - current_time
			if total_time <= 0 or current_time < 0 or remaining < -5:
				self.nextep_near_end_count = 0
				return False
			if round(remaining) > self.start_prep:
				self.nextep_near_end_count = 0
				return False
			self.nextep_near_end_count += 1
			if self.nextep_near_end_count < nextep_near_end_confirmations: return False
			logger('Fen Light Patched', 'Next episode trigger confirmed | current=%.1f | total=%.1f | remaining=%.1f | start_prep=%s' % (
				current_time, total_time, remaining, self.start_prep))
			return True
		except:
			self.nextep_near_end_count = 0
			return False

	def set_resume_point(self, listitem):
		if self.force_start_over:
			# Fen progress was cleared by the resume dialog, but Kodi may still
			# hold an independent bookmark for the plugin URL. StartOffset is
			# Kodi's explicit instruction to begin at the supplied second.
			listitem.setProperty('StartOffset', '0')
			listitem.setProperty('StartPercent', '0')
			return
		if self.playback_percent > 0.0: listitem.setProperty('StartPercent', str(self.playback_percent))

	def info_next_ep(self):
		self.nextep_info_gathered = True
		play_type = 'autoplay_nextep' if self.autoplay_nextep else 'autoscrape_nextep'
		try:
			nextep_settings = auto_nextep_settings(play_type)
			use_window = nextep_settings['alert_method'] == 0
			default_action = nextep_settings['default_action']
			scraper_time = nextep_settings['scraper_time']
			chapter_data = get_infolabel('Player.Chapters') if nextep_settings['use_chapters'] else ''
			final_chapter = self.final_chapter(chapter_data) if nextep_settings['use_chapters'] else None
			percentage = 100 - final_chapter if final_chapter is not None else nextep_settings['window_percentage']
			window_time = max(0, round((percentage/100) * self.total_time))
			self.start_prep = scraper_time + window_time
			self.nextep_settings = {'use_window': use_window, 'window_time': window_time, 'default_action': default_action, 'play_type': play_type, 'scraper_time': scraper_time}
			self.apply_introdb_next_episode_timing()
		except:
			self.start_prep = 0
			self.nextep_settings = {'use_window': True, 'window_time': 0, 'default_action': 'cancel', 'play_type': play_type}

	def final_chapter(self, chapter_data=None):
		try:
			if chapter_data is None: chapter_data = get_infolabel('Player.Chapters')
			total_time = float(getattr(self, 'total_time', 0) or 0)
			chapters = []
			for item in chapter_data.split(','):
				item = item.strip()
				if not item: continue
				try: chapters.append(float(item))
				except: continue
			if not chapters: return None
			last_value = chapters[-1]
			if last_value > 100:
				previous_values = chapters[:-1]
				max_previous = max(previous_values) if previous_values else None
				# If Kodi's tail chapter percentage runs past 100, don't trust chapter timing for this file.
				if total_time and last_value > total_time: return None
				if max_previous is not None and max_previous <= 100: return None
			fallback_value = None
			for value in reversed(chapters):
				if value == 100:
					if fallback_value is None: fallback_value = 100.0
					continue
				if 90 <= value < 100: return value
				if total_time and 0 < value <= total_time:
					value = (value/total_time) * 100
					if 90 <= value < 100: return round(value, 3)
			return fallback_value
		except: pass
		return None

	def start_introdb_lookup(self):
		try:
			if self.is_generic or self.media_type != 'episode' or not st.introdb_enabled(): return
			if self.introdb_lookup_started: return
			self.introdb_lookup_started = True
			Thread(target=self._introdb_lookup, args=(dict(self.meta),)).start()
		except: pass

	def _introdb_lookup(self, meta):
		try:
			from apis.introdb_api import IntroDBAPI
			self.introdb_segments = IntroDBAPI().query_episode_segments(meta) or {}
		except:
			self.introdb_segments = {}
			logger('Fen Light IntroDB', 'lookup exception | error=%s' % traceback.format_exc().strip())
		self.introdb_lookup_done = True

	def introdb_handle_skip_segments(self):
		try:
			if not st.introdb_enabled() or not self.introdb_lookup_done or not self.introdb_segments: return
			if getattr(self, 'playback_time_unstable', False): return
			# Binge mode skips intros and recaps by itself, whatever the button settings say.
			binge_mode = st.introdb_binge_mode()
			if binge_mode or st.introdb_skip_intro(): self.introdb_maybe_show_skip('intro', binge_mode)
			if binge_mode or st.introdb_skip_recap(): self.introdb_maybe_show_skip('recap', binge_mode)
		except:
			logger('Fen Light IntroDB', 'skip handler exception | error=%s' % traceback.format_exc().strip())

	def introdb_maybe_show_skip(self, segment_type, auto_skip=False):
		segment = self.introdb_segments.get(segment_type)
		if not segment: return
		state = self.introdb_skip_state.setdefault(segment_type, {'shown': False})
		if state.get('shown'): return
		try:
			start_time = float(segment.get('start', 0) or 0)
			end_time = float(segment.get('end', 0) or 0)
			current_time = float(self.curr_time)
			total_time = float(self.total_time)
		except: return
		if end_time <= start_time: return
		if float(getattr(self, 'max_playback_time_seen', 0) or 0) >= end_time + introdb_skip_expiry_grace:
			state['shown'] = True
			return
		if current_time >= end_time - 0.5:
			state['shown'] = True
			return
		if current_time < start_time: return
		state['shown'] = True
		skip_target = end_time + 1.0
		if total_time and skip_target >= total_time: skip_target = max(end_time, total_time - 5)
		if auto_skip:
			try: self.seekTime(skip_target)
			except:
				logger('Fen Light IntroDB', 'binge skip %s failed | error=%s' % (segment_type, traceback.format_exc().strip()))
				return
			notification(introdb_binge_skip_labels.get(segment_type, 'Overgeslagen'), 2500)
			logger('Fen Light IntroDB', 'binge skip %s | start=%.1f | end=%.1f | target=%.1f' % (segment_type, start_time, end_time, skip_target))
			return
		from windows.base_window import open_window
		action = open_window(('windows.intro_skip', 'IntroSkip'), 'intro_skip.xml', meta=self.meta, segment_type=segment_type,
							start_time=start_time, end_time=end_time, skip_target=skip_target)
		if action == 'skip':
			logger('Fen Light IntroDB', 'skip %s | start=%.1f | end=%.1f | target=%.1f' % (segment_type, start_time, end_time, skip_target))

	def apply_introdb_next_episode_timing(self):
		try:
			if self.introdb_next_timing_applied: return
			if not st.introdb_enabled() or not st.introdb_next_episode_timing(): return
			if not self.introdb_lookup_done: return
			segment = (self.introdb_segments or {}).get('next_episode')
			if not segment:
				self.introdb_next_timing_applied = True
				return
			window_time = self.introdb_next_window_time(segment)
			self.introdb_next_timing_applied = True
			if window_time is None: return
			scraper_time = int(self.nextep_settings.get('scraper_time', 0) or 0)
			self.nextep_settings['window_time'] = window_time
			self.nextep_settings['introdb_timing'] = segment.get('type', 'end')
			self.start_prep = scraper_time + window_time
			logger('Fen Light IntroDB', 'using %s timing for next episode | start=%.1f | window_time=%s | start_prep=%s' % (
				segment.get('type', 'end'), float(segment.get('start')), window_time, self.start_prep))
		except:
			logger('Fen Light IntroDB', 'next episode timing exception | error=%s' % traceback.format_exc().strip())

	def introdb_next_window_time(self, segment):
		try:
			start_time = float(segment.get('start'))
			total_time = float(self.total_time)
			if start_time <= 0 or total_time <= 0 or start_time >= total_time: return None
			if start_time < max(60, total_time * 0.5): return None
			return max(0, round(total_time - start_time))
		except: return None

	def kill_dialog(self):
		try: self.sources_object._kill_progress_dialog()
		except: close_all_dialog()

	def set_constants(self, url, obj):
		self.url = url
		self.sources_object = obj
		self.is_generic = self.sources_object == 'video'
		if not self.is_generic:
			self.meta = self.sources_object.meta
			self.meta_get, self.kodi_monitor, self.playback_percent = self.meta.get, xbmc_monitor(), self.sources_object.playback_percent or 0.0
			self.force_start_over = bool(getattr(self.sources_object, 'force_start_over', False))
			self.playing_filename = self.sources_object.playing_filename
			self.media_marked, self.nextep_info_gathered = False, False
			self.audio_language_checked, self.audio_language_rejected = False, False
			self.audio_language_check_attempts = 0
			self.introdb_lookup_started, self.introdb_lookup_done = False, False
			self.introdb_segments, self.introdb_skip_state = {}, {}
			self.introdb_next_timing_applied = False
			self.last_playback_time, self.playback_time_unstable = None, False
			self.max_playback_time_seen = 0.0
			self.playback_time_settle_checks, self.nextep_near_end_count = 0, 0
			self.playback_started = False
			self.playback_successful, self.cancel_all_playback = None, False
			self.playing_item = self.sources_object.playing_item
			# A skip request belongs to the source it was made for; a new source starts clean.
			clear_property(subtitle_skip_prop)
			self.subtitle_skip_done, self.subtitle_skip_started = False, monotonic()

	def set_playback_properties(self):
		try:
			trakt_ids = {'tmdb': self.tmdb_id, 'imdb': self.imdb_id, 'slug': make_trakt_slug(self.title)}
			if self.media_type == 'episode': trakt_ids['tvdb'] = self.tvdb_id
			set_property('script.trakt.ids', json.dumps(trakt_ids))
			if self.media_type == 'episode':
				set_property('fenlight.current_media_type', 'episode')
				set_property('fenlight.current_tmdb_id', str(self.tmdb_id))
				set_property('fenlight.current_season', str(self.season))
				set_property('fenlight.current_episode', str(self.episode))
				clear_property('fenlight.current_has_next_episode')
				Thread(target=self.set_next_episode_property, args=(dict(self.meta), str(self.tmdb_id), str(self.season), str(self.episode))).start()
			else:
				clear_property('fenlight.current_media_type')
				clear_property('fenlight.current_tmdb_id')
				clear_property('fenlight.current_season')
				clear_property('fenlight.current_episode')
				clear_property('fenlight.current_has_next_episode')
			if self.playing_filename: set_property('subs.player_filename', self.playing_filename)
			playing_item = getattr(self, 'playing_item', {}) or {}
			selector_source_key = playing_item.get('selector_source_key')
			selector_payload = playing_item.get('selector_subtitle_payload')
			if selector_source_key: set_property('subs.selector_source_key', selector_source_key)
			else: clear_property('subs.selector_source_key')
			if selector_payload: set_property('subs.selector_payload', json.dumps(selector_payload))
			else: clear_property('subs.selector_payload')
			if selector_source_key or selector_payload: set_property('subs.selector_playback_url', self.url)
			else: clear_property('subs.selector_playback_url')
			# Subtitle files that came with this video (its torrent or cloud folder): a4k AI-translates an English one.
			sidecars = playing_item.get('sidecar_subtitles') or []
			if sidecars: set_property('subs.sidecar_subtitles', json.dumps({'playback_url': self.url, 'subtitles': sidecars}))
			else: clear_property('subs.sidecar_subtitles')
		except: pass

	def set_next_episode_property(self, meta=None, tmdb_id='', season='', episode=''):
		def current_playback_matches():
			return all((
				ku.get_property('fenlight.current_tmdb_id') == tmdb_id,
				ku.get_property('fenlight.current_season') == season,
				ku.get_property('fenlight.current_episode') == episode
			))
		try:
			from modules.episode_tools import EpisodeTools
			url_params = EpisodeTools(meta or dict(self.meta), {'play_type': 'autoplay_nextep'}).next_episode_info()
			if not current_playback_matches(): return
			if url_params == 'no_next_episode': set_property('fenlight.current_has_next_episode', 'false')
			elif url_params == 'error': clear_property('fenlight.current_has_next_episode')
			else: set_property('fenlight.current_has_next_episode', 'true')
		except: clear_property('fenlight.current_has_next_episode')

	def mark_recent_show_playback(self):
		# The season list reads this to tell Kodi's reload after playback apart from opening the show fresh.
		if self.media_type == 'episode': set_property('fenlight.recent_show_playback', '%s|%d' % (self.tmdb_id, time()))

	def clear_playback_properties(self):
		clear_property('fenlight.window_stack')
		clear_property('fenlight.current_media_type')
		clear_property('fenlight.current_tmdb_id')
		clear_property('fenlight.current_season')
		clear_property('fenlight.current_episode')
		clear_property('fenlight.current_has_next_episode')
		clear_property('script.trakt.ids')
		clear_property('subs.player_filename')
		clear_property('subs.selector_source_key')
		clear_property('subs.selector_payload')
		clear_property('subs.selector_playback_url')
		clear_property('subs.sidecar_subtitles')

	def clear_playing_item(self):
		playing_item = getattr(self, 'playing_item', {}) or {}
		cache_provider = playing_item.get('cache_provider')
		if cache_provider == 'Offcloud':
			if playing_item.get('direct_debrid_link', False): return
			if store_resolved_to_cloud('Offcloud', 'package' in playing_item): return
			from apis.offcloud_api import OffcloudAPI
			OffcloudAPI().clear_played_torrent(playing_item)

	def run_error(self):
		try: self.sources_object.playback_successful = False
		except: pass
		self.clear_playback_properties()
		notification('Playback Failed', 3500)
		return False
