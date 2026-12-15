# -*- coding: utf-8 -*-
"""
	Fen Light Patched - direct Usenet (NNTP) streaming glue.

	The streaming engine in this package (core, stream, rar, mkv, udf, disc,
	nested) comes from luc_kodi 2.0.49 by apoyotech (GPL-3.0). This module is
	the Fen side of it, in place of luc_kodi's usenet_easynews.py:

	  * the NNTP server comes from Fen's settings (TorBox's nntp.torbox.app by
	    default), not Easynews;
	  * the service starts the engine's local HTTP server (127.0.0.1) and
	    publishes its port in Window(10000) 'fenlight.usenet.port';
	  * resolve() runs in the plugin: it fetches the NZB into the engine's folder,
	    asks the service to /prepare it and returns the local stream URL.

	Nothing is written to kodi.log that could identify an account: no NNTP
	password, no NZB URL (indexer links carry API keys), only its host.
"""

import gzip
import hashlib
import io
import json
import os
import re
import ssl
import threading
import time
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from usenet import core, RELEASED

HEADING = 'Fen Light Patched'
PORT_PROPERTY = 'fenlight.usenet.port'
DEFAULT_HOST = 'nntp.torbox.app'
DEFAULT_PORT = 563
DEFAULT_CONNECTIONS = 8     # TorBox caps an account at 10 connections; leave room for a second device
MAX_CONNECTIONS = 10
NZB_MAX_BYTES = 200 * 1024 * 1024
NZB_KEEP_SECS = 7 * 86400
UA = 'Mozilla/5.0 (Kodi; Fen Light Patched)'


# ------------------------------------------------------------- settings ----
def _setting(setting_id, fallback=''):
	from caches.settings_cache import get_setting
	value = get_setting('fenlight.%s' % setting_id, fallback)
	return '' if value in (None, 'empty_setting') else str(value)


def _log(msg):
	try:
		from modules.kodi_utils import logger
		logger(HEADING, msg)
	except Exception:
		pass


def credentials():
	return _setting('tb.nntp.user').strip(), _setting('tb.nntp.password').strip()


def enabled():
	"""Direct NNTP streaming switched on and NNTP credentials filled in."""
	if not RELEASED or _setting('tb.nntp.enabled', 'false') != 'true':
		return False
	user, password = credentials()
	return bool(user and password)


def _host_port():
	host = _setting('tb.nntp.host', DEFAULT_HOST).strip() or DEFAULT_HOST
	host = re.sub(r'^\w+://', '', host).split('/')[0].strip()
	port = DEFAULT_PORT
	m = re.match(r'^\[?([^\]]+?)\]?:(\d{2,5})$', host)
	if m:
		host, port = m.group(1), int(m.group(2))
	return host, port


def nntp_config():
	"""The engine's server config; read again for every release it prepares."""
	user, password = credentials()
	host, port = _host_port()
	try: conns = int(_setting('tb.nntp.connections', str(DEFAULT_CONNECTIONS)) or DEFAULT_CONNECTIONS)
	except ValueError: conns = DEFAULT_CONNECTIONS
	return {'host': host, 'port': port, 'user': user, 'password': password, 'ssl': port != 119, 'timeout': 20,
			'connections': max(2, min(conns, MAX_CONNECTIONS)), 'profile': _profile(), 'backups': []}


def _profile():
	"""Engine memory profile: 0 Efficient below 2 GB of RAM, else 1 Balanced."""
	try:
		import xbmc
		ram = xbmc.getInfoLabel('System.Memory(total)')
		mb = int(re.sub(r'[^0-9]', '', ram) or 0)
		if 'GB' in ram.upper(): mb *= 1024
		if mb and mb < 2048: return 0
	except Exception:
		pass
	return 1


# ------------------------------------------------------------ NZB files ----
def _profile_dir():
	try:
		from modules.kodi_utils import addon_profile
		return addon_profile()
	except Exception:
		import xbmcvfs
		return xbmcvfs.translatePath('special://profile/addon_data/plugin.video.fenlight.patched/')


def nzb_dir():
	d = os.path.join(_profile_dir(), 'usenet', 'nzb')
	if not os.path.isdir(d):
		try: os.makedirs(d)
		except OSError: pass
	return d


def nzb_key(nzb_url):
	return hashlib.md5((nzb_url or '').encode('utf-8')).hexdigest()


def _short_host(url):
	try: return urlsplit(url).hostname or '?'
	except Exception: return '?'


def _cached_nzb(key):
	path = os.path.join(nzb_dir(), '%s.nzb' % key)
	return path if os.path.exists(path) and os.path.getsize(path) > 0 else None


def _read_capped(f, limit=NZB_MAX_BYTES):
	out, n = io.BytesIO(), 0
	while True:
		b = f.read(1048576)
		if not b: break
		n += len(b)
		if n > limit: return None
		out.write(b)
	return out.getvalue()


def _indexer_for(nzb_url):
	# Your Newznab indexer (NZBGeek) when this link is one of its NZBs, else None.
	try:
		from apis.newznab_api import NewznabAPI
		indexer = NewznabAPI()
		return indexer if indexer.owns(nzb_url) else None
	except Exception:
		return None


def read_nzb(nzb_url, key=None):
	# The NZB itself (bytes), downloaded once and then read from disk.
	path = fetch_nzb(nzb_url, key)
	if not path: return None
	try:
		with gzip.open(path, 'rb') as f: return f.read()
	except OSError:
		with open(path, 'rb') as f: return f.read()


def fetch_nzb(nzb_url, key=None, timeout=20, host=None):
	"""Local path of the NZB (downloaded and stored gzipped if needed) or None.
	Same signature as luc_kodi's, which the engine calls for twin releases."""
	key = key or nzb_key(nzb_url)
	path = os.path.join(nzb_dir(), '%s.nzb' % key)
	if _cached_nzb(key):
		return path
	if not str(nzb_url or '').lower().startswith(('http://', 'https://')):
		return None
	indexer = _indexer_for(nzb_url)
	if indexer is not None and indexer.resting():
		_log('USENET: %s is paused, NZB not downloaded' % _short_host(nzb_url))
		return None
	tmp = path + '.part'
	try:
		req = Request(nzb_url, headers={'User-Agent': UA, 'Accept-Encoding': 'gzip'})
		try:
			with urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
				raw = _read_capped(r)
		except HTTPError as e:
			if indexer is not None:
				try: body = e.read(4096).decode('utf-8', 'replace')
				except Exception: body = ''
				indexer.note_nzb_failure(e.code, body)
			raise
		if raw is not None and raw[:2] == b'\x1f\x8b':
			with gzip.GzipFile(fileobj=io.BytesIO(raw), mode='rb') as g:
				raw = _read_capped(g)
		if raw is None:
			_log('USENET: NZB from %s is larger than %d MB: ignored' % (_short_host(nzb_url), NZB_MAX_BYTES // 1048576))
			return None
		if b'<nzb' not in raw[:65536]:
			_log('USENET: %s did not return an NZB (%d bytes)' % (_short_host(nzb_url), len(raw)))
			if indexer is not None: indexer.note_nzb_failure(None, raw[:4096].decode('utf-8', 'replace'))
			return None
		with open(tmp, 'wb') as f:
			f.write(gzip.compress(raw, 5))
		os.replace(tmp, path)
		return path
	except Exception as e:
		try:
			if os.path.exists(tmp): os.remove(tmp)
		except OSError:
			pass
		_log('USENET: NZB download from %s failed: %s' % (_short_host(nzb_url), type(e).__name__))
		return None


def _write_nzb(path, files, password=None):
	"""A minimal NZB holding only these files (the engine asks by message-id)."""
	from xml.sax.saxutils import escape, quoteattr
	parts = ['<?xml version="1.0" encoding="utf-8"?>\n<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">']
	if password:
		parts.append('<head><meta type="password">%s</meta></head>' % escape(password))
	for f in files:
		parts.append('<file poster="" date="0" subject=%s><groups><group>alt.binaries</group></groups><segments>'
					 % quoteattr(f.get('subject') or '"%s"' % (f.get('name') or '')))
		for num, nb, mid in f.get('segments') or []:
			parts.append('<segment bytes="%d" number="%d">%s</segment>' % (int(nb or 0), int(num or 0), escape(mid)))
		parts.append('</segments></file>')
	parts.append('</nzb>')
	tmp = path + '.part'
	with open(tmp, 'wb') as fh:
		fh.write(gzip.compress(''.join(parts).encode('utf-8'), 5))
	os.replace(tmp, path)


def _episode_files(files, season, episode):
	from modules.source_utils import seas_ep_filter
	out = []
	for f in files or []:
		if core.classify(f.get('name')) in ('par2', 'extra', 'obfuscated'): continue
		try:
			if seas_ep_filter(season, episode, f.get('name') or ''): out.append(f)
		except Exception:
			pass
	return out


def pack_episode(path, key, season, episode):
	"""From a season-pack NZB: (key, None, False) of an NZB with only that
	episode's files, (key, None, True) when the episode has to be found inside
	an archive by the engine, or (None, reason, False)."""
	try: s_n, e_n = int(season), int(episode)
	except (TypeError, ValueError): return None, 'season pack: no episode number to pick', False
	sub = nzb_key('%s|S%02dE%02d' % (key, s_n, e_n))
	if _cached_nzb(sub): return sub, None, False
	inner = nzb_key('%s|S%02dE%02d|inner' % (key, s_n, e_n))
	if _cached_nzb(inner): return inner, None, True
	try:
		files, head = core.read_nzb(path)
		pw = core.nzb_password(head)
	except Exception as e:
		return None, 'season pack: NZB unreadable (%s)' % type(e).__name__, False
	mine = _episode_files(files, s_n, e_n)
	if not mine:
		kinds = {core.classify(f.get('name')) for f in files}
		if not kinds & {'7z', 'rar', 'obfuscated'}:
			return None, 'season pack: S%02dE%02d not found by name (not streamable)' % (s_n, e_n), False
		_write_nzb(os.path.join(nzb_dir(), '%s.nzb' % inner), [f for f in files if core.classify(f.get('name')) not in ('par2', 'extra')], pw)
		_log('USENET: season pack: S%02dE%02d is not named outside, looking inside the archive' % (s_n, e_n))
		return inner, None, True
	_write_nzb(os.path.join(nzb_dir(), '%s.nzb' % sub), mine, pw)
	_log('USENET: season pack: S%02dE%02d is %d of its %d files' % (s_n, e_n, len(mine), len(files)))
	return sub, None, False


def cleanup(max_age=NZB_KEEP_SECS):
	"""Drop stored NZBs (and the engine's indexes beside them) older than a week."""
	d = nzb_dir()
	cutoff = time.time() - max_age
	try:
		for name in os.listdir(d):
			p = os.path.join(d, name)
			try:
				if os.path.isfile(p) and os.path.getmtime(p) < cutoff: os.remove(p)
			except OSError:
				pass
	except OSError:
		pass


# -------------------------------------------------------------- service ----
_server = None


def start_service():
	"""Start the engine's local server in Fen's service and publish its port.
	It is only a socket on 127.0.0.1 until something plays, so it always runs:
	turning the setting on later needs no Kodi restart."""
	global _server
	if _server:
		return _server.port
	if not RELEASED:
		return None
	from usenet.stream import StreamServer
	threading.Thread(target=cleanup, name='fen-usenet-cleanup', daemon=True).start()
	def _engine_log(msg, level=None):
		_log(msg)
	_server = StreamServer(nzb_dir(), nntp_config, _engine_log)
	port = _server.start()
	if port:
		import xbmcgui
		xbmcgui.Window(10000).setProperty(PORT_PROPERTY, str(port))
		_log('USENET: stream server on 127.0.0.1:%d' % port)
	else:
		_log('USENET: stream server could not open a local port')
	return port


def stop_service():
	global _server
	try:
		import xbmcgui
		xbmcgui.Window(10000).clearProperty(PORT_PROPERTY)
	except Exception:
		pass
	if _server:
		try: _server.stop()
		except Exception: pass
		_server = None


def _service_port():
	try:
		import xbmcgui
		return int(xbmcgui.Window(10000).getProperty(PORT_PROPERTY) or 0)
	except Exception:
		return 0


def _local_get(port, path, timeout=60):
	with urlopen('http://127.0.0.1:%d%s' % (port, path), timeout=timeout) as r:
		return r.read()


# -------------------------------------------------------------- resolve ----
def resolve(nzb_url, name='', season=None, episode=None, package=None, runtime=None):
	"""(local stream URL, None) or (None, reason). Runs in the plugin call."""
	if not enabled():
		return None, 'direct Usenet streaming is off or has no NNTP login'
	port = _service_port()
	if not port:
		return None, 'the Usenet stream server is not running (restart Kodi)'
	key = nzb_key(nzb_url)
	path = fetch_nzb(nzb_url, key)
	if not path:
		return None, 'could not download the NZB from %s' % _short_host(nzb_url)
	look_inside = False
	if season and package and package != 'episode':
		key, why, look_inside = pack_episode(path, key, season, episode)
		if not key:
			return None, why
	try:
		q = ['rt=%d' % int(runtime)] if runtime else []
		if look_inside:   # only for a pack: a single-episode release may have an unnamed file inside
			q += ['s=%d' % int(season), 'e=%d' % int(episode)]
		q = ('?' + '&'.join(q)) if q else ''
		info = json.loads(_local_get(port, '/prepare/%s%s' % (key, q), timeout=90).decode('utf-8'))
	except Exception as e:
		return None, 'stream server: %s' % type(e).__name__
	if not info.get('ok'):
		reason = info.get('reason') or 'not streamable'
		if core.AES_MODULE in reason:
			reason = 'encrypted archive: needs the PyCryptodome module'
		return None, reason
	ext = info.get('container') or 'mkv'
	safe = ''.join(c if (c.isalnum() or c in '._-') else '.' for c in (name or 'video'))[:120].strip('.') or 'video'
	_log('USENET: direct NNTP stream ready (%s, %.2f GB)' % (info.get('detail'), (info.get('size') or 0) / 1073741824.0))
	return 'http://127.0.0.1:%d/stream/%s/%s.%s' % (port, key, safe, ext), None


# ----------------------------------------------------------------- test ----
def test_connection():
	"""Settings action: log in to the NNTP server and report how it went."""
	from modules.kodi_utils import ok_dialog
	user, password = credentials()
	if not (user and password):
		return ok_dialog(heading='Usenet Connection Test', text='Fill in the TorBox Usenet username and password first.[CR]TorBox: Tools > View Usenet Connection Details.')
	cfg = nntp_config()
	lines = []
	conn = None
	try:
		t = time.time()
		conn = core.NNTPConn(cfg['host'], cfg['port'], cfg['user'], cfg['password'], timeout=15, use_ssl=cfg['ssl'])
		lines.append('[COLOR lime]Login OK[/COLOR] on %s:%d (%.1fs)' % (cfg['host'], cfg['port'], time.time() - t))
	except core.NNTPAuthError:
		lines.append('[COLOR red]Login refused[/COLOR]: check the username and password.')
	except core.NNTPTooMany:
		lines.append('[COLOR orange]Too many connections[/COLOR]: another device or app is using all of them.')
	except Exception as e:
		lines.append('[COLOR red]Could not connect[/COLOR] to %s:%d (%s)' % (cfg['host'], cfg['port'], type(e).__name__))
	finally:
		try:
			if conn: conn.close()
		except Exception:
			pass
	port = _service_port()
	lines.append('Stream server: %s' % ('127.0.0.1:%d' % port if port else '[COLOR red]not running[/COLOR] (restart Kodi)'))
	aes, _ = core.aes_module()
	lines.append('Encrypted archives: %s' % ('supported' if aes else 'need PyCryptodome (script.module.pycryptodome)'))
	return ok_dialog(heading='Usenet Connection Test', text='[CR]'.join(lines))
