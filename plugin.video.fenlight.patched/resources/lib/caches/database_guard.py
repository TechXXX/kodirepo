# -*- coding: utf-8 -*-
# Guardrails for the add-on databases, which are opened without a journal and without syncing (see base_cache.connect_database), so a
# crash or a power cut during a write can leave a file damaged.
#  * Cache databases (metadata, lists, search results...) hold nothing that cannot be fetched again: when one is damaged it is rebuilt.
#  * Data databases (settings, favourites, menus...) are copied once a day with SQLite's backup API, the last few copies are kept, and
#    a damaged one is replaced by the newest good copy. The damaged file is kept next to the backups.
#  * A damaged file is only acted on when repeated checks agree, and a database that is merely busy or unreadable is left alone.
import os
import sqlite3
import time
from pathlib import Path

CACHE_DBS = ('metacache_db', 'maincache_db', 'external_db', 'debridcache_db', 'lists_db')
# The Trakt cache is kept with the data databases: it holds your synced watch history together with the time of the last sync, so a rebuilt
# empty copy could show everything as unwatched, while an older backup simply catches up at the next sync.
DATA_DBS = ('settings_db', 'watched_db', 'favorites_db', 'navigator_db', 'discover_db', 'episode_groups_db', 'trakt_db')
BACKUPS_KEPT = 3

def check(path):
	"""Returns 'ok', 'missing', 'corrupt' or 'unknown' (busy, unreadable: not proof of damage)."""
	if not os.path.exists(path): return 'missing'
	try:
		con = sqlite3.connect('%s?mode=ro' % Path(path).absolute().as_uri(), uri=True, timeout=5)
		try: rows = con.execute('PRAGMA quick_check').fetchall()
		finally: con.close()
	except sqlite3.OperationalError as e:
		return 'corrupt' if 'malformed' in str(e).lower() else 'unknown'
	except sqlite3.DatabaseError: return 'corrupt'
	except Exception: return 'unknown'
	return 'ok' if [tuple(i) for i in rows] == [('ok',)] else 'corrupt'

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

def backup(path, backups_dir, today):
	"""Copy one healthy database into backups_dir as <file>.<YYYYMMDD>, once a day. Returns the backup path, or None."""
	if not os.path.exists(path): return None
	os.makedirs(backups_dir, exist_ok=True)
	target = '%s.%s' % (os.path.join(backups_dir, os.path.basename(path)), today)
	if os.path.exists(target): return None
	if check(path) != 'ok': return None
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
	if check(temp) != 'ok':
		try: os.remove(temp)
		except OSError: pass
		return None
	os.replace(temp, target)
	for old in backup_files(backups_dir, path)[:-BACKUPS_KEPT]:
		try: os.remove(old)
		except OSError: pass
	return target

def restore(path, backups_dir, stamp):
	"""Replace a damaged data database with the newest good backup. Returns the backup used, or None (the damaged file is then left as it is)."""
	for candidate in reversed(backup_files(backups_dir, path)):
		if check(candidate) != 'ok': continue
		os.makedirs(backups_dir, exist_ok=True)
		os.replace(path, '%s.corrupt-%s' % (os.path.join(backups_dir, os.path.basename(path)), stamp))
		temp = path + '.restoring'
		with open(candidate, 'rb') as source, open(temp, 'wb') as destination: destination.write(source.read())
		os.replace(temp, path)
		return candidate
	return None

def run_pass(locations, backups_dir, wait, log, notify, rebuild, repair=True):
	"""One pass over all databases. locations: name -> path. rebuild(name) recreates an empty cache database.
	repair=False only reports damage (used after startup, when other processes may be writing)."""
	today, stamp = time.strftime('%Y%m%d'), time.strftime('%Y%m%d-%H%M%S')
	repaired = []
	for name in CACHE_DBS:
		path = locations.get(name)
		if not path or check(path) != 'corrupt': continue
		if not confirmed_corrupt(path, wait): continue
		if not repair: log('Database guard: %s looks damaged, left alone until the next start' % os.path.basename(path)); continue
		try:
			os.remove(path)
			rebuild(name)
			repaired.append(os.path.basename(path))
			log('Database guard: damaged cache %s was deleted and rebuilt' % os.path.basename(path))
		except Exception as e: log('Database guard: could not rebuild %s: %s' % (os.path.basename(path), str(e)))
	for name in DATA_DBS:
		path = locations.get(name)
		if not path: continue
		if check(path) == 'corrupt' and confirmed_corrupt(path, wait, checks=3, pause=10):
			if not repair: log('Database guard: %s looks damaged, left alone until the next start' % os.path.basename(path)); continue
			try: used = restore(path, backups_dir, stamp)
			except Exception as e: used = None; log('Database guard: restoring %s failed: %s' % (os.path.basename(path), str(e)))
			if used:
				repaired.append(os.path.basename(path))
				log('Database guard: damaged %s was replaced by the backup %s' % (os.path.basename(path), os.path.basename(used)))
			else: log('Database guard: %s is damaged and there is no good backup to restore' % os.path.basename(path))
			continue
		try:
			made = backup(path, backups_dir, today)
			if made: log('Database guard: backed up %s' % os.path.basename(path))
		except Exception as e: log('Database guard: backup of %s failed: %s' % (os.path.basename(path), str(e)))
	if repaired: notify('Repaired damaged database(s): %s' % ', '.join(repaired))
	return repaired
