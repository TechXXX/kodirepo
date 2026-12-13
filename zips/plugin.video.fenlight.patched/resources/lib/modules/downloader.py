# -*- coding: utf-8 -*-
import os
import sys
import ssl
import json
from contextlib import closing
from threading import Lock, Thread
from http.client import HTTPException
from urllib.request import Request, urlopen
from urllib.parse import parse_qsl, urlparse, unquote
from modules import kodi_utils
from modules.sources import Sources
from modules.settings import download_directory
from modules.source_utils import clean_title
from modules.utils import clean_file_name, safe_string, remove_accents, normalize
logger = kodi_utils.logger

video_extensions, image_extensions, get_icon, kodi_dialog = kodi_utils.video_extensions, kodi_utils.image_extensions, kodi_utils.get_icon, kodi_utils.kodi_dialog
add_items, set_sort_method, set_content, end_directory = kodi_utils.add_items, kodi_utils.set_sort_method, kodi_utils.set_content, kodi_utils.end_directory
show_busy_dialog, hide_busy_dialog, make_directory, open_file = kodi_utils.show_busy_dialog, kodi_utils.hide_busy_dialog, kodi_utils.make_directory, kodi_utils.open_file
notification = kodi_utils.notification
confirm_dialog, ok_dialog, build_url, get_visibility = kodi_utils.confirm_dialog, kodi_utils.ok_dialog, kodi_utils.build_url, kodi_utils.get_visibility
set_category, poster_empty, select_dialog = kodi_utils.set_category, kodi_utils.empty_poster, kodi_utils.select_dialog
get_property, set_property, clear_property = kodi_utils.get_property, kodi_utils.set_property, kodi_utils.clear_property
set_view_mode, make_listitem, list_dirs = kodi_utils.set_view_mode, kodi_utils.make_listitem, kodi_utils.list_dirs
fanart = kodi_utils.get_addon_fanart()
sources = Sources()
ctx = ssl.SSLContext(ssl.PROTOCOL_SSLv23)
icons = {'Real-Debrid': 'realdebrid', 'Premiumize.me': 'premiumize', 'AllDebrid': 'alldebrid', 'Offcloud': 'offcloud', 'EasyDebrid': 'easydebrid', 'Torbox': 'torbox', 'TorBox': 'torbox'}
levels =['../../../..', '../../..', '../..', '..']
status_property_string = 'fenlight.download_status.%s'
percent_property_string = 'fenlight.download_percent.%s'
active_lock = Lock()  # Pack downloads share the same list in the Kodi window.

def safe_url_for_log(url):
	try:
		if not url: return 'empty'
		parsed = urlparse(url.split('|')[0])
		return '%s://%s' % (parsed.scheme, parsed.netloc)
	except: return 'unparseable'

def runner(params):
	action = params.get('action')
	if action == 'image':
		for item in ('thumb_url', 'image_url'):
			image_params = params
			image_params['url'] = params.pop(item)
			image_params['media_type'] = item
			Downloader(image_params).run()
	elif action == 'meta.pack':
		from modules.source_utils import find_season_in_release_title
		provider = params['provider']
		try:
			debrid_files, debrid_function = sources.debridPacks(provider, params['name'], params['magnet_url'], params['info_hash'], download=True)
			pack_choices = [dict(params, **{'pack_files':item}) for item in debrid_files]
			icon = icons[provider]
		except: return notification('No URL found for Download. Pick another Source.')
		default_icon = get_icon(icon)
		chosen_list = select_pack_item(pack_choices, default_icon)
		if not chosen_list: return
		show_package = json.loads(params['source']).get('package') == 'show'
		meta  = json.loads(chosen_list[0].get('meta'))
		image = meta.get('poster') or poster_empty
		default_name = '%s (%s)' % (clean_file_name(get_title(meta)), get_year(meta))
		default_foldername = kodi_dialog().input('Title', defaultt=default_name)
		if not default_foldername: return notification('Cancelled')
		multi_downloads = []
		multi_downloads_append = multi_downloads.append
		for item in chosen_list:
			if show_package:
				season = find_season_in_release_title(item['pack_files']['filename'])
				if season:
					meta['season'] = season
					item['meta'] = json.dumps(meta)
					item['default_foldername'] = default_foldername
			# The queued and active entries must use the same key for cancellation.
			name = safe_string(remove_accents(file_stem(item['pack_files']['filename'])))
			multi_downloads_append((Thread(target=Downloader(item).run), name))
		download_threads_manager(multi_downloads, image)
	else: Downloader(params).run()

def download_threads_manager(multi_downloads, image):
	notification('Multi File Pack Download Started...', 3500, image)
	monitor = kodi_utils.xbmc_monitor()
	pending = list(multi_downloads)
	try:
		while pending and not monitor.abortRequested():
			for item in pending[:]:
				key = status_property_string % item[1]
				if get_property(key) == 'cancelled':
					clear_property(key)
					pending.remove(item)
			while pending and sum(t.is_alive() for t, _ in multi_downloads) < 2:
				thread, _ = pending.pop(0)
				thread.start()
			set_property('fenlight.active_queued_downloads', json.dumps([name for _, name in pending]))
			if pending: monitor.waitForAbort(0.5)
	finally: clear_property('fenlight.active_queued_downloads')

def select_pack_item(pack_choices, icon):
	list_items = [{'line1': '%.2f GB | %s' % (float(item['pack_files']['size'])/1073741824, clean_file_name(item['pack_files']['filename']).upper()), 'icon': icon} \
				for item in pack_choices]
	heading = 'Choose Files to Download - %s' % clean_file_name(json.loads(pack_choices[0].get('source')).get('name'))
	kwargs = {'items': json.dumps(list_items), 'heading': heading, 'enumerate': 'true', 'multi_choice': 'true'}
	return select_dialog(pack_choices, **kwargs)

def get_title(meta):
	title = meta.get('custom_title', None) or meta.get('english_title') or meta.get('title')	
	return title

def get_year(meta):
	return meta.get('custom_year', None) or meta.get('year')

def file_stem(path):
	return os.path.splitext(path)[0].split('/')[-1]

def write_chunk(f, data):
	written = f.write(data)
	if written is False or (type(written) is int and written != len(data)):
		raise IOError('incomplete file write')

def get_season(meta):
		season = meta.get('custom_season', None) or meta.get('season')
		return int(season) if season else None

class Downloader:
	def __init__(self, params):
		self.params = params
		self.params_get = self.params.get

	def run(self):
		self.torbox_download_id = None
		self.resp = None
		try: return self._run()
		finally:
			self.close_response()
			self.cleanup_torbox_download()

	def close_response(self):
		if self.resp is not None:
			try: self.resp.close()
			except Exception: pass
			self.resp = None

	def cleanup_torbox_download(self):
		transfer_id = self.torbox_download_id
		if not transfer_id: return
		try:
			from apis.torbox_api import TorBoxAPI
			TorBoxAPI().cleanup_temporary_transfer("torrent", transfer_id)
		except Exception as exc:
			logger("Fen Light Patched", "TorBox download cleanup failed | id=%s | error=%s" % (transfer_id, str(exc)))

	def _run(self):
		self.download_prep()
		if not self.action == 'meta.pack': show_busy_dialog()
		self.get_url_and_headers()
		if self.url in (None, 'None', ''): return self.return_notification(_notification='No URL found for Download. Pick another Source')
		self.get_filename()
		self.get_extension()
		if not self.download_check():
			if self.media_type == 'thumb_url': return
			return self.return_notification(_ok_dialog='Failed')
		if not self.confirm_download(): return self.return_notification(_notification='Cancelled')
		self.get_download_folder()
		if not self.get_destination_folder(): return self.return_notification(_notification='Cancelled')
		self.download_runner()

	def download_prep(self):
		if 'meta' in self.params:
			self.meta = json.loads(self.params_get('meta'))
			self.meta_get = self.meta.get
			self.media_type = self.meta_get('media_type')
			self.title = clean_file_name(get_title(self.meta))
			self.year = get_year(self.meta)
			self.season = get_season(self.meta)
			self.image = self.meta_get('poster') or poster_empty
			self.name = self.params_get('name')
		else:
			self.meta, self.year, self.season = None, None, None
			self.name = self.params_get('name')
			self.media_type = self.params_get('media_type')
			self.title = clean_file_name(self.params_get('name'))
			self.image = self.params_get('image')
		self.provider = self.params_get('provider')
		self.action = self.params_get('action')
		self.source = self.params_get('source')
		self.source_provider = ''
		self.final_name = None

	def download_runner(self):
		self.final_destination = os.path.join(self.final_destination, self.final_name + self.extension)
		if self.action == 'image': return self.start_download()
		with active_lock:
			active = self.get_active_downloads()
			if self.final_name in active: return notification('Download already active')
			self.set_percent_property(0)
			set_property('fenlight.active_downloads', json.dumps(active + [self.final_name]))
		try: return self.start_download()
		finally:
			with active_lock:
				clear_property(status_property_string % self.final_name)
				clear_property(percent_property_string % self.final_name)
				active = [name for name in self.get_active_downloads() if name != self.final_name]
				if active: set_property('fenlight.active_downloads', json.dumps(active))
				else: self.clear_active_downloads()

	def get_active_downloads(self):
		return json.loads(get_property('fenlight.active_downloads') or '[]')

	def clear_active_downloads(self):
		clear_property('fenlight.active_downloads')

	def set_percent_property(self, percent):
		set_property(percent_property_string % self.final_name, str(percent))

	def check_status(self):
		status = get_property(status_property_string % self.final_name)
		if status in ('unpaused', 'cancelled'): clear_property(status_property_string % self.final_name)
		return status

	def get_url_and_headers(self):
		url = self.params_get('url')
		if url in (None, 'None', ''):
			if self.action == 'meta.single':
				try:
					source = json.loads(self.source)
					source_providers = (source.get('cache_provider'), source.get('debrid'), source.get('provider'), source.get('scrape_provider'))
					self.source_provider = ','.join([str(i) for i in source_providers if i])
					if source.get('scrape_provider', '') == 'easynews': source['url_dl'] = source['down_url']
					url = sources.resolve_sources(source, meta=self.meta, download=True)
					self.torbox_download_id = source.get("_torbox_download_id")
					if url and any(str(i).lower() in ('torbox', 'tb_cloud') for i in source_providers if i):
						from apis.torbox_api import TorBoxAPI
						url = TorBoxAPI().add_headers_to_url(url)
				except Exception as e:
					logger('Fen Light Patched', 'Download resolve failed | action=%s | provider=%s | media=%s | error=%s' % (
						self.action, self.provider, self.media_type, str(e)))
			elif self.action == 'meta.pack':
				if self.provider == 'Real-Debrid':
					from apis.real_debrid_api import RealDebridAPI as debrid_function
				elif self.provider == 'Premiumize.me':
					from apis.premiumize_api import PremiumizeAPI as debrid_function
				elif self.provider == 'AllDebrid':
					from apis.alldebrid_api import AllDebridAPI as debrid_function
				elif self.provider == 'TorBox':
					from apis.torbox_api import TorBoxAPI as debrid_function
				url = self.params_get('pack_files')['link']
				if self.provider in ('Real-Debrid', 'AllDebrid'):
					url = debrid_function().unrestrict_link(url)
				elif self.provider == 'Premiumize.me':
					url = debrid_function().add_headers_to_url(url)
				elif self.provider == 'TorBox':
					url = debrid_function().unrestrict_link(url)
					url = debrid_function().add_headers_to_url(url)
		else:
			if self.action.startswith('cloud'):
				if '_direct' in self.action:
					url = self.params_get('url')
				elif 'realdebrid' in self.action:
					from indexers.real_debrid import resolve_rd
					url = resolve_rd(self.params)
				elif 'alldebrid' in self.action:
					from indexers.alldebrid import resolve_ad
					url = resolve_ad(self.params)
				elif 'premiumize' in self.action:
					from apis.premiumize_api import PremiumizeAPI
					url = PremiumizeAPI().add_headers_to_url(url)
				elif 'torbox' in self.action:
					from apis.torbox_api import TorBoxAPI
					from indexers.torbox import resolve_tb
					url = resolve_tb(self.params)
					url = TorBoxAPI().add_headers_to_url(url)
				elif 'easynews' in self.action:
					from indexers.easynews import resolve_easynews
					url = resolve_easynews(self.params)
		try: headers = dict(parse_qsl(url.rsplit('|', 1)[1]))
		except: headers = dict('')
		try: url = url.split('|')[0]
		except: pass
		self.url = url
		self.headers = headers
		logger('Fen Light Patched', 'Download resolved URL | action=%s | provider=%s | source_provider=%s | media=%s | host=%s | headers=%s' % (
			self.action, self.provider, self.source_provider, self.media_type, safe_url_for_log(self.url), sorted(self.headers.keys())))

	def get_download_folder(self):
		self.down_folder = download_directory(self.media_type)
		if self.media_type == 'thumb_url': self.down_folder = os.path.join(self.down_folder, '.thumbs')
		for level in levels:
			try: make_directory(os.path.abspath(os.path.join(self.down_folder, level)))
			except: pass

	def get_destination_folder(self):
		if self.action == 'image':
			self.final_destination = self.down_folder
		elif self.action in ('meta.single', 'meta.pack'):
			default_name = '%s (%s)' % (self.title, self.year)
			if self.action == 'meta.single': folder_rootname = kodi_dialog().input('Title', defaultt=default_name)
			else: folder_rootname = self.params_get('default_foldername', default_name)
			if not folder_rootname: return False
			folder_rootname = folder_rootname.translate({ord(c): None for c in r':*?"<>|'}).strip(' .')  # '?' etc. are refused as folder names on Windows/Android shares
			if not folder_rootname: return False
			if self.media_type == 'episode':
				inter = os.path.join(self.down_folder, folder_rootname)
				make_directory(inter)
				self.final_destination = os.path.join(inter, 'Season %02d' %  int(self.season))
			else: self.final_destination = os.path.join(self.down_folder, folder_rootname)
		else: self.final_destination = self.down_folder
		make_directory(self.final_destination)
		return True

	def get_filename(self):
		if self.final_name: final_name = self.final_name
		elif self.action == 'meta.pack':
			name = self.params_get('pack_files')['filename']
			final_name = file_stem(name)
		elif self.action == 'image':
			final_name = self.title
		else:
			name_url = unquote(self.url)
			file_name = clean_title(name_url.split('/')[-1])
			if clean_title(self.title).lower() in file_name.lower():
				final_name = file_stem(unquote(urlparse(self.url).path))
			elif self.name:
				base, ext = os.path.splitext(self.name)
				if ext[1:].lower() not in video_extensions: base = self.name  # keep dotted release titles whole
				final_name = base.translate({ord(c): None for c in r'\/:*?"<>|'}).strip('.')
			else:
				final_name = file_stem(unquote(urlparse(self.url).path))
		self.final_name = safe_string(remove_accents(final_name))

	def get_extension(self):
		if self.action == 'archive':
			ext = 'zip'
		elif self.action == 'image':
			ext = os.path.splitext(urlparse(self.url).path)[1][1:]
			if not ext in image_extensions: ext = 'jpg'
		else:
			ext = os.path.splitext(urlparse(self.url).path)[1][1:]
			if not ext in video_extensions:
				real = self.params_get('pack_files', {}).get('filename', '') if self.action == 'meta.pack' else (self.name or '')
				name_ext = os.path.splitext(real)[1][1:].lower()
				ext = name_ext if name_ext in video_extensions else 'mp4'
		ext = '.%s' % ext
		self.extension = ext

	def download_check(self):
		self.resp = self.get_response()
		if not self.resp:
			logger('Fen Light Patched', 'Download check failed | reason=no_response | action=%s | provider=%s | url=%s' % (
				self.action, self.provider, safe_url_for_log(self.url)))
			return False
		if self.resp.status != 200 or self.resp.headers.get('Content-Range') or self.resp.headers.get('Content-Encoding', 'identity').lower() != 'identity':
			logger('Fen Light Patched', 'Download rejected: expected a complete response, received HTTP %s' % self.resp.status)
			return False
		etag = self.resp.headers.get('ETag', '')
		self.validator = 'ETag' if etag and not etag.startswith('W/') else 'Last-Modified'
		self.if_range = self.resp.headers.get(self.validator)
		try: self.content = int(self.resp.headers['Content-Length'])
		except: self.content = 0
		try: self.resumable = 'bytes' in self.resp.headers['Accept-Ranges'].lower()
		except: self.resumable = False
		if self.content < 1:
			logger('Fen Light Patched', 'Download check failed | reason=no_content_length | action=%s | provider=%s | url=%s | status=%s | content_type=%s | transfer_encoding=%s | accept_ranges=%s' % (
				self.action, self.provider, safe_url_for_log(self.url), getattr(self.resp, 'status', 'unknown'),
				self.resp.headers.get('Content-Type'), self.resp.headers.get('Transfer-Encoding'), self.resp.headers.get('Accept-Ranges')))
			return False
		self.size = 1024 * 1024
		self.mb = self.content / (1024 * 1024)
		if self.content < self.size: self.size = self.content
		hide_busy_dialog()
		return True

	def start_download(self):
		# Keep the old file intact until a complete, closed sibling can replace it.
		temp = os.path.join(os.path.dirname(self.final_destination), 'fenlight-%s.part' % os.urandom(12).hex())
		status = 'failed'
		self.monitor = kodi_utils.xbmc_monitor()
		try:
			with closing(open_file(temp, 'w')) as f:
				complete = self.download_loop(f)
			if complete:
				with closing(open_file(temp)) as f:
					if f.size() != self.content: raise IOError('saved size differs from Content-Length')
			if not complete or self.cancelled():
				status = 'cancelled'
			else:
				if '://' in self.final_destination:
					if not kodi_utils.rename(temp, self.final_destination):
						raise IOError('could not rename temporary download')
				else:
					os.replace(temp, self.final_destination)
				status = 'success'
		except Exception as exc:
			logger('Fen Light Patched', 'Download failed | action=%s | provider=%s | error=%s' % (self.action, self.provider, exc))
		finally:
			if status != 'success':
				try:
					if kodi_utils.path_exists(temp) and not kodi_utils.delete(temp):
						logger('Fen Light Patched', 'Could not remove temporary download')
				except Exception as exc: logger('Fen Light Patched', 'Download cleanup failed: %s' % exc)
		if self.action != 'image':
			logger('Fen Light Patched', 'Download finished | status=%s | action=%s | provider=%s | expected_bytes=%s' % (
				status, self.action, self.provider, self.content))
		return self.finish_download(status)

	def cancelled(self):
		while not self.monitor.abortRequested():
			if self.action == 'image': return False
			status = self.check_status()
			if status != 'paused': return status == 'cancelled'
			self.monitor.waitForAbort(0.25)
		return True

	def download_loop(self, f):
		written, retries, last_percent = 0, 0, 0
		while written < self.content:
			if self.cancelled(): return False
			try: chunk = self.resp.read(min(self.size, self.content - written))
			except (OSError, HTTPException): chunk = None
			if not chunk:
				self.close_response()
				if written and not self.resumable: raise IOError('short download, server cannot resume')
				while self.resp is None:
					if retries >= 3: raise IOError('incomplete download after 3 retries')
					retries += 1
					if self.monitor.waitForAbort(retries) or self.cancelled(): return False
					self.resp = self.get_response(written)
				self.validate_resume(written)
				logger('Fen Light Patched', 'Download retry accepted | offset=%d | attempt=%d' % (written, retries))
				continue
			write_chunk(f, chunk)
			written += len(chunk)
			if self.action != 'image':
				percent = min(99, written * 100 // self.content)
				if percent != last_percent:
					self.set_percent_property(percent)
					last_percent = percent
		return True

	def validate_resume(self, offset):
		headers = self.resp.headers
		if headers.get('Content-Encoding', 'identity').lower() != 'identity':
			raise IOError('unexpected content encoding on retry')
		if self.if_range and headers.get(self.validator, self.if_range) != self.if_range:
			raise IOError('download changed during retry')
		if not offset:
			if self.resp.status != 200 or headers.get('Content-Range') or int(headers.get('Content-Length', 0)) != self.content:
				raise IOError('invalid download restart')
			return
		expected = 'bytes %d-%d/%d' % (offset, self.content - 1, self.content)
		if self.resp.status != 206 or headers.get('Content-Range', '').strip().lower() != expected:
			raise IOError('server did not confirm the requested byte range')
		if 'Content-Length' in headers and int(headers['Content-Length']) != self.content - offset:
			raise IOError('incorrect resumed response length')

	def get_response(self, size=0):
		try:
			headers = {k: v for k, v in self.headers.items() if k.lower() not in ('range', 'if-range', 'accept-encoding')}
			headers['Accept-Encoding'] = 'identity'
			if size:
				headers['Range'] = 'bytes=%d-' % size
				if self.if_range: headers['If-Range'] = self.if_range
			req = Request(self.url, headers=headers)
			return urlopen(req, context=ctx, timeout=30)
		except Exception as exc:
			logger('Fen Light Patched', 'Download HTTP open failed | action=%s | provider=%s | url=%s | error=%s' % (
				self.action, self.provider, safe_url_for_log(self.url), type(exc).__name__))
			return None

	def finish_download(self, status):
		if self.action == 'image':
			if self.media_type == 'image_url': return notification(status.upper(), 2500, self.final_destination)
			else: return
		if not get_visibility('Window.IsActive(fullscreenvideo)'):
			notification('[B]%s[/B] %s' % (status.upper(), self.final_name.replace('.', ' ').replace('_', ' ')), 2500, self.image)

	def confirm_download(self):
		return True if self.action in ('image', 'meta.pack') else confirm_dialog(heading=self.final_name, text='Complete file is [B]%dMB[/B][CR]Continue with download?' % self.mb)

	def return_notification(self, _notification=None, _ok_dialog=None):
		hide_busy_dialog()
		if _notification: notification(_notification, 2500)
		elif _ok_dialog: ok_dialog(text=_ok_dialog)
		else: return

def viewer(params):
	def _process():
		for info in results:
			try:
				path = info[0]
				if not info[1] and path.startswith('fenlight-') and path.endswith('.part'): continue
				url = os.path.join(folder_path, path)
				listitem = make_listitem()
				listitem.setLabel(clean_file_name(normalize(path)))
				listitem.setArt({'fanart': fanart})
				info_tag = listitem.getVideoInfoTag()
				info_tag.setPlot(' ')
				yield (url, listitem, info[1])
			except: pass
	handle = int(sys.argv[1])
	folder_path = download_directory(params['folder_type'])
	dirs, files = list_dirs(folder_path)
	results = [(i, True) for i in dirs] + [(i, False) for i in files]
	item_list = list(_process())
	add_items(handle, item_list)
	set_sort_method(handle, 'files')
	set_content(handle, '')
	set_category(handle, params.get('name'))
	end_directory(handle)
	set_view_mode('view.main', '')

def manager(foo=None):
	from windows.base_window import open_window
	kwargs = {}
	return open_window(('windows.downloads_manager', 'DownloadsManager'), 'downloads_manager.xml', **kwargs)
