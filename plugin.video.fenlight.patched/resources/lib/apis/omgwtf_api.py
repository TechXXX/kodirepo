# -*- coding: utf-8 -*-
# OMGWTF trend lists from the private bridge feed (ericsbridge).
# The feed URL holds a secret, so it lives in the 'omgwtf.feed_url' setting, never in code.
import requests
from caches.main_cache import cache_object
from caches.settings_cache import get_setting
from modules.kodi_utils import logger

timeout = 15
cache_hours = 1

def _feed_base():
	url = (get_setting('fenlight.omgwtf.feed_url', '') or '').strip()
	if url in ('', 'empty_setting'): return ''
	url = url.rstrip('/')
	for name in ('tv-today', 'tv-week', 'movies-today', 'movies-week'):
		if url.endswith('/%s.json' % name): url = url[:-len('/%s.json' % name)]
	return url

def _fetch(list_name):
	base = _feed_base()
	if not base:
		logger('Fen Light Patched', 'OMGWTF feed URL is not set (Settings > Accounts > OMGWTF Trends)')
		return []
	try:
		response = requests.get('%s/%s.json' % (base, list_name), timeout=timeout)
		if response.status_code != 200: raise Exception('HTTP %s' % response.status_code)
		return [{'id': int(i['tmdb_id'])} for i in response.json().get('items', []) if i.get('tmdb_id')]
	except Exception as e:
		logger('Fen Light Patched', 'OMGWTF feed %s failed: %s' % (list_name, e))
		return []

def _get(list_name):
	base = _feed_base()
	if not base: return []
	return cache_object(_fetch, 'omgwtf_%s_%s' % (list_name, base[-6:]), list_name, json=False, expiration=cache_hours)

def omgwtf_movies_today(page_no=1): return _get('movies-today')
def omgwtf_movies_week(page_no=1): return _get('movies-week')
def omgwtf_tv_today(page_no=1): return _get('tv-today')
def omgwtf_tv_week(page_no=1): return _get('tv-week')
