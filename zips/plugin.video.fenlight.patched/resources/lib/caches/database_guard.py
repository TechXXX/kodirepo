# -*- coding: utf-8 -*-
# Only disposable caches use reduced durability. Check before startup writes, and
# keep daily backups and later checks in the background without replacing live files.
#  * Cache databases (metadata, lists, search results...) hold nothing that cannot be fetched again: when one is damaged it is rebuilt.
#  * Data databases (settings, favourites, menus...) are copied once a day with SQLite's backup API, the last few copies are kept, and
#    a damaged one is replaced by the newest good copy. The damaged file is kept next to the backups.
#  * A damaged file is only acted on when repeated checks agree, and a database that is merely busy or unreadable is left alone.
import os
import shutil
from contextlib import closing
import sqlite3
import time
from pathlib import Path

CACHE_DBS = ('metacache_db', 'maincache_db', 'external_db', 'debridcache_db', 'lists_db')
# The Trakt cache is kept with the data databases: it holds your synced watch history together with the time of the last sync, so a rebuilt
# empty copy could show everything as unwatched, while an older backup simply catches up at the next sync.
DATA_DBS = ('settings_db', 'watched_db', 'favorites_db', 'navigator_db', 'discover_db', 'episode_groups_db', 'trakt_db')
BACKUPS_KEPT = 3

def check(path, tables=()):
	"""Inspect without creating the file. A lock, I/O failure or missing table is not corruption."""
	if not os.path.exists(path): return 'missing'
	try:
		uri = '%s?mode=ro' % Path(path).absolute().as_uri()
		with closing(sqlite3.connect(uri, uri=True, timeout=1)) as con:
			rows = con.execute('PRAGMA quick_check').fetchall()
			if rows != [('ok',)]: return 'corrupt' if rows else 'unknown'
			if tables:
				found = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
				if not found.issuperset(tables): return 'incomplete'
	except sqlite3.DatabaseError as e:
		# Older Python builds in Kodi lack sqlite_errorcode. Be conservative for other errors.
		code = getattr(e, 'sqlite_errorcode', 0) & 255
		if code in (11, 26) or str(e).lower() in ('database disk image is malformed', 'file is not a database'):
			return 'corrupt'
		return 'unknown'
	except (OSError, ValueError): return 'unknown'
	return 'ok'

def confirmed_corrupt(path, wait, checks=3, pause=5):
	"""True only when every one of several checks, a few seconds apart, reports damage. wait(seconds) returns True when asked to stop."""
	for number in range(checks):
		if check(path) != 'corrupt': return False
		if number < checks - 1 and wait(pause): return False
	return True

def backup_files(backups_dir, path):
	prefix = os.path.basename(path) + '.'
	try: names = sorted(i for i in os.listdir(backups_dir) if i.startswith(prefix) and i[len(prefix):].isdigit() and len(i) == len(prefix) + 8)
	except OSError: return []
	return [os.path.join(backups_dir, i) for i in names]

def backup(path, backups_dir, today, tables=()):
	"""Copy one healthy database into backups_dir as <file>.<YYYYMMDD>, once a day. Returns the backup path, or None."""
	if not os.path.exists(path): return None
	os.makedirs(backups_dir, exist_ok=True)
	target = '%s.%s' % (os.path.join(backups_dir, os.path.basename(path)), today)
	if os.path.exists(target): return None
	if check(path, tables) != 'ok': return None
	temp = target + '.tmp'
	source = destination = None
	try:
		source = sqlite3.connect('%s?mode=ro' % Path(path).absolute().as_uri(), uri=True, timeout=10)
		destination = sqlite3.connect(temp)
		source.backup(destination)
	finally:
		for con in (destination, source):
			try: con.close()
			except Exception: pass
	if check(temp, tables) != 'ok':
		try: os.remove(temp)
		except OSError: pass
		return None
	os.replace(temp, target)
	for old in backup_files(backups_dir, path)[:-BACKUPS_KEPT]:
		try: os.remove(old)
		except OSError: pass
	return target

def restore(path, backups_dir, stamp, tables=()):
	"""Stage and validate the backup and preserve the original before one atomic replacement."""
	for candidate in reversed(backup_files(backups_dir, path)):
		if check(candidate, tables) != 'ok': continue
		temp = path + '.restoring'
		try:
			shutil.copyfile(candidate, temp)
			if check(temp, tables) != 'ok': continue
			shutil.copyfile(path, '%s.corrupt-%s' % (os.path.join(backups_dir, os.path.basename(path)), stamp))
			# Never install a different database over a live transaction or recovered file.
			if any(os.path.exists(path + suffix) for suffix in ('-wal', '-journal', '-shm')) or check(path) != 'corrupt':
				return None
			os.replace(temp, path)
			return candidate
		finally:
			try: os.remove(temp)
			except FileNotFoundError: pass
	return None

def run_pass(locations, backups_dir, wait, log, notify, rebuild, repair=True, required_tables=None):
	"""Repair only before initialisation. Background passes report damage and make backups."""
	today, stamp = time.strftime('%Y%m%d'), time.strftime('%Y%m%d-%H%M%S')
	repaired, unresolved = [], []
	for name in CACHE_DBS + DATA_DBS:
		path = locations.get(name)
		if not path: continue
		tables = (required_tables or {}).get(name, ())
		status = check(path)
		if status == 'corrupt':
			if not repair:
				log('Database guard: %s looks damaged, left alone until the next start' % os.path.basename(path))
				continue
			if not confirmed_corrupt(path, wait, pause=5 if name in CACHE_DBS else 10): continue
			try:
				if name in CACHE_DBS:
					os.remove(path)
					rebuild(name)
					log('Database guard: rebuilt damaged cache %s' % os.path.basename(path))
				else:
					used = restore(path, backups_dir, stamp, tables)
					if not used:
						unresolved.append(os.path.basename(path))
						log('Database guard: no safe restore for %s, original left in place' % os.path.basename(path))
						continue
					log('Database guard: restored %s from %s' % (os.path.basename(path), os.path.basename(used)))
				repaired.append(os.path.basename(path))
			except Exception as e:
				unresolved.append(os.path.basename(path))
				log('Database guard: repair failed for %s: %s' % (os.path.basename(path), e))
		elif not repair and status == 'ok' and name in DATA_DBS:
			try:
				made = backup(path, backups_dir, today, tables)
				if made: log('Database guard: backed up %s' % os.path.basename(path))
			except Exception as e: log('Database guard: backup of %s failed: %s' % (os.path.basename(path), e))
	if repaired: notify('Repaired damaged database(s): %s' % ', '.join(repaired))
	if unresolved:
		notify('Unable to repair: %s' % ', '.join(unresolved))
		return None
	return repaired
