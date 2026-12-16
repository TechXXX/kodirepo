import re
import requests
from hashlib import sha256
from threading import Thread
from time import time
from urllib.parse import urlencode
from caches.base_cache import connect_database
from caches.settings_cache import get_setting, set_setting
from caches.main_cache import cache_object
from modules.source_utils import supported_video_extensions, seas_ep_filter, is_multi_episode, EXTRAS
from modules.movie_files import pick_movie_files
from modules.kodi_utils import make_session, kodi_dialog, ok_dialog, notification, confirm_dialog, sleep, logger

base_url = 'https://api.torbox.app/v1/api/'
stats = 'user/me'
download = 'torrents/requestdl'
remove = 'torrents/controltorrent'
history = 'torrents/mylist'
explore = 'torrents/mylist?id=%s'
cache = 'torrents/checkcached'
cloud = 'torrents/createtorrent'
cloud_usenet = 'usenet/createusenetdownload'
download_usenet = 'usenet/requestdl'
remove_usenet = 'usenet/controlusenetdownload'
history_usenet = 'usenet/mylist'
explore_usenet = 'usenet/mylist?id=%s'
download_webdl = 'webdl/requestdl'
remove_webdl = 'webdl/controlwebdownload'
history_webdl = 'webdl/mylist'
explore_webdl = 'webdl/mylist?id=%s'
user_agent = 'Mozilla/5.0'
timeout = 20.0
session = make_session(base_url)

def cloud_item_is_playable(item):
	if not item.get('download_finished'): return False
	if item.get('download_present') is False: return False
	state = str(item.get('download_state') or item.get('status') or '').lower()
	return not any(marker in state for marker in ('expired', 'failed', 'deleted', 'removed', 'unavailable'))

class TorBoxAPI:

	def __init__(self):
		self.token = get_setting('fenlight.tb.token')

	def _carries_indexer_key(self, *values):
		# An NZB link with an indexer API key (apikey=) must never reach TorBox: TorBox would fetch it from its own
		# servers and the indexer sees the key used from several IPs (NZBGeek flagged the owner's account for this).
		def strings(v):
			if isinstance(v, dict):
				for i in v.values(): yield from strings(i)
			elif isinstance(v, (list, tuple)):
				for i in v: yield from strings(i)
			elif isinstance(v, str): yield v
		for v in values:
			for s in strings(v):
				if 'apikey=' in s.lower():
					from modules.kodi_utils import logger
					logger('Fen Light Patched', 'TorBox request refused: it carried an indexer API key')
					return True
		return False

	def _get(self, url, data={}):
		if self.token in ('empty_setting', ''): return None
		if self._carries_indexer_key(data): return None
		headers = {'Authorization': 'Bearer %s' % self.token}
		url = base_url + url
		response = session.get(url, params=data, headers=headers, timeout=timeout)
		return response.json()

	def _post(self, url, params=None, json=None, data=None, files=None):
		if self.token in ('empty_setting', '') and not 'token' in url: return None
		if self._carries_indexer_key(params, json, data): return None
		headers = {'Authorization': 'Bearer %s' % self.token}
		url = base_url + url
		response = session.post(url, params=params, json=json, data=data, files=files, headers=headers, timeout=timeout)
		return response.json()

	def add_headers_to_url(self, url):
		return url + '|' + urlencode({'User-Agent': user_agent})

	def account_info(self):
		return self._get(stats)

	def user_cloud(self):
		string = 'tb_user_cloud'
		url = history
		return cache_object(self._get, string, url, False, 0.03)

	def user_cloud_usenet(self):
		string = 'tb_user_cloud_usenet'
		url = history_usenet
		return cache_object(self._get, string, url, False, 0.03)

	def user_cloud_webdl(self):
		string = 'tb_user_cloud_webdl'
		url = history_webdl
		return cache_object(self._get, string, url, False, 0.03)

	def user_cloud_info(self, request_id=''):
		string = 'tb_user_cloud_%s' % request_id
		url = explore % request_id
		return cache_object(self._get, string, url, False, 0.03)

	def user_cloud_info_usenet(self, request_id=''):
		string = 'tb_user_cloud_usenet_%s' % request_id
		url = explore_usenet % request_id
		return cache_object(self._get, string, url, False, 0.03)

	def user_cloud_info_webdl(self, request_id=''):
		string = 'tb_user_cloud_webdl_%s' % request_id
		url = explore_webdl % request_id
		return cache_object(self._get, string, url, False, 0.03)

	def user_cloud_clear(self):
		if not confirm_dialog(): return
		data = {'all': True, 'operation': 'delete'}
		self._post(remove, json=data)
		self._post(remove_usenet, json=data)
		self._post(remove_webdl, json=data)
		self.clear_cache()

	def clear_user_cloud_cache(self):
		try:
			dbcon = connect_database('maincache_db')
			dbcon.execute("""DELETE FROM maincache WHERE id LIKE ?""", ('tb_user_cloud%',))
			dbcon.close()
			return True
		except: return False

	def _queue_temporary_transfer(self, kind, transfer_id, retry_delay=300):
		try:
			dbcon = connect_database('maincache_db')
			dbcon.execute('CREATE TABLE IF NOT EXISTS torbox_cleanup (account text not null, kind text not null, transfer_id integer not null, created_at integer not null, retry_at integer not null, attempts integer not null default 0, unique (account, kind, transfer_id))')
			now = int(time())
			dbcon.execute('INSERT OR IGNORE INTO torbox_cleanup (account, kind, transfer_id, created_at, retry_at) VALUES (?, ?, ?, ?, ?)',
						  (sha256(self.token.encode('utf-8')).hexdigest(), kind, int(transfer_id), now, now + retry_delay))
			dbcon.close()
		except Exception as exc: logger('Fen Light Patched', 'TorBox cleanup queue failed | kind=%s | id=%s | error=%s' % (kind, transfer_id, str(exc)))

	def _forget_temporary_transfer(self, kind, transfer_id):
		try:
			dbcon = connect_database('maincache_db')
			dbcon.execute('DELETE FROM torbox_cleanup WHERE account=? AND kind=? AND transfer_id=?',
						  (sha256(self.token.encode('utf-8')).hexdigest(), kind, int(transfer_id)))
			dbcon.close()
		except Exception as exc: logger('Fen Light Patched', 'TorBox cleanup queue removal failed | kind=%s | id=%s | error=%s' % (kind, transfer_id, str(exc)))

	def cleanup_temporary_transfer(self, kind, transfer_id):
		if kind not in ('torrent', 'usenet'): return False
		try:
			delete = self.delete_torrent if kind == 'torrent' else self.delete_usenet
			response = delete(transfer_id)
			if isinstance(response, dict) and response.get('success') is True:
				self._forget_temporary_transfer(kind, transfer_id)
				self.clear_user_cloud_cache()
				logger('Fen Light Patched', 'TorBox temporary transfer deleted | kind=%s | id=%s' % (kind, transfer_id))
				return True
		except Exception as exc:
			logger('Fen Light Patched', 'TorBox temporary transfer delete failed | kind=%s | id=%s | error=%s' % (kind, transfer_id, str(exc)))
		try:
			dbcon = connect_database('maincache_db')
			dbcon.execute('UPDATE torbox_cleanup SET attempts=attempts+1, retry_at=? WHERE account=? AND kind=? AND transfer_id=?',
						  (int(time()) + 300, sha256(self.token.encode('utf-8')).hexdigest(), kind, int(transfer_id)))
			dbcon.close()
		except Exception as exc: logger('Fen Light Patched', 'TorBox cleanup retry scheduling failed | kind=%s | id=%s | error=%s' % (kind, transfer_id, str(exc)))
		logger('Fen Light Patched', 'TorBox temporary transfer delete pending retry | kind=%s | id=%s' % (kind, transfer_id))
		return False

	def retry_pending_cleanup(self):
		if self.token in ('empty_setting', ''): return 0
		try:
			dbcon = connect_database('maincache_db')
			pending = dbcon.execute('SELECT kind, transfer_id FROM torbox_cleanup WHERE account=? AND retry_at <= ? ORDER BY retry_at LIMIT 20',
								   (sha256(self.token.encode('utf-8')).hexdigest(), int(time()))).fetchall()
			dbcon.close()
		except Exception as exc:
			logger('Fen Light Patched', 'TorBox cleanup queue read failed | error=%s' % str(exc))
			return 0
		for kind, transfer_id in pending: self.cleanup_temporary_transfer(kind, transfer_id)
		return len(pending)

	def torrent_info(self, request_id=''):
		url = explore % request_id
		return self._get(url)

	def delete_torrent(self, request_id=''):
		data = {'torrent_id': request_id, 'operation': 'delete'}
		return self._post(remove, json=data)

	def delete_usenet(self, request_id=''):
		data = {'usenet_id': request_id, 'operation': 'delete'}
		return self._post(remove_usenet, json=data)

	def delete_webdl(self, request_id=''):
		data = {'webdl_id': request_id, 'operation': 'delete'}
		return self._post(remove_webdl, json=data)

	def cloud_thumbnail(self, folder_id, file_id, media_type):
		# TorBox supplies the still beside the playlist. Never expose the signed URL to Kodi.
		from urllib.parse import urlsplit
		kind = {'torrent': 'torrent', 'usenet': 'usenet', 'webdl': 'webdownload'}.get(media_type)
		if not kind or self.token in (None, '', 'empty_setting'): return
		params = {'id': int(folder_id), 'file_id': int(file_id), 'type': kind, 'scrobbling_enabled': 'false'}
		response = session.get(base_url + 'stream/createstream', params=params,
			headers={'Authorization': 'Bearer %s' % self.token}, timeout=(2, 4), allow_redirects=False)
		if response.status_code != 200: return
		data = response.json().get('data') or {}
		if (data.get('metadata') or {}).get('thumbnail') != 'thumbnail.png': return
		playlist = urlsplit(data.get('hls_url') or '')
		if playlist.scheme != 'https' or not (playlist.hostname or '').endswith(('.tb-cdn.io', '.torbox.app')): return
		if not playlist.path.endswith('/playlist.m3u8'): return
		url = playlist._replace(path=playlist.path.rsplit('/', 1)[0] + '/thumbnail.png').geturl()
		with requests.get(url, stream=True, timeout=(2, 4), allow_redirects=False) as image:
			if image.status_code != 200: return
			content = bytearray()
			for chunk in image.iter_content(65536):
				content.extend(chunk)
				if len(content) > 2 * 1024 * 1024: return
			if content.startswith(b'\x89PNG\r\n\x1a\n') and content.endswith(b'IEND\xaeB\x60\x82'):
				return content

	def unrestrict_link(self, file_id):
		self.last_unrestrict_error = None
		torrent_id, file_id = file_id.split(',')
		data = {'token': self.token, 'torrent_id': torrent_id, 'file_id': file_id}
		try:
			response = self._get(download, data=data)
			url = response.get('data') if isinstance(response, dict) else None
			if not url: self.last_unrestrict_error = self._resolve_error(response)
			return url or None
		except Exception as e:
			self.last_unrestrict_error = 'exception=%s' % self._log_safe(repr(e))
			return None

	def unrestrict_usenet(self, file_id):
		usenet_id, file_id = file_id.split(',')
		params = {'token': self.token, 'usenet_id': usenet_id, 'file_id': file_id}
		try: return self._get(download_usenet, data=params)['data']
		except: return None

	def unrestrict_webdl(self, file_id):
		web_id, file_id = file_id.split(',')
		params = {'token': self.token, 'web_id': web_id, 'file_id': file_id}
		try: return self._get(download_webdl, data=params)['data']
		except: return None

	def add_magnet(self, magnet):
		data = {'magnet': magnet, 'seed': 3, 'allow_zip': False}
		return self._post(cloud, data=data)

	def add_usenet(self, link, name='', nzb_bytes=None):
		# nzb_bytes: the NZB itself. Used for your own Newznab indexer, whose links carry your API key:
		# TorBox must not download them (NZBGeek flags a key used from TorBox's servers too).
		data = {'post_processing': -1, 'as_queued': False, 'add_only_if_cached': True}
		if name: data['name'] = name
		if nzb_bytes:
			return self._post(cloud_usenet, data=data, files={'file': ('%s.nzb' % (name or 'release'), nzb_bytes, 'application/x-nzb')})
		data['link'] = link
		return self._post(cloud_usenet, data=data)

	def check_cache_single(self, _hash):
		return self._get(cache, data={'hash': _hash, 'format': 'list'})

	def check_cache(self, hashlist):
		data = {'hashes': hashlist}
		return self._post(cache, params={'format': 'list'}, json=data)

	def create_transfer(self, magnet_url):
		result = self.add_magnet(magnet_url)
		if not result['success']: return ''
		return result['data'].get('torrent_id', '')

	def create_usenet_transfer(self, link, name='', nzb_bytes=None):
		result = self.add_usenet(link, name, nzb_bytes)
		if not result or not result.get('success'): return ''
		data = result.get('data') or {}
		if isinstance(data, int): return data
		return data.get('usenet_id') or data.get('usenetdownload_id') or data.get('usenetdownloadId') or data.get('id') or ''

	def resolve_usenet_search(self, link, name, title, season, episode, premiered=None, nzb_bytes=None):
		file_url, usenet_id = None, None
		keep_in_cloud = get_setting('fenlight.store_resolved_to_cloud.torbox', '0') == '1'
		try:
			extensions = supported_video_extensions()
			extras_filtering_list = tuple(i for i in EXTRAS if not i in (title or '').lower())
			logger('Fen Light Patched', 'TorBox Usenet Search resolve start | name=%s | title=%s | season=%s | episode=%s' % (name, title, season, episode))
			usenet_id = self.create_usenet_transfer(link, name, nzb_bytes)
			if not usenet_id:
				logger('Fen Light Patched', 'TorBox Usenet Search resolve failed | reason=create_transfer | name=%s' % name)
				return None
			if not keep_in_cloud: self._queue_temporary_transfer('usenet', usenet_id)
			selected_files = self._usenet_transfer_video_files(usenet_id, extensions)
			logger('Fen Light Patched', 'TorBox Usenet Search transfer files | usenet_id=%s | count=%s | files=%s' % (
				usenet_id, len(selected_files), self._debug_usenet_files(selected_files)))
			if not selected_files:
				logger('Fen Light Patched', 'TorBox Usenet Search resolve failed | reason=no_video_files | usenet_id=%s' % usenet_id)
				return None
			if season:
				pre_filter_count, all_video_files = len(selected_files), selected_files
				selected_files = [i for i in selected_files if seas_ep_filter(season, episode, i['filename'], premiered=premiered)]
				selected_files = [i for i in selected_files if not any(x in i['filename'].lower() for x in extras_filtering_list)]
				# A single-episode file beats a bigger multi-episode one (it starts at an earlier episode).
				selected_files.sort(key=lambda k: (is_multi_episode(k['filename']), -k['size']))
				if not selected_files and self._obfuscated_single_episode(all_video_files, name, season, episode, premiered):
					# Usenet posters scramble file names (8usEYk14jarSwMIpWBX5jubByReNjgpS.mkv). With one video file in an
					# NZB whose release name is this episode, that file is the episode.
					selected_files = all_video_files
					logger('Fen Light Patched', 'TorBox Usenet Search accepted obfuscated file | usenet_id=%s | target=S%02dE%02d' % (usenet_id, int(season), int(episode)))
				if not selected_files:
					logger('Fen Light Patched', 'TorBox Usenet Search resolve failed | reason=episode_filter | usenet_id=%s | before=%s | target=S%02dE%02d' % (
						usenet_id, pre_filter_count, int(season), int(episode)))
			else:
				if self._m2ts_check(selected_files):
					logger('Fen Light Patched', 'TorBox Usenet Search resolve failed | reason=m2ts_folder | usenet_id=%s' % usenet_id)
					return None
				selected_files = [i for i in selected_files if not any(x in i['filename'].lower() for x in extras_filtering_list)]
				selected_files.sort(key=lambda k: k['size'], reverse=True)
			if not selected_files: return None
			chosen_file = selected_files[0]
			logger('Fen Light Patched', 'TorBox Usenet Search selected file | usenet_id=%s | filename=%s | size=%s' % (
				usenet_id, chosen_file.get('filename'), chosen_file.get('size')))
			file_key = chosen_file['url']
			file_url = self.unrestrict_usenet(file_key)
			logger('Fen Light Patched', 'TorBox Usenet Search requestdl | usenet_id=%s | success=%s' % (usenet_id, bool(file_url)))
			return file_url
		except Exception as e:
			logger('Fen Light Patched', 'TorBox Usenet Search resolve exception | usenet_id=%s | error=%s' % (usenet_id, str(e)))
			return None
		finally:
			if usenet_id:
				if not file_url or not keep_in_cloud:
					if keep_in_cloud: self._queue_temporary_transfer('usenet', usenet_id)
					Thread(target=self.cleanup_temporary_transfer, args=('usenet', usenet_id)).start()

	def _obfuscated_single_episode(self, video_files, release_name, season, episode, premiered=None):
		if len(video_files) != 1: return False
		file_name = video_files[0].get('filename') or ''
		if re.search(r'(?i)s\d{1,2}\W?e\d{1,3}|\b\d{1,2}x\d{2,3}\b|season|episode', file_name): return False
		try: return bool(seas_ep_filter(season, episode, release_name or '', premiered=premiered))
		except: return False

	def _debug_usenet_files(self, selected_files):
		return ' / '.join(['%s (%s)' % (i.get('filename', '')[:120], i.get('size')) for i in selected_files[:5]])

	def _usenet_transfer_video_files(self, usenet_id, extensions):
		for _ in range(8):
			try:
				transfer = self._get(explore_usenet % usenet_id, data={'bypass_cache': True})
				files = (transfer.get('data') or {}).get('files') or []
				selected_files = []
				for item in files:
					filename = item.get('short_name') or item.get('name') or ''
					if not filename.lower().endswith(tuple(extensions)): continue
					selected_files.append({'url': '%d,%d' % (int(usenet_id), item['id']), 'filename': filename, 'size': item['size']})
				if selected_files: return selected_files
			except: pass
			sleep(1000)
		return []

	def _resolve_error(self, response):
		# Short, token-free description of a failed TorBox reply for the log.
		if not isinstance(response, dict): return 'reply=%s' % type(response).__name__
		parts = ['%s=%s' % (key, response.get(key)) for key in ('error', 'detail') if response.get(key)]
		data = response.get('data')
		if isinstance(data, dict):
			parts += ['%s=%s' % (key, data.get(key)) for key in ('download_state', 'download_finished', 'download_present') if key in data]
		return self._log_safe(' '.join(parts) or 'success=%s' % response.get('success'))

	def _log_safe(self, text):
		text = str(text)
		if self.token and self.token != 'empty_setting': text = text.replace(self.token, '***')
		return text[:300]

	def _log_resolve_failure(self, step, torrent_id, info_hash, title, reason):
		logger('Fen Light Patched', 'TorBox resolve failed | step=%s | torrent_id=%s | hash=%s | title=%s | %s' % (
			step, torrent_id, info_hash, title, reason))

	def _torrent_files_with_retry(self, torrent_id, attempts=3, delay=700):
		# Right after createtorrent TorBox can briefly answer without the file list, even for cached torrents.
		reason = None
		for attempt in range(1, attempts + 1):
			try:
				response = self.torrent_info(torrent_id)
				data = response.get('data') if isinstance(response, dict) else None
				files = data.get('files') if isinstance(data, dict) else None
				if files: return files, attempt, None
				reason = self._resolve_error(response) if not (isinstance(response, dict) and response.get('success')) \
						 else 'no_files_yet %s' % self._resolve_error(response)
			except Exception as e: reason = 'exception=%s' % self._log_safe(repr(e))
			if attempt < attempts: sleep(delay)
		return None, attempts, reason

	def _unrestrict_with_retry(self, file_key, attempts=2, delay=700):
		reason = None
		for attempt in range(1, attempts + 1):
			self.last_unrestrict_error = None
			url = self.unrestrict_link(file_key)
			if url: return url, attempt, None
			reason = getattr(self, 'last_unrestrict_error', None) or 'no_link'
			if attempt < attempts: sleep(delay)
		return None, attempts, reason

	def resolve_magnet(self, magnet_url, info_hash, store_to_cloud, title, season, episode, temporary_download=False, premiered=None, year=None, aliases=None):
		step = 'start'
		try:
			self.temporary_download_id = None
			self.torrent_subtitles = []
			file_url, match, torrent_id = None, False, None
			extensions = supported_video_extensions()
			extras_filtering_list = tuple(i for i in EXTRAS if not i in title.lower())
			step = 'add_magnet'
			torrent = self.add_magnet(magnet_url)
			if not isinstance(torrent, dict) or not torrent.get('success'):
				self._log_resolve_failure(step, None, info_hash, title, self._resolve_error(torrent))
				return None
			torrent_id = torrent['data']['torrent_id']
			if temporary_download:
				self._queue_temporary_transfer('torrent', torrent_id, retry_delay=86400)
				self.temporary_download_id = torrent_id
			elif not store_to_cloud: self._queue_temporary_transfer('torrent', torrent_id)
			step = 'torrent_info'
			torrent_files, attempts, reason = self._torrent_files_with_retry(torrent_id)
			if torrent_files is None:
				self._log_resolve_failure(step, torrent_id, info_hash, title, 'attempts=%s | %s' % (attempts, reason))
				return None
			if attempts > 1: logger('Fen Light Patched', 'TorBox resolve file list ready after retry | torrent_id=%s | attempts=%s' % (torrent_id, attempts))
			step = 'select_file'
			selected_files = [{'url': '%d,%d' % (torrent_id, item['id']), 'filename': item['short_name'], 'size': item['size']} \
							for item in torrent_files if item['short_name'].lower().endswith(tuple(extensions))]
			if not selected_files:
				logger('Fen Light Patched', 'TorBox resolve rejected transfer | reason=no_video_files | torrent_id=%s | title=%s' % (torrent_id, title))
				return None
			if season:
				selected_files = [i for i in selected_files if seas_ep_filter(season, episode, i['filename'], premiered=premiered)]
				selected_files = [i for i in selected_files if not any(x in i['filename'].lower() for x in extras_filtering_list)]
				# A single-episode file beats a bigger multi-episode one (it starts at an earlier episode).
				selected_files.sort(key=lambda k: (is_multi_episode(k['filename']), -k['size']))
			else:
				if self._m2ts_check(selected_files):
					logger('Fen Light Patched', 'TorBox resolve rejected transfer | reason=m2ts_folder | torrent_id=%s | title=%s' % (torrent_id, title))
					return None
				selected_files = [i for i in selected_files if not any(x in i['filename'].lower() for x in extras_filtering_list)]
				candidates = selected_files
				video_count = len(candidates)
				selected_files, pick_reason = pick_movie_files(candidates, title, year, aliases)
				if pick_reason == 'other_film':
					logger('Fen Light Patched', 'TorBox resolve rejected transfer | reason=other_film | torrent_id=%s | title=%s | year=%s | videos=%s | files=%s' % (
						torrent_id, title, year, video_count, self._log_safe(' / '.join(i['filename'] for i in sorted(candidates, key=lambda k: -k['size'])[:6]))))
					return None
				if selected_files:
					logger('Fen Light Patched', 'TorBox resolve picked movie file by name | torrent_id=%s | title=%s | year=%s | videos=%s | file=%s' % (
						torrent_id, title, year, video_count, self._log_safe(selected_files[0]['filename'])))
			if not selected_files:
				logger('Fen Light Patched', 'TorBox resolve rejected transfer | reason=media_filter | torrent_id=%s | title=%s' % (torrent_id, title))
				return None
			file_key = selected_files[0]['url']
			step = 'requestdl'
			file_url, attempts, reason = self._unrestrict_with_retry(file_key)
			if not file_url:
				self._log_resolve_failure(step, torrent_id, info_hash, title, 'attempts=%s | %s' % (attempts, reason))
				return None
			if attempts > 1: logger('Fen Light Patched', 'TorBox resolve download link ready after retry | torrent_id=%s | attempts=%s' % (torrent_id, attempts))
			if not temporary_download:
				# Before the temporary transfer is deleted: links to the subtitle files shipped with this video.
				self.torrent_subtitles = self._torrent_subtitle_links(torrent_id, torrent_files, file_key, season, episode, premiered, extensions)
			if store_to_cloud and file_url: logger('Fen Light Patched', 'TorBox resolve keeping transfer alive | torrent_id=%s | title=%s | success=True' % (torrent_id, title))
			return file_url
		except Exception as e:
			self._log_resolve_failure(step, torrent_id, info_hash, title, 'exception=%s' % self._log_safe(repr(e)))
			return None
		finally:
			if torrent_id:
				if not file_url or not store_to_cloud:
					if store_to_cloud: self._queue_temporary_transfer('torrent', torrent_id)
					Thread(target=self.cleanup_temporary_transfer, args=('torrent', torrent_id)).start()
					self.temporary_download_id = None

	def _torrent_subtitle_links(self, torrent_id, torrent_files, file_key, season, episode, premiered, extensions):
		try:
			from modules.torrent_subtitles import pick_torrent_subtitles
			video_id = int(file_key.split(',')[1])
			video = next((i for i in torrent_files if i.get('id') == video_id), {})
			video_path = video.get('name') or video.get('short_name') or ''
			video_count = len([i for i in torrent_files if (i.get('short_name') or '').lower().endswith(tuple(extensions))])
			episode_match = (lambda path: seas_ep_filter(season, episode, path.replace('/', '.'), premiered=premiered)) if season else None
			picked = pick_torrent_subtitles(torrent_files, video_path, episode_match, video_count)
			links = []
			for subtitle in picked:
				url = self.unrestrict_link('%d,%d' % (torrent_id, subtitle['id']))
				if url: links.append(dict(subtitle, url=url))
			if picked:
				logger('Fen Light Patched', 'TorBox resolve found subtitles in torrent | torrent_id=%s | subtitles=%s | links=%s | first=%s' % (
					torrent_id, len(picked), len(links), self._log_safe(picked[0]['path'])))
			return links
		except Exception as e:
			logger('Fen Light Patched', 'TorBox torrent subtitles skipped | torrent_id=%s | error=%s' % (torrent_id, self._log_safe(repr(e))))
			return []

	def display_magnet_pack(self, magnet_url, info_hash, download=False):
		from modules.source_utils import supported_video_extensions
		try:
			torrent_id = None
			extensions = supported_video_extensions()
			torrent = self.add_magnet(magnet_url)
			if not torrent['success']: return None
			torrent_id = torrent['data']['torrent_id']
			torrent_files = self.torrent_info(torrent_id)
			torrent_files = [{'link': '%d,%d' % (torrent_id, item['id']), 'filename': item['short_name'], 'size': item['size']} \
							for item in torrent_files['data']['files'] if item['short_name'].lower().endswith(tuple(extensions))]
			if download:
				logger('Fen Light Patched', 'TorBox pack download keeping transfer alive | torrent_id=%s | files=%s' % (torrent_id, len(torrent_files)))
			else:
				Thread(target=self.delete_torrent, args=(torrent_id,)).start()
			return torrent_files or None
		except Exception:
			if torrent_id: self.delete_torrent(torrent_id)
			return None

	def _m2ts_check(self, folder_items):
		for item in folder_items:
			if item['filename'].endswith('.m2ts'): return True
		return False

	def auth(self):
		api_key = kodi_dialog().input('TorBox API Key:')
		if not api_key: return
		try:
			self.token = api_key
			r = self.account_info()
			customer = r['data']['customer']
			set_setting('tb.token', api_key)
			set_setting('tb.enabled', 'true')
			message = 'Success'
		except: message = 'An Error Occurred'
		ok_dialog(text=message)

	def revoke(self):
		if not confirm_dialog(): return
		set_setting('tb.token', 'empty_setting')
		set_setting('tb.enabled', 'false')
		notification('TorBox Authorization Reset', 3000)

	def clear_cache(self, clear_hashes=True):
		try:
			from caches.debrid_cache import debrid_cache
			from caches.base_cache import connect_database
			dbcon = connect_database('maincache_db')
			# USER CLOUD
			try:
				dbcon.execute("""DELETE FROM maincache WHERE id=?""", ('tb_user_cloud',))
				dbcon.execute("""DELETE FROM maincache WHERE id LIKE ?""", ('tb_user_cloud%',))
				dbcon.execute("""DELETE FROM maincache WHERE id LIKE ?""", ('tb_search_usenet_%',))
				user_cloud_success = True
			except: user_cloud_success = False
			# HASH CACHED STATUS
			if clear_hashes:
				try:
					debrid_cache.clear_debrid_results('tb')
					hash_cache_status_success = True
				except: hash_cache_status_success = False
			else: hash_cache_status_success = True
		except: return False
		if False in (user_cloud_success, hash_cache_status_success): return False
		return True
