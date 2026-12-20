# -*- coding: utf-8 -*-
# User layout for Fen Light's own context menu items (order and names).
# The layout lives in the setting 'context_menu.layout' as JSON: {"order": [keys], "names": {key: name}}.
# "order" is only stored once the user moves an item, so a rename alone never reorders a menu.
import re
import json

SETTING_ID = 'context_menu.layout'
EMPTY_LAYOUT = '{}'

# Every item Fen Light adds to movie, TV show, season and episode menus, in a sensible default order.
CATALOG = (
	('Add to favourites', 'Movies, TV Shows, Seasons, Episodes'),
	('Playback', 'Movies'),
	('Extras', 'Movies, TV Shows, Seasons, Episodes'),
	('Browse', 'TV Shows, Episodes'),
	('Rescrape & Select Source', 'Movies, Episodes'),
	('Select Source', 'Movies, Episodes'),
	('Scrape Usenet', 'Movies, Episodes'),
	('Options', 'Movies, TV Shows, Seasons, Episodes'),
	('Binge Mode', 'TV Shows, Seasons, Episodes'),
	('Playback Options', 'Movies, Episodes'),
	('Check for Kodi Updates', 'Movies, TV Shows'),
	('Download Manager', 'Movies, TV Shows, Episodes'),
	('Browse Movie Set', 'Movies'),
	('Browse Recommended', 'Movies, TV Shows'),
	('Browse More Like This', 'Movies, TV Shows'),
	('In Trakt Lists', 'Movies, TV Shows'),
	('Trakt Lists Manager', 'Movies, TV Shows'),
	('Favorites Manager', 'Movies, TV Shows'),
	('Mark Watched', 'Movies, TV Shows, Seasons, Episodes'),
	('Mark Unwatched', 'Movies, TV Shows, Seasons, Episodes'),
	('Clear Progress', 'Movies, Episodes'),
	('Refresh Widgets', 'Widgets'),
	('Reload Widgets', 'Widgets'),
	('Exit Movie List', 'Movies'),
	('Exit TV Show List', 'TV Shows'),
)
CATALOG_KEYS = tuple(i[0] for i in CATALOG)
CATALOG_WHERE = dict(CATALOG)

_TAGS = re.compile(r'\[(?:/?(?:B|I|UPPERCASE)|COLOR [^\]]+|/COLOR)\]')
_PREFIX_KEYS = ('Mark Watched', 'Mark Unwatched')
_parsed = {'raw': None, 'rank': {}, 'names': {}}

def item_key(label):
	try: stripped = _TAGS.sub('', label).strip()
	except: return None
	if stripped in CATALOG_WHERE: return stripped
	for key in _PREFIX_KEYS:
		if stripped.startswith(key + ' '): return key
	return None

def parse_layout(raw):
	try: data = json.loads(raw or EMPTY_LAYOUT)
	except: data = {}
	if not isinstance(data, dict): data = {}
	order = [i for i in data.get('order') or [] if i in CATALOG_WHERE]
	names = dict((k, v) for k, v in (data.get('names') or {}).items() if k in CATALOG_WHERE and v)
	return order, names

def full_order(order):
	# Stored order plus any catalog keys it lacks (for example items added in a later version), at their default spot.
	result = [i for i in order if i in CATALOG_WHERE]
	for index, key in enumerate(CATALOG_KEYS):
		if key in result: continue
		previous = [k for k in CATALOG_KEYS[:index] if k in result]
		result.insert(result.index(previous[-1]) + 1 if previous else 0, key)
	return result

def _ordered(keyed, rank):
	# Known items follow the user's order. Any item missing from the catalog stays right after
	# the item it followed in Fen's own menu, so it keeps its natural spot instead of sinking to the bottom.
	known = sorted((i for i in keyed if i[0] in rank), key=lambda i: rank[i[0]])
	result, follows = list(known), []
	for index, item in enumerate(keyed):
		if item[0] in rank: continue
		previous = next((keyed[j] for j in range(index - 1, -1, -1) if keyed[j][0] in rank), None)
		follows.append((previous, item))
	for previous, item in reversed(follows):
		result.insert(result.index(previous) + 1 if previous else 0, item)
	return result

def apply_layout(cm_items, raw):
	if not raw or raw == EMPTY_LAYOUT: return cm_items
	if _parsed['raw'] != raw:
		order, names = parse_layout(raw)
		rank = dict((k, i) for i, k in enumerate(full_order(order))) if order else {}
		_parsed.update({'raw': raw, 'rank': rank, 'names': names})
	rank, names = _parsed['rank'], _parsed['names']
	if not rank and not names: return cm_items
	keyed = [(item_key(label), label, action) for label, action in cm_items]
	if not any(i[0] for i in keyed): return cm_items
	if rank: keyed = _ordered(keyed, rank)
	return [(('[B]%s[/B]' % names[key]) if key in names else label, action) for key, label, action in keyed]
