# -*- coding: utf-8 -*-
import hashlib
# Thanks to kodifitzwell for allowing me to borrow his code
import re
from threading import Thread
from apis.torbox_api import TorBoxAPI, cloud_item_is_playable
from modules import source_utils
from modules.utils import clean_file_name, normalize
from modules.settings import enabled_debrids_check, filter_by_name, torbox_usenet_search_enabled
# from modules.kodi_utils import logger


internal_results, check_title, clean_title, get_aliases_titles = source_utils.internal_results, source_utils.check_title, source_utils.clean_title, source_utils.get_aliases_titles
get_file_info, release_info_format, seas_ep_filter = source_utils.get_file_info, source_utils.release_info_format, source_utils.seas_ep_filter
TorBox = TorBoxAPI()
extensions = source_utils.supported_video_extensions()
subtitle_extensions = ('.srt', '.ass', '.ssa', '.vtt', '.sub')

class source:
	def __init__(self):
		self.scrape_provider = 'tb_cloud'
		self.sources = []

	def results(self, info):
		try:
			if not enabled_debrids_check('tb'): return internal_results(self.scrape_provider, self.sources)
			self.folder_results, self.scrape_results = [], []
			filter_title = filter_by_name(self.scrape_provider)
			self.media_type, title = info.get('media_type'), info.get('title')
			self.title = title
			self.episode_name = info.get('ep_name') or ''
			self.year, self.season, self.episode = int(info.get('year')), info.get('season'), info.get('episode')
			self.premiered = info.get('premiered') if info.get('media_type') == 'episode' else None
			self.tmdb_id, self.imdb_id = info.get('tmdb_id'), info.get('imdb_id')
			self.tvdb_id = info.get('tvdb_id')
			self.force_usenet_search = info.get('force_tb_usenet_search') in (True, 'true', 'True')
			self.usenet_only = info.get('usenet_only') in (True, 'true', 'True')
			self.search_title = clean_file_name(title).replace('&', 'and')
			self.aliases = get_aliases_titles(info.get('aliases', []))
			self.aliases += [i for i in self._alternate_search_titles(title) if not i in self.aliases]
			self.sports_event_queries = self._sports_event_queries(title)
			self.folder_query = clean_title(normalize(title))
			self.folder_queries = self._cloud_folder_queries(title)
			if self.usenet_only: self._scrape_usenet_search()
			else:
				self._scrape_cloud()
				self._scrape_cloud_usenet()
				self._scrape_cloud_webdl()
				if not self.scrape_results or self.force_usenet_search: self._scrape_usenet_search()
			if not self.scrape_results: return internal_results(self.scrape_provider, self.sources)
			def _process():
				for item in self.scrape_results:
					try:
						file_name = normalize(item.get('short_name') or item.get('name') or '')
						if not file_name: continue
						direct_debrid_link = item.get('direct_debrid_link', False)
						if direct_debrid_link in ('usenet_search', 'aiostreams_usenet'):
							if item.get('package'):
								if not self._title_matches_pack(file_name): continue
							elif not check_title(title, file_name, self.aliases, self.year, self.season, self.episode, premiered=self.premiered): continue
						elif filter_title and not (item.get('cloud_folder_title_match') or self._cloud_title_matches(title, file_name)): continue
						display_name = clean_file_name(file_name).replace('html', ' ').replace('+', ' ').replace('-', ' ')
						source_label = ''
						source_site = self.scrape_provider
						if direct_debrid_link in ('usenet_search', 'aiostreams_usenet'):
							is_pack = item.get('package') and not item.get('package') == 'episode'
							source_label = 'NZB PACK' if is_pack else 'NZB'
							if item.get('newznab_label'): source_label = '%s %s' % (item['newznab_label'], source_label)
							source_site = 'torbox'
							file_dl = item['nzb'] if direct_debrid_link == 'usenet_search' else item['url']
							source_id = file_name
						else:
							file_dl = '%d,%d' % (int(item['folder_id']), item['id'])
							source_id = file_dl
							if direct_debrid_link == 'usenet': source_label = 'TB USENET CLOUD'
							elif direct_debrid_link == 'webdl': source_label = 'TB WEBDL CLOUD'
						try: size_bytes = int(item.get('size') or 0)
						except: size_bytes = 0
						size = round(float(size_bytes)/1073741824, 2)
						size_label = '%.2f GB' % size
						if item.get('package_size'):
							try: size_label = 'PACK %.2f GB' % round(float(int(item['package_size']))/1073741824, 2)
							except: pass
						release_name = item.get('release_name') or item.get('name') or file_name
						video_quality, details = get_file_info(name_info=release_info_format(release_name))
						if source_label: details = ' | '.join([i for i in (details, source_label) if i])
						cloud_subtitles = item.get('cloud_subtitles') or []
						if cloud_subtitles:
							subtitle_languages = sorted(set(i.get('language', '').upper() for i in cloud_subtitles if i.get('language')))
							subtitle_label = 'CLOUD SUBS%s' % (' %s' % '/'.join(subtitle_languages) if subtitle_languages else '')
							details = ' | '.join([i for i in (details, subtitle_label) if i])
						sports_event_cloud = self._is_sports_event_movie() and direct_debrid_link not in ('usenet_search', 'aiostreams_usenet')
						sports_event_part = self._sports_event_part_label(file_name) if sports_event_cloud else ''
						sports_event_pack_id = '%s:%s:%s' % (self.scrape_provider, direct_debrid_link or 'torrent', item.get('folder_id')) if sports_event_cloud else ''
						source_item = {'name': file_name, 'display_name': display_name, 'quality': video_quality, 'size': size, 'size_label': size_label,
									'extraInfo': details, 'url_dl': file_dl, 'id': source_id, 'downloads': False, 'direct': True, 'source': source_site,
								'scrape_provider': self.scrape_provider, 'direct_debrid_link': direct_debrid_link, 'hash': item.get('hash'),
								'cloud_subtitles': cloud_subtitles, 'nzb_package': item.get('package') or '', 'newznab': bool(item.get('newznab_label')),
								'sports_event_cloud': sports_event_cloud, 'sports_event_part': sports_event_part, 'sports_event_pack_id': sports_event_pack_id}
						yield source_item
					except: pass
			self.sources = list(_process())
		except Exception as e:
			from modules.kodi_utils import logger
			logger('torbox scraper Exception', str(e))
		internal_results(self.scrape_provider, self.sources)
		return self.sources

	def _scrape_cloud(self):
		try:
			append = self.scrape_results.append
			year_query_list = self._year_query_list()
			try: my_cloud_files = TorBox.user_cloud()
			except: return self.sources
			for item in my_cloud_files['data']:
				if not self._cloud_item_is_playable(item): continue
				folder_matches = self._matches_cloud_folder_query(item.get('name'))
				folder_id = item['id']
				files = item.get('files', [])
				for file in self._cloud_video_files(files):
					file = dict(file)
					file_name = file.get('short_name') or file.get('name') or ''
					if not folder_matches and not self._matches_cloud_folder_query(file_name): continue
					normalized = normalize(file_name)
					folder_name = clean_title(normalized)
					if self.media_type == 'movie':
						if self._is_sports_event_movie():
							if not self._sports_event_file_matches(normalized): continue
						elif not any(x in normalized for x in year_query_list): continue
					elif not self._cloud_episode_matches(file_name, folder_name=item.get('name') if folder_matches else None): continue
					file['short_name'] = file_name
					file['cloud_folder_title_match'] = folder_matches
					file['release_name'] = ' '.join(i for i in (item.get('name'), file.get('name'), file_name) if i)
					file['folder_id'] = folder_id
					file['cloud_subtitles'] = self._cloud_subtitle_files(files, file_name, folder_id)
					append(file)
		except: return

	def _scrape_cloud_usenet(self):
		try:
			append = self.scrape_results.append
			year_query_list = self._year_query_list()
			try: my_cloud_files_usenet = TorBox.user_cloud_usenet()
			except: return self.sources
			for item in my_cloud_files_usenet['data']:
				if not self._cloud_item_is_playable(item): continue
				folder_matches = self._matches_cloud_folder_query(item.get('name'))
				folder_id = item['id']
				files = item.get('files', [])
				for file in self._cloud_video_files(files):
					file = dict(file)
					file_name = file.get('short_name') or file.get('name') or ''
					if not folder_matches and not self._matches_cloud_folder_query(file_name): continue
					normalized = normalize(file_name)
					folder_name = clean_title(normalized)
					if self.media_type == 'movie':
						if self._is_sports_event_movie():
							if not self._sports_event_file_matches(normalized): continue
						elif not any(x in normalized for x in year_query_list): continue
					elif not self._cloud_episode_matches(file_name, folder_name=item.get('name') if folder_matches else None): continue
					file['short_name'] = file_name
					file['cloud_folder_title_match'] = folder_matches
					file['release_name'] = ' '.join(i for i in (item.get('name'), file.get('name'), file_name) if i)
					file['folder_id'] = folder_id
					file['direct_debrid_link'] = 'usenet'
					file['cloud_subtitles'] = self._cloud_subtitle_files(files, file_name, folder_id, 'usenet')
					append(file)
		except: return

	def _scrape_cloud_webdl(self):
		try:
			append = self.scrape_results.append
			year_query_list = self._year_query_list()
			try: my_cloud_files_webdl = TorBox.user_cloud_webdl()
			except: return self.sources
			for item in my_cloud_files_webdl['data']:
				if not self._cloud_item_is_playable(item): continue
				folder_matches = self._matches_cloud_folder_query(item.get('name'))
				folder_id = item['id']
				files = item.get('files', [])
				for file in self._cloud_video_files(files):
					file = dict(file)
					file_name = file.get('short_name') or file.get('name') or ''
					if not folder_matches and not self._matches_cloud_folder_query(file_name): continue
					normalized = normalize(file_name)
					folder_name = clean_title(normalized)
					if self.media_type == 'movie':
						if self._is_sports_event_movie():
							if not self._sports_event_file_matches(normalized): continue
						elif not any(x in normalized for x in year_query_list): continue
					elif not self._cloud_episode_matches(file_name, folder_name=item.get('name') if folder_matches else None): continue
					file['short_name'] = file_name
					file['cloud_folder_title_match'] = folder_matches
					file['release_name'] = ' '.join(i for i in (item.get('name'), file.get('name'), file_name) if i)
					file['name'] = file_name
					file['folder_id'] = folder_id
					file['direct_debrid_link'] = 'webdl'
					file['cloud_subtitles'] = self._cloud_subtitle_files(files, file_name, folder_id, 'webdl')
					append(file)
		except: return

	def _cloud_item_is_playable(self, item):
		return cloud_item_is_playable(item)

	def _scrape_usenet_search(self):
		try:
			if not torbox_usenet_search_enabled(self.media_type, self.force_usenet_search): return
			self._scrape_aiostreams_usenet_search()
			self._scrape_newznab_usenet_search()
		except: return

	def _scrape_newznab_usenet_search(self):
		# NZBs straight from your Newznab indexer (NZBGeek): no TorBox search involved.
		# Only for Scrape Usenet from the context menu and the no-results retry (force_usenet_search):
		# never alongside the torrents of a normal scrape.
		if not (self.usenet_only or self.force_usenet_search): return False
		try:
			from apis.newznab_api import NewznabAPI
			newznab = NewznabAPI()
			if not newznab.enabled(): return False
			append = self.scrape_results.append
			seen = set(i.get('short_name') or i.get('name') for i in self.scrape_results)
			results = newznab.search(self.media_type, self.title, self.year, self.imdb_id, self.tvdb_id, self.season, self.episode)
			for entry in results:
				try:
					file_name = entry.get('title') or ''
					if not file_name or file_name in seen: continue
					item = {'name': file_name, 'short_name': file_name, 'size': entry.get('size') or 0, 'nzb': entry['nzb'],
							'hash': entry.get('guid') or 'nzb:%s' % hashlib.sha1(entry['nzb'].encode('utf-8')).hexdigest(), 'direct_debrid_link': 'usenet_search', 'package': '',
							'indexer': newznab.label, 'newznab_label': newznab.label, 'age': entry.get('posted')}
					if self.media_type == 'episode':
						package = self._episode_result_type(file_name)
						if not package: continue
						item['package'] = package
						if package != 'episode':
							item['package_size'], item['size'] = item['size'], 0
					seen.add(file_name)
					append(item)
				except: pass
			return True
		except Exception as e:
			from modules.kodi_utils import logger
			logger('Fen Light Patched', 'Newznab search exception | %s' % type(e).__name__)
			return False

	def _scrape_aiostreams_usenet_search(self):
		try:
			from apis.aiostreams_api import AIOStreamsAPI
			AIOStreams = AIOStreamsAPI()
			if not AIOStreams.enabled(): return False
			append = self.scrape_results.append
			seen = set()
			results = AIOStreams.usenet_streams(self.media_type, self.imdb_id, self.tmdb_id, self.season, self.episode)
			for item in results:
				try:
					nzb_link = item.get('nzb')
					if not nzb_link or nzb_link in seen: continue
					file_name = item.get('short_name') or item.get('name') or ''
					if not file_name: continue
					if self.media_type == 'episode':
						package = self._episode_result_type(file_name)
						if not package: continue
						item['package'] = package
						if package != 'episode':
							item['package_size'] = item.get('package_size') or item.get('size', 0)
							item['size'] = 0
					seen.add(nzb_link)
					append(item)
				except: pass
			return True
		except: return False

	def _cloud_folder_queries(self, title):
		queries = []
		def _add_query(value):
			value = clean_title(normalize(value or ''))
			if value and not value in queries: queries.append(value)
		_add_query(title)
		if self.media_type == 'movie':
			for item in self.sports_event_queries:
				_add_query(item)
		return queries

	def _cloud_video_files(self, files):
		video_files = []
		for item in files:
			file_name = item.get('short_name') or item.get('name') or ''
			if file_name.endswith(tuple(extensions)): video_files.append(item)
		return video_files

	def _cloud_subtitle_files(self, files, video_file_name, folder_id, direct_debrid_link=False):
		video_stem = clean_title(normalize(re.sub(r'\.[^.]+$', '', video_file_name or '')))
		subtitles = []
		for item in files:
			file_name = item.get('short_name') or item.get('name') or ''
			if not file_name.lower().endswith(subtitle_extensions): continue
			normalized = normalize(file_name)
			subtitle_stem = re.sub(r'(?i)(?:[._ -](?:[a-z]{2,3}))?\.(?:srt|ass|ssa|vtt|sub)$', '', file_name)
			same_stem = clean_title(normalize(subtitle_stem)) == video_stem
			if self.media_type == 'episode':
				if not same_stem and not self._cloud_episode_matches(file_name, title_check=False): continue
			elif not same_stem: continue
			language_match = re.search(r'(?i)[._ -]([a-z]{2,3})\.(?:srt|ass|ssa|vtt|sub)$', file_name)
			language = language_match.group(1).lower() if language_match else ''
			subtitle = dict(item)
			subtitle.update({
				'name': file_name,
				'folder_id': folder_id,
				'direct_debrid_link': direct_debrid_link,
				'language': language,
				'same_stem': same_stem,
			})
			subtitles.append(subtitle)
		subtitles.sort(key=lambda item: (not item.get('same_stem'), not bool(item.get('language')), item.get('name', '').lower()))
		return subtitles

	def _cloud_episode_matches(self, file_name, title_check=True, folder_name=None):
		file_name = normalize(file_name or '')
		patterns = (
			r'(?i)(?:^|[^a-z0-9])s(?:eason)?[._ -]*0*(\d{1,3})[._ -]*e(?:p(?:isode)?)?[._ -]*0*(\d{1,4})(?:[._ -]*e(?:p(?:isode)?)?[._ -]*0*(\d{1,4}))?',
			r'(?i)(?:^|[^a-z0-9])0*(\d{1,3})x0*(\d{1,4})'
		)
		explicit_marker = False
		for pattern in patterns:
			for match in re.finditer(pattern, file_name):
				explicit_marker = True
				season = int(match.group(1))
				episodes = [int(value) for value in match.groups()[1:] if value is not None]
				if season != int(self.season) or int(self.episode) not in episodes: continue
				if not title_check: return True
				if check_title(self.title, file_name, self.aliases, self.year, self.season, self.episode, premiered=self.premiered): return True
				title_prefix = clean_title(normalize(file_name[:match.start()]))
				if not title_prefix or title_prefix in self._cloud_title_queries(): return True
		if explicit_marker: return False
		season_match = re.search(r'(?i)(?:^|[^a-z0-9])s(?:eason)?[._ -]*0*(\d{1,2})(?:[^a-z0-9]|$)', folder_name) if folder_name else None
		# A bare number such as "UFC.13" is only trusted as the episode when the file names the show or the folder names this season.
		loose_number_ok = not title_check or not folder_name or self._file_has_title(file_name) or \
						bool(season_match and int(season_match.group(1)) == int(self.season))
		if loose_number_ok and seas_ep_filter(self.season, self.episode, file_name, premiered=self.premiered): return True
		if not title_check or not folder_name: return False
		if season_match and int(season_match.group(1)) != int(self.season): return False
		stem = re.sub(r'\.[^.]+$', '', file_name.rsplit('/', 1)[-1].rsplit('\\', 1)[-1])
		number_match = re.match(r'^\s*0*(\d{1,3})(?:[a-z])?(?=[._ -]|$)[._ -]*', stem, re.I)
		if number_match:
			# Episode metadata can be localized to placeholders such as "Aflevering 2".
			return int(number_match.group(1)) == int(self.episode) and (int(self.season) == 1 or bool(season_match))
		episode_name = clean_title(normalize(self.episode_name))
		stem = clean_title(normalize(stem))
		return bool(episode_name and stem == episode_name)

	def _matches_cloud_folder_query(self, name):
		if not name: return False
		return any(self._title_phrase_in(query, name) for query in self.folder_queries)

	def _title_phrase_in(self, query, name):
		# Match the title only on whole words, so "Tracker" matches "Tracker.2024.S01" but not "UFC...OKQTrackers".
		query = re.sub(r'[^a-z0-9]+', '', (query or '').lower())
		if not query: return False
		tokens = [i for i in re.split(r'[^a-z0-9]+', normalize(name or '').lower()) if i]
		for start in range(len(tokens)):
			joined = ''
			for token in tokens[start:]:
				joined += token
				if joined == query: return True
				if not query.startswith(joined): break
		return False

	def _file_has_title(self, file_name):
		return any(self._title_phrase_in(query, file_name) for query in self._cloud_title_queries())

	def _cloud_title_queries(self):
		queries = list(self.folder_queries)
		for title in self._query_titles():
			query = clean_title(normalize(title or ''))
			if query and not query in queries: queries.append(query)
		return queries

	def _is_sports_event_movie(self):
		return self.media_type == 'movie' and bool(self.sports_event_queries)

	def _sports_event_file_matches(self, file_name):
		file_name = clean_title(normalize(file_name or ''))
		if not file_name: return False
		for query in self.sports_event_queries:
			query = clean_title(normalize(query or ''))
			if query and query in file_name: return True
		return False

	def _is_main_card_file(self, file_name):
		return bool(re.search(r'(^|[^a-z0-9])main[^a-z0-9]*card([^a-z0-9]|$)', normalize(file_name or '').lower()))

	def _sports_event_part_label(self, file_name):
		if self._is_main_card_file(file_name): return 'Main Card'
		if self._is_early_prelims_file(file_name): return 'Early Prelims'
		if self._is_prelims_file(file_name): return 'Prelims'
		return 'Event Video'

	def _is_early_prelims_file(self, file_name):
		return bool(re.search(r'(^|[^a-z0-9])early[^a-z0-9]*prelims?([^a-z0-9]|$)', normalize(file_name or '').lower()))

	def _is_prelims_file(self, file_name):
		file_name = normalize(file_name or '').lower()
		return bool(re.search(r'(^|[^a-z0-9])(early[^a-z0-9]*prelims?|prelims?|preliminary)([^a-z0-9]|$)', file_name))

	def _cloud_title_matches(self, title, file_name):
		if check_title(title, file_name, self.aliases, self.year, self.season, self.episode, premiered=self.premiered): return True
		for query in self._cloud_title_queries():
			if len(query) > 5 and self._title_phrase_in(query, file_name): return True
		file_name = clean_title(normalize(file_name or ''))
		if not file_name: return False
		if self.media_type != 'movie': return False
		for query in self.sports_event_queries:
			query = clean_title(normalize(query or ''))
			if query and query in file_name: return True
		return False

	def _sports_event_queries(self, title):
		title = normalize(title or '')
		release = re.sub(r'[^a-z0-9]+', '.', title.lower()).strip('.')
		event_patterns = (
			r'^(ufc|wwe|aew|bellator|pfl|bkfc|glory)\.(\d{1,4})(?:\.|$)',
			r'^(one)\.(?:championship|fight\.night)\.(\d{1,4})(?:\.|$)'
		)
		results = []
		for pattern in event_patterns:
			match = re.search(pattern, release)
			if not match: continue
			results.append('%s %s' % (match.group(1), match.group(2)))
			break
		if not results: return results
		results.extend(self._alternate_search_titles(title))
		return results

	def _search_names(self):
		if self.media_type == 'movie':
			queries = ['%s %d' % (title, self.year) for title in self._query_titles()]
		else:
			queries = []
			for title in self._query_titles():
				queries.extend(('%s S%02dE%02d' % (title, self.season, self.episode),
								'%s S%02d' % (title, self.season),
								'%s Season %d' % (title, self.season)))
		return [i for n, i in enumerate(queries) if i and not i in queries[:n]]

	def _query_titles(self):
		titles = [self.search_title]
		for title in self.aliases:
			title = clean_file_name(title).replace('&', 'and')
			if title and not title in titles: titles.append(title)
		return titles[:3]

	def _episode_result_type(self, file_name):
		if not self._title_matches_pack(file_name): return ''
		if seas_ep_filter(self.season, self.episode, file_name, premiered=self.premiered): return 'episode'
		if self._episode_in_range(file_name): return 'season'
		if self._has_wrong_single_episode(file_name): return ''
		if self._has_season_marker(file_name): return 'season'
		return ''

	def _title_matches_pack(self, file_name):
		stem = self._release_stem(file_name)
		if not stem: return False
		for title in self._query_titles():
			if stem == clean_title(normalize(title)): return True
		return False

	def _release_stem(self, file_name):
		release = '.%s.' % re.sub(r'[^a-z0-9]+', '.', normalize(file_name).lower()).strip('.')
		season, season_fill = str(self.season), str(self.season).zfill(2)
		split_markers = ('.s%s.' % season, '.s%s.' % season_fill, '.s%se' % season, '.s%se' % season_fill,
						'.season.%s.' % season, '.season%s.' % season,
						'.season.%s.' % season_fill, '.season%s.' % season_fill)
		for marker in split_markers:
			if marker in release:
				return clean_title(release.split(marker, 1)[0])
		# A release named by air date (The.Daily.Show.2026.12.09...) has its title before the date.
		airdate = self._airdate_marker()
		if airdate and airdate in release: return clean_title(release.split(airdate, 1)[0])
		return ''

	def _airdate_marker(self):
		try:
			year, month, day = (int(i) for i in re.fullmatch(r'(\d{4})[-.](\d{2})[-.](\d{2})', str(self.premiered or '').strip()[:10]).groups())
			return '.%04d.%02d.%02d.' % (year, month, day)
		except: return ''

	def _has_season_marker(self, file_name):
		release = '.%s.' % re.sub(r'[^a-z0-9]+', '.', normalize(file_name).lower()).strip('.')
		season, season_fill = str(self.season), str(self.season).zfill(2)
		return any(i in release for i in ('.s%s.' % season, '.s%s.' % season_fill,
										'.season.%s.' % season, '.season%s.' % season,
										'.season.%s.' % season_fill, '.season%s.' % season_fill))

	def _has_wrong_single_episode(self, file_name):
		release = re.sub(r'[^a-z0-9]+', '.', normalize(file_name).lower())
		season = str(self.season)
		episode, episode_fill = str(self.episode), str(self.episode).zfill(2)
		pattern = r'(?:^|\.)(?:s0?%s|season\.?0?%s)\.?e(?:p|pisode)?\.?0?(\d{1,3})(?:\.|$)' % (season, season)
		match = re.search(pattern, release)
		if not match: return False
		return match.group(1).lstrip('0') not in (episode, episode_fill.lstrip('0'))

	def _episode_in_range(self, file_name):
		release = re.sub(r'[^a-z0-9]+', '.', normalize(file_name).lower())
		season, episode = int(self.season), int(self.episode)
		range_patterns = (r's0?%d\.?e0?(\d{1,3})(?:\.?e0?|\.to\.e?0?)(\d{1,3})(?!p|bit|gb|\d)' % season,
							r's0?%d\.?e0?(\d{1,3})\.to\.e?0?(\d{1,3})(?!p|bit|gb|\d)' % season,
							r'season\.?0?%d\.?episode\.?0?(\d{1,3})\.?episode?\.?0?(\d{1,3})(?!p|bit|gb|\d)' % season)
		for pattern in range_patterns:
			match = re.search(pattern, release)
			if not match: continue
			start, end = int(match.group(1)), int(match.group(2))
			if start <= episode <= end: return True
		return False

	def _alternate_search_titles(self, title):
		title = title or ''
		candidates = []
		if ' - ' in title: candidates.append(title.split(' - ', 1)[1])
		if ':' in title: candidates.append(title.split(':', 1)[1])
		results = []
		for item in candidates:
			item = clean_file_name(item).replace('&', 'and').strip()
			if item and not item in results: results.append(item)
		return results

	def _year_query_list(self):
		return (str(self.year), str(self.year+1), str(self.year-1))
