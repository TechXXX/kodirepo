# -*- coding: utf-8 -*-
# Newznab indexer search (NZBGeek by default): NZB links for TorBox Usenet sources.
# Direct NNTP streaming (usenet/fen.py) plays them from the TorBox news server; TorBox itself is the fallback.
# The API key lives only in the 'nzb.newznab.apikey' setting and is never written to kodi.log.
# Result parsing and the daily-limit handling follow luc_kodi 2.0.49's newznab.py (apoyotech, GPL-3.0).
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_tz, mktime_tz
from urllib.parse import urlencode, urlsplit
import requests
from caches.settings_cache import get_setting
from modules.kodi_utils import logger, get_property, set_property

timeout = 20
cache_hours = 1
default_url = 'https://api.nzbgeek.info'
user_agent = 'Mozilla/5.0 (Kodi; Fen Light Patched)'
limit_codes = ('429', '500', '501', '910')
# Account errors (wrong key, suspended, no rights, flagged): a day without any request, searches or NZB downloads.
# NZBGeek flagged an account on 2026-12-15 after Fen kept grabbing NZBs once it answered 106.
account_codes = ('100', '101', '102', '106')
rest_prop = 'fenlight.newznab.rest.%s'
rest_cache = 'newznab_rest_%s'
rest_secs = 3600
account_rest_secs = 86400
quota_share = 0.95
cat_movies, cat_tv = '2000', '5000'


def _setting(setting_id, fallback=''):
	value = get_setting('fenlight.%s' % setting_id, fallback)
	return '' if value in (None, 'empty_setting') else str(value).strip()


def _localname(tag):
	return tag.rsplit('}', 1)[-1] if '}' in tag else tag


def _epoch(date_str):
	try: return int(mktime_tz(parsedate_tz(date_str.strip())))
	except Exception: return 0


def parse_results(xml_text):
	"""Newznab RSS -> [{'title', 'nzb', 'size', 'grabs', 'guid', 'posted', 'password', 'tvdbid'}]."""
	out = []
	if not xml_text: return out
	try: root = ET.fromstring(xml_text.encode('utf-8') if isinstance(xml_text, str) else xml_text)
	except Exception: return out
	for item in root.iter():
		if _localname(item.tag) != 'item': continue
		entry = {'title': '', 'nzb': '', 'size': 0, 'grabs': 0, 'guid': '', 'posted': 0, 'password': False, 'tvdbid': ''}
		pubdate = 0
		for child in list(item):
			name = _localname(child.tag)
			if name == 'title': entry['title'] = (child.text or '').strip()
			elif name == 'pubDate': pubdate = _epoch(child.text or '')
			elif name == 'link' and not entry['nzb']:
				link = (child.text or '').strip()
				if link.lower().startswith('http'): entry['nzb'] = link
			elif name == 'enclosure':
				link = child.attrib.get('url') or ''
				if link.lower().startswith('http'): entry['nzb'] = link
				try: entry['size'] = int(child.attrib.get('length') or entry['size'])
				except ValueError: pass
			elif name == 'guid' and not entry['guid']: entry['guid'] = (child.text or '').strip()
			elif name == 'attr':
				key, value = (child.attrib.get('name') or '').lower(), child.attrib.get('value') or ''
				if not value: continue
				try:
					if key == 'size': entry['size'] = int(value)
					elif key == 'grabs': entry['grabs'] = int(value)
				except ValueError: pass
				if key == 'usenetdate': entry['posted'] = _epoch(value) or entry['posted']
				elif key == 'password': entry['password'] = value.strip() not in ('', '0')
				elif key == 'tvdbid': entry['tvdbid'] = value.strip()
		if not entry['title'] or not entry['nzb']: continue
		entry['posted'] = entry['posted'] or pubdate
		out.append(entry)
	return out


def _limits(text):
	m = re.search(r'<[^>]*apilimits\b([^>]*)>', text[:4096], re.I)
	if not m: return {}
	return {k.lower(): int(v) for k, v in re.findall(r'(\w+)="(\d+)"', m.group(1))}


def _host(url):
	try: return urlsplit(url).hostname or url
	except Exception: return url


class NewznabAPI:
	def __init__(self):
		self.base = (_setting('nzb.newznab.url', default_url) or default_url).rstrip('/')
		if not self.base.lower().startswith(('http://', 'https://')): self.base = 'https://%s' % self.base
		if self.base.lower().endswith('/api'): self.base = self.base[:-4]
		self.key = _setting('nzb.newznab.apikey')
		self.label = self.indexer_name(self.base)

	@staticmethod
	def indexer_name(base):
		# A proxy at https://host/nzbgeek is labelled by its path: NZBGEEK.
		try: path = urlsplit(base).path.strip('/')
		except Exception: path = ''
		if path and re.fullmatch(r'[A-Za-z0-9_]{1,32}', path.split('/')[-1]): return path.split('/')[-1].upper()
		host = (_host(base) or '').lower()
		for prefix in ('api.', 'www.', 'feed.'):
			if host.startswith(prefix): host = host[len(prefix):]
		return host.split('.')[0].upper() or 'NEWZNAB'

	def enabled(self):
		from usenet import RELEASED
		return RELEASED and _setting('nzb.newznab.enabled', 'false') == 'true' and bool(self.key)

	def resting(self):
		try:
			if float(get_property(rest_prop % self.label) or 0) > time.time(): return True
		except ValueError: pass
		try:
			# A pause survives a Kodi restart.
			from caches.main_cache import main_cache
			until = float(main_cache.get(rest_cache % self.label) or 0)
		except Exception: until = 0
		if until > time.time():
			set_property(rest_prop % self.label, str(int(until)))
			return True
		return False

	def _rest(self, why, seconds=rest_secs):
		until = int(time.time() + seconds)
		set_property(rest_prop % self.label, str(until))
		try:
			from caches.main_cache import main_cache
			main_cache.set(rest_cache % self.label, str(until), expiration=seconds / 3600.0 + 0.1)
		except Exception: pass
		logger('Fen Light Patched', 'Newznab %s paused for %s (%s)' % (self.label, '1 day' if seconds >= 86400 else '%d minutes' % (seconds // 60), why))

	def owns(self, url):
		# True for an NZB link on this indexer: those carry the API key and must never leave this device.
		return bool(url) and (_host(url) or '').lower() == (_host(self.base) or '').lower()

	def error_rest(self, code, description=''):
		code = str(code or '')
		if code in account_codes: self._rest('account error %s %s' % (code, (description or '')[:80]), account_rest_secs)
		elif code in limit_codes: self._rest('indexer error %s' % code)
		else: self._rest('indexer error %s %s' % (code, (description or '')[:80]))

	def note_nzb_failure(self, status=None, text=''):
		# An NZB download the indexer refused: same pauses as a refused search.
		m = re.search(r'<error\b[^>]*\bcode="(\d+)"[^>]*?(?:description="([^"]*)")?', (text or '')[:2048], re.I)
		if m: return self.error_rest(m.group(1), m.group(2))
		if status in (401, 403): return self._rest('NZB download HTTP %s' % status, account_rest_secs)
		if status == 429 or (status or 0) >= 500: return self._rest('NZB download HTTP %s' % status)

	def _check_limits(self, text):
		m = re.search(r'<error\b[^>]*\bcode="(\d+)"[^>]*?(?:description="([^"]*)")?', text[:2048], re.I)
		if m:
			self.error_rest(m.group(1), m.group(2))
			return False
		lim = _limits(text)
		cur, top = lim.get('apicurrent'), lim.get('apimax')
		if cur is not None and top and cur >= quota_share * top: self._rest('%d of %d searches used today' % (cur, top))
		gcur, gtop = lim.get('grabcurrent'), lim.get('grabmax')
		if gcur is not None and gtop and gcur >= gtop: self._rest('all %d NZB downloads used today' % gtop)
		return True

	def _query(self, params):
		if not self.enabled() or self.resting(): return []
		params = dict(params, extended='1', limit='100', apikey=self.key)
		if params.get('q'): params['q'] = re.sub(r'\s+', ' ', re.sub(r'\.{2,}|…|[¿?¡!:]', ' ', params['q'])).strip()
		started = time.time()
		try:
			response = requests.get('%s/api?%s' % (self.base, urlencode(params)), headers={'User-Agent': user_agent}, timeout=timeout)
			text = response.text or ''
		except Exception as e:
			logger('Fen Light Patched', 'Newznab %s search failed: %s' % (self.label, type(e).__name__))
			return []
		if response.status_code == 429: self._rest('HTTP 429')
		elif response.status_code in (401, 403): self._rest('HTTP %s' % response.status_code, account_rest_secs)
		if response.status_code != 200 or not self._check_limits(text):
			if response.status_code != 200: logger('Fen Light Patched', 'Newznab %s search HTTP %s' % (self.label, response.status_code))
			return []
		results = parse_results(text)
		logger('Fen Light Patched', 'Newznab %s %s: %d results in %.1fs' % (self.label, params.get('t'), len(results), time.time() - started))
		return results

	def _cached_query(self, params):
		from caches.main_cache import main_cache
		cache_key = 'newznab_%s_%s' % (self.label, urlencode(sorted(params.items())))
		cached = main_cache.get(cache_key)
		if cached is not None: return cached
		results = self._query(params)
		if results: main_cache.set(cache_key, results, expiration=cache_hours)
		return results

	def search(self, media_type, title, year=None, imdb_id=None, tvdb_id=None, season=None, episode=None):
		"""NZB releases for a movie, or for an episode plus its season packs."""
		if not self.enabled(): return []
		found = []
		if media_type == 'movie':
			imdb = re.sub(r'[^0-9]', '', imdb_id or '')
			if imdb and imdb != '0000000': found = self._cached_query({'t': 'movie', 'imdbid': imdb, 'cat': cat_movies})
			if not found: found = self._cached_query({'t': 'search', 'q': '%s %s' % (title, year or ''), 'cat': cat_movies})
		else:
			try: season, episode = int(season), int(episode)
			except (TypeError, ValueError): return []
			tvdb = re.sub(r'[^0-9]', '', str(tvdb_id or ''))
			if tvdb and tvdb != '0':
				for extra in ({'ep': str(episode)}, {}):    # the episode, then its season packs
					results = self._cached_query(dict({'t': 'tvsearch', 'tvdbid': tvdb, 'season': str(season), 'cat': cat_tv}, **extra))
					found += [i for i in results if i.get('tvdbid') in (tvdb, '')]   # an indexer that ignores tvdbid returns anything
			if not found:
				for extra in ({'ep': str(episode)}, {}):
					found += self._cached_query(dict({'t': 'tvsearch', 'q': title, 'season': str(season), 'cat': cat_tv}, **extra))
		seen, out = set(), []
		for item in found:
			key = item.get('guid') or item.get('nzb')
			if key in seen or item.get('password'): continue   # passworded: the password is not in the NZB
			seen.add(key)
			out.append(item)
		return out

	def test(self):
		"""Settings action: one caps call to check the URL and key."""
		from modules.kodi_utils import ok_dialog
		if not self.key: return ok_dialog(heading='Newznab Test', text='Enter your %s API key first.' % self.label)
		try:
			response = requests.get('%s/api?%s' % (self.base, urlencode({'t': 'caps', 'apikey': self.key})), headers={'User-Agent': user_agent}, timeout=timeout)
			text = response.text or ''
			if response.status_code == 200 and '<caps' in text[:2048]:
				probe = requests.get('%s/api?%s' % (self.base, urlencode({'t': 'movie', 'imdbid': '0133093', 'limit': '5', 'apikey': self.key})),
									headers={'User-Agent': user_agent}, timeout=timeout)
				m = re.search(r'<error\b[^>]*\bcode="(\d+)"[^>]*?description="([^"]*)"', probe.text[:2048] or '')
				if m: return ok_dialog(heading='Newznab Test', text='%s answered, but the key was refused:[CR]%s' % (self.label, m.group(2)))
				lim = _limits(probe.text or '')
				extra = '[CR]Today: %s of %s searches, %s of %s NZB downloads.' % (
					lim.get('apicurrent', '?'), lim.get('apimax', '?'), lim.get('grabcurrent', '?'), lim.get('grabmax', '?')) if lim else ''
				return ok_dialog(heading='Newznab Test', text='[COLOR lime]%s works[/COLOR]: %d results for The Matrix.%s' % (self.label, len(parse_results(probe.text)), extra))
			m = re.search(r'description="([^"]*)"', text[:2048])
			return ok_dialog(heading='Newznab Test', text='%s did not accept the request (HTTP %s)%s' % (self.label, response.status_code, (': ' + m.group(1)) if m else ''))
		except Exception as e:
			return ok_dialog(heading='Newznab Test', text='Could not reach %s (%s)' % (self.label, type(e).__name__))
