import sys
from threading import Thread
from time import time
from apis.torbox_api import TorBoxAPI, cloud_item_is_playable
from modules import kodi_utils
from modules.source_utils import supported_video_extensions
from modules.utils import clean_file_name, normalize

show_busy_dialog, hide_busy_dialog, show_text, execute_builtin, logger = kodi_utils.show_busy_dialog, kodi_utils.hide_busy_dialog, kodi_utils.show_text, kodi_utils.execute_builtin, kodi_utils.logger
build_url, make_listitem, confirm_dialog, notification = kodi_utils.build_url, kodi_utils.make_listitem, kodi_utils.confirm_dialog, kodi_utils.notification
add_context_menu_items, set_resolved_url = kodi_utils.add_context_menu_items, kodi_utils.set_resolved_url
add_items, set_content, end_directory, set_view_mode = kodi_utils.add_items, kodi_utils.set_content, kodi_utils.end_directory, kodi_utils.set_view_mode
default_tb_icon, fanart = kodi_utils.get_icon('torbox'), kodi_utils.get_addon_fanart()
extensions = supported_video_extensions()
TorBox = TorBoxAPI()

def _safe_cloud_data(result):
	if not isinstance(result, dict): return []
	data = result.get('data') or []
	return data if isinstance(data, list) else []

def _finished_cloud_items(items, media_type):
	return [{**i, 'media_type': media_type} for i in items if cloud_item_is_playable(i)]

def tb_cloud(fresh=False):
	def _builder():
		for item in folders:
			try:
				cm = []
				cm_append = cm.append
				display = '[I]%s [/I]' % clean_file_name(normalize(item['name'])).upper()
				url_params = {'mode': 'torbox.browse_tb_cloud', 'folder_id': item['id'], 'media_type': item['media_type']}
				if str(fresh).lower() == 'true': url_params['fresh'] = 'true'
				delete_params = {'mode': 'torbox.delete', 'folder_id': item['id'], 'media_type': item['media_type']}
				cm_append(('[B]Delete Folder[/B]', 'RunPlugin(%s)' % build_url(delete_params)))
				url = build_url(url_params)
				listitem = make_listitem()
				listitem.setLabel(display)
				add_context_menu_items(listitem, cm)
				listitem.setArt({'icon': default_tb_icon, 'poster': default_tb_icon, 'thumb': default_tb_icon, 'fanart': fanart, 'banner': default_tb_icon})
				yield (url, listitem, True)
			except: pass
	if str(fresh).lower() == 'true':
		TorBox.clear_user_cloud_cache()
	def _fetch_bucket(media_type, cloud_function):
		start = time()
		try:
			items = _finished_cloud_items(_safe_cloud_data(cloud_function()), media_type)
			results[media_type] = items
			logger('Fen Light Patched', 'TorBox Cloud bucket loaded | type=%s | items=%s | seconds=%.2f' % (media_type, len(items), time() - start))
		except Exception as e:
			results[media_type] = []
			logger('Fen Light Patched', 'TorBox Cloud bucket failed | type=%s | seconds=%.2f | error=%s' % (media_type, time() - start, str(e)))
	results = {'torrent': [], 'usenet': [], 'webdl': []}
	start = time()
	threads = [
		Thread(target=_fetch_bucket, args=('torrent', TorBox.user_cloud)),
		Thread(target=_fetch_bucket, args=('usenet', TorBox.user_cloud_usenet)),
		Thread(target=_fetch_bucket, args=('webdl', TorBox.user_cloud_webdl))
	]
	for thread in threads: thread.start()
	for thread in threads: thread.join()
	folders = results['torrent'] + results['usenet'] + results['webdl']
	logger('Fen Light Patched', 'TorBox Cloud list loaded | total_items=%s | seconds=%.2f' % (len(folders), time() - start))

	folders.sort(key=lambda k: k.get('updated_at', ''), reverse=True)
	handle = int(sys.argv[1])
	add_items(handle, list(_builder()))
	set_content(handle, 'files')
	end_directory(handle, False)
	set_view_mode('view.premium')

def _cloud_resume_labels(folder_id):
	# Kodi owns playback and resume. Only read bookmarks for this Cloud Storage listing.
	try:
		import sqlite3
		from contextlib import closing
		from pathlib import Path
		from xbmc import getLocalizedString
		# A newer, unused Kodi database may still be present after a downgrade.
		version = {19: 119, 20: 121, 21: 131}.get(kodi_utils.kodi_version())
		if version: path = kodi_utils.translate_path('special://profile/Database/MyVideos%d.db' % version)
		else: path = kodi_utils.get_video_database_path()
		prefix = build_url({'mode': 'torbox.resolve_tb', 'play': 'true', 'url': '%d,' % int(folder_id)})
		query = ('SELECT f.strFilename, b.timeInSeconds, b.totalTimeInSeconds FROM bookmark b '
				'JOIN files f ON f.idFile = b.idFile WHERE b.type = 1 AND instr(f.strFilename, ?) = 1')
		with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=0.1)) as db:
			rows = db.execute(query, (prefix,)).fetchall()
		labels = {}
		template = getLocalizedString(12022) or 'Resume from {0:s}'
		for url, position, duration in rows:
			if not isinstance(position, (int, float)) or not isinstance(duration, (int, float)): continue
			if not 0 < position < duration: continue
			hours, remainder = divmod(int(position), 3600)
			stamp = '%02d:%02d:%02d' % (hours, remainder // 60, remainder % 60)
			labels[url] = template.format(stamp)
		return labels
	except Exception as exc:
		logger('Fen Light Patched', 'TorBox Cloud resume labels unavailable | error=%s' % type(exc).__name__)
		return {}

def _cloud_thumbnail(folder_id, file_id, media_type, fetch=False, retry=False):
	import os
	from hashlib import sha256
	from pathlib import Path
	from tempfile import NamedTemporaryFile
	try:
		if not TorBox.token or TorBox.token == 'empty_setting': return
		key = '%s:%s:%d:%d' % (TorBox.token, media_type, int(folder_id), int(file_id))
		cache = Path(kodi_utils.translate_path('special://temp/fenlight_tb_thumbnails'))
		if not cache.is_absolute(): return
		path = cache / (sha256(key.encode()).hexdigest() + '.png')
		if path.is_file():
			if path.stat().st_size: return str(path)
			if not retry and time() - path.stat().st_mtime < 900: return
		if not fetch: return
		cache.mkdir(parents=True, exist_ok=True)
		try: image = TorBox.cloud_thumbnail(folder_id, file_id, media_type)
		except Exception as exc:
			logger('Fen Light Patched', 'TorBox thumbnail unavailable | error=%s' % type(exc).__name__)
			image = None
		# An empty cache entry suppresses repeated automatic retries on unsupported files.
		tmp = NamedTemporaryFile(dir=str(cache), delete=False)
		try:
			with tmp: tmp.write(image or b'')
			os.replace(tmp.name, str(path))
		finally:
			if os.path.exists(tmp.name): os.unlink(tmp.name)
		for expired in sorted(cache.glob('*.png'), key=lambda p: p.stat().st_mtime)[:-128]:
			try: expired.unlink()
			except OSError: pass
		if image: return str(path)
	except Exception as exc:
		logger('Fen Light Patched', 'TorBox thumbnail cache unavailable | error=%s' % type(exc).__name__)

def _cloud_thumbnails(folder_id, media_type, video_files):
	# Bound first-open latency and avoid creating stream sessions for an entire season.
	thumbs = {}
	video_files = [item for item in video_files if item.get('id') is not None]
	def _load(item):
		thumbs[item['id']] = _cloud_thumbnail(folder_id, item['id'], media_type, fetch=True)
	threads = [Thread(target=_load, args=(item,)) for item in video_files[:2]]
	for thread in threads: thread.start()
	for item in video_files[2:]:
		thumbs[item['id']] = _cloud_thumbnail(folder_id, item['id'], media_type)
	for thread in threads: thread.join()
	return thumbs

def show_cloud_thumbnail(folder_id, file_id, media_type):
	from modules.localization import ui_language
	show_busy_dialog()
	try: path = _cloud_thumbnail(folder_id, file_id, media_type, fetch=True, retry=True)
	finally: hide_busy_dialog()
	if path: return execute_builtin('ShowPicture("%s")' % path)
	notification('Geen miniatuur beschikbaar' if ui_language() == 'nl' else 'Thumbnail unavailable')

def browse_tb_cloud(folder_id, media_type, fresh=False):
	from modules.localization import ui_language
	view_label = 'Miniatuur bekijken' if ui_language() == 'nl' else 'View Thumbnail'
	def _builder():
		for item in video_files:
			try:
				cm = []
				name = clean_file_name(item['short_name']).upper()
				size = float(int(item['size']))/1073741824
				url_link = '%d,%d' % (int(folder_id), item['id'])
				url_params = {'mode': 'torbox.resolve_tb', 'play': 'true', 'url': url_link, 'media_type': item['media_type']}
				down_file_params = {'mode': 'downloader.runner', 'name': name, 'url': url_link, 'media_type': item['media_type'], 'action': 'cloud.torbox', 'image': default_tb_icon}
				cm.append(('[B]Download File[/B]','RunPlugin(%s)' % build_url(down_file_params)))
				thumb_params = {'mode': 'torbox.show_cloud_thumbnail', 'folder_id': folder_id, 'file_id': item['id'], 'media_type': media_type}
				cm.append(('[B]%s[/B]' % view_label, 'RunPlugin(%s)' % build_url(thumb_params)))
				url = build_url(url_params)
				resume = resume_labels.get(url)
				display = '[B]VIDEO[/B] | %.2f GB | %s[I]%s [/I]' % (size, (resume + ' | ') if resume else '', name)
				listitem = make_listitem()
				listitem.setLabel(display)
				listitem.setProperty('IsPlayable', 'true')
				add_context_menu_items(listitem, cm)
				thumb = thumbs.get(item['id'])
				art = {'icon': default_tb_icon, 'poster': default_tb_icon, 'thumb': default_tb_icon, 'fanart': fanart, 'banner': default_tb_icon}
				if thumb: art.update({'thumb': thumb, 'landscape': thumb, 'fanart': thumb})
				listitem.setArt(art)
				info_tag = listitem.getVideoInfoTag()
				info_tag.setMediaType('video')
				info_tag.setTitle(name)
				info_tag.setPlot(' ')
				info_tag.setFilenameAndPath(url)
				yield (url, listitem, False)
			except: pass
	start = time()
	if str(fresh).lower() == 'true':
		TorBox.clear_user_cloud_cache()
	if media_type == 'torrent': files = TorBox.user_cloud_info(folder_id)
	elif media_type == 'usenet': files = TorBox.user_cloud_info_usenet(folder_id)
	else: files = TorBox.user_cloud_info_webdl(folder_id)
	try: cloud_files = files.get('data', {}).get('files', [])
	except: cloud_files = []
	video_files = [{**i, 'media_type': media_type} for i in cloud_files if i.get('short_name', '').lower().endswith(tuple(extensions))]
	logger('Fen Light Patched', 'TorBox Cloud folder loaded | type=%s | folder_id=%s | files=%s | videos=%s | seconds=%.2f' % (
		media_type, folder_id, len(cloud_files), len(video_files), time() - start))
	thumbs = _cloud_thumbnails(folder_id, media_type, video_files)
	resume_labels = _cloud_resume_labels(folder_id) if video_files else {}
	handle = int(sys.argv[1])
	add_items(handle, list(_builder()))
	set_content(handle, 'files')
	end_directory(handle, False)
	set_view_mode('view.premium')

def tb_delete(folder_id, media_type):
	if not confirm_dialog(): return
	if media_type == 'torrent': result = TorBox.delete_torrent(folder_id)
	elif media_type == 'usenet': result = TorBox.delete_usenet(folder_id)
	else: result = TorBox.delete_webdl(folder_id)
	if not result['success']: return notification('Error')
	TorBox.clear_cache()
	execute_builtin('Container.Refresh')

def resolve_tb(params):
	file_id, media_type = params['url'], params['media_type']
	if media_type == 'torrent': resolved_link = TorBox.unrestrict_link(file_id)
	elif media_type == 'usenet': resolved_link = TorBox.unrestrict_usenet(file_id)
	else: resolved_link = TorBox.unrestrict_webdl(file_id)
	if params.get('play', 'false') != 'true': return resolved_link
	try:
		listitem = make_listitem()
		listitem.setPath(resolved_link)
		listitem.setContentLookup(False)
		listitem.setProperty('IsPlayable', 'true')
		info_tag = listitem.getVideoInfoTag()
		info_tag.setMediaType('video')
		info_tag.setFilenameAndPath(build_url({'mode': 'torbox.resolve_tb', 'play': 'true', 'url': file_id, 'media_type': media_type}))
		return set_resolved_url(listitem)
	except:
		from modules.player import FenLightPlayer
		return FenLightPlayer().run(resolved_link, 'video')

def tb_account_info():
	try:
		show_busy_dialog()
		plans = {0: 'Free plan', 1: 'Essential plan', 2: 'Pro plan', 3: 'Standard plan'}
		account_info = TorBox.account_info()
		account_info = account_info['data']
		body = []
		append = body.append
		append('[B]Email[/B]: %s' % account_info['email'])
		append('[B]customer[/B]: %s' % account_info['customer'])
		append('[B]Plan[/B]: %s' % plans[account_info['plan']])
		append('[B]Expires[/B]: %s' % account_info['premium_expires_at'])
		append('[B]Downloaded[/B]: {:,}'.format(account_info['total_downloaded']))
		hide_busy_dialog()
		return show_text('TorBox'.upper(), '\n\n'.join(body), font_size='large')
	except: hide_busy_dialog()
