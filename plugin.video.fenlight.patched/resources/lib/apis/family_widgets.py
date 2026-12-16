# -*- coding: utf-8 -*-
"""Widget rows of the active Skin Variables skin (Arctic Fuse 3 and its forks), for the
family remote control in family_api.py.

Only files named skinvariables-shortcut-<menu>widgets.json in
addon_data/script.skinvariables/nodes/<active skin>/ are touched, where <menu> is home,
search or a hub window id (1101 ...). Every change keeps a backup first (undo restores
it), widget paths must be plain library or add-on listings (never ActivateWindow,
RunScript and the like), and the skin is rebuilt the way Skin Variables' own editor does.

Rows are numbered from 1 in file order. Entries with neither label nor path are skin
placeholders: they keep their place and get no number.
"""
import json
import os
import re
import secrets
import time
import xbmc
import xbmcvfs

MENU = re.compile(r'^(home|search|11\d\d)$')
SKIN = re.compile(r'^skin\.[a-z0-9._-]{1,80}$')
PATH = re.compile(r'^(plugin://[a-z0-9._-]{1,80}/|videodb://|musicdb://|library://|addons://|DefaultSearch-[A-Za-z]+$)')
TARGETS = ('videos', 'music', 'pictures', 'programs', '')
OPS = ('list', 'add', 'remove', 'move', 'enable', 'disable', 'undo')
BACKUP_ROOT = 'special://profile/addon_data/plugin.video.fenlight.patched/family_backups/'
KEEP_BACKUPS = 30


def _real(path):
	return xbmcvfs.translatePath(path)


def _skin():
	skin = xbmc.getSkinDir()
	if not SKIN.match(skin or ''): raise ValueError('unexpected skin id %s' % str(skin)[:40])
	if not os.path.isfile(_real('special://skin/shortcuts/skinvariables-shortcut-config.json')):
		raise ValueError('%s does not keep its widgets in Skin Variables' % skin)
	return skin


def _file(skin, menu):
	if not MENU.match(str(menu)): raise ValueError('unknown menu %s' % str(menu)[:20])
	name = 'skinvariables-shortcut-%swidgets.json' % menu
	return name, _real('special://profile/addon_data/script.skinvariables/nodes/%s/%s' % (skin, name))


def _load(skin, name, path):
	"""The box's own rows, else the skin's defaults (what the box shows until it is edited)."""
	for candidate in (path, _real('special://skin/shortcuts/%s' % name)):
		if os.path.isfile(candidate):
			with open(candidate, encoding='utf-8') as f: data = json.load(f)
			if not isinstance(data, list): raise ValueError('%s is not a list' % name)
			return data
	return []


def _rows(data):
	"""(index in data, entry) for every numbered row."""
	return [(i, e) for i, e in enumerate(data) if isinstance(e, dict) and (e.get('label') or e.get('path'))]


def _describe(data):
	rows = _rows(data)
	if not rows: return 'no rows'
	return ' | '.join('%d %s%s' % (n, str(e.get('label', ''))[:40], ' (off)' if str(e.get('disabled', '')).lower() == 'true' else '') for n, (_, e) in enumerate(rows, 1))


def _find(data, match):
	"""Index in data of the row named by its number or its exact label (case ignored)."""
	rows = _rows(data)
	text = str(match).strip()
	if text.isdigit():
		n = int(text)
		if not 1 <= n <= len(rows): raise ValueError('no row %d (there are %d)' % (n, len(rows)))
		return rows[n - 1][0]
	hits = [i for i, e in rows if str(e.get('label', '')).strip().lower() == text.lower()]
	if not hits: raise ValueError('no row named %s' % text[:60])
	if len(hits) > 1: raise ValueError('%d rows named %s: use the number' % (len(hits), text[:60]))
	return hits[0]


def _insert_at(data, position):
	"""Index in data where a row becomes row number `position` (end when missing or too big)."""
	rows = _rows(data)
	if not position or int(position) > len(rows): return len(data)
	if int(position) < 1: raise ValueError('position starts at 1')
	return rows[int(position) - 1][0]


def _backup(skin, name, before):
	"""Keep the rows as they were (the skin's defaults too, when the box had no file yet)."""
	folder = os.path.join(_real(BACKUP_ROOT), skin)
	os.makedirs(folder, exist_ok=True)
	with open(os.path.join(folder, '%s.%020d' % (name, time.time_ns())), 'w', encoding='utf-8') as f:
		json.dump(before, f, ensure_ascii=False)
	mine = sorted(f for f in os.listdir(folder) if f.startswith(name + '.'))
	for old in mine[:-KEEP_BACKUPS]: os.remove(os.path.join(folder, old))


def _latest_backup(skin, name):
	folder = os.path.join(_real(BACKUP_ROOT), skin)
	mine = sorted(f for f in os.listdir(folder) if f.startswith(name + '.')) if os.path.isdir(folder) else []
	return os.path.join(folder, mine[-1]) if mine else ''


def _write(path, data):
	os.makedirs(os.path.dirname(path), exist_ok=True)
	temp = path + '.fen-tmp'
	with open(temp, 'w', encoding='utf-8') as f: json.dump(data, f, ensure_ascii=False, indent=4)
	os.replace(temp, path)


def _new_row(action):
	label = str(action.get('label', '')).strip()
	path = str(action.get('path', '')).strip()
	if not label or len(label) > 120 or '\n' in label: raise ValueError('a widget needs a label of up to 120 characters')
	if len(path) > 2000 or not PATH.match(path) or any(c in path for c in '\n\r"'): raise ValueError('widget path not allowed: %s' % path[:60])
	target = str(action.get('target', 'videos'))
	if target not in TARGETS: raise ValueError('unknown target %s' % target[:20])
	row = {'label': label, 'path': path, 'icon': '', 'target': target, 'guid': 'guid-%s' % secrets.token_hex(4)}
	icon = str(action.get('icon', ''))
	if icon and re.match(r'^(image://|https?://|special://skin/|Default[A-Za-z]+\.png$)', icon) and len(icon) < 600: row['icon'] = icon
	style = str(action.get('style', ''))
	if style:
		if not re.match(r'^[A-Za-z][A-Za-z0-9 _-]{0,40}$', style): raise ValueError('unknown widget style %s' % style[:40])
		row['widget_style'] = style
	return row


def apply(action):
	"""Run one skin_widget action. Returns (note, changed)."""
	op = str(action.get('op', ''))
	if op not in OPS: raise ValueError('unknown widget op %s' % op[:20])
	skin = _skin()
	menu = str(action.get('menu', ''))
	name, path = _file(skin, menu)
	data = _load(skin, name, path)
	before = json.loads(json.dumps(data))
	if op == 'list': return '%s %s: %s' % (skin, menu, _describe(data)), False
	if op == 'undo':
		backup = _latest_backup(skin, name)
		if not backup: raise ValueError('no backup of %s %s' % (skin, menu))
		with open(backup, encoding='utf-8') as f: restored = json.load(f)
		if not isinstance(restored, list): raise ValueError('backup is not a list')
		_write(path, restored)
		os.remove(backup)
		return '%s restored: %s' % (menu, _describe(restored)), True
	if op == 'add':
		row = _new_row(action)
		data.insert(_insert_at(data, action.get('position')), row)
	elif op == 'remove':
		del data[_find(data, action.get('match', ''))]
	elif op == 'move':
		row = data.pop(_find(data, action.get('match', '')))
		data.insert(_insert_at(data, action.get('position')), row)
	else:
		row = data[_find(data, action.get('match', ''))]
		if op == 'disable': row['disabled'] = 'True'
		else: row.pop('disabled', None)
	_backup(skin, name, before)
	_write(path, data)
	return '%s %s: %s' % (menu, op, _describe(data)), True


def rebuild():
	"""What Skin Variables' own shortcut editor does after a change."""
	xbmc.executebuiltin('SetProperty(SkinVariables.ShortcutsNode.Reload,%s,Home)' % time.time())
	xbmc.executebuiltin('RunScript(script.skinvariables,action=buildtemplate,force)')
