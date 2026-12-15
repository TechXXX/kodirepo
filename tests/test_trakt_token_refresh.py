"""Trakt token renewal when several parts of Fen hit an expired login at once, without Kodi or Trakt.

Trakt retires the old refresh token the moment it hands out a new one. On 2026-12-15 two
startup threads both renewed an expired login: one succeeded, the other sent the retired
refresh token, got 400 Bad Request, and Fen asked the user to authorize Trakt again although
a fresh login had just been saved.
"""
import ast
import json
import os
import random
import sys
import threading
import time
import types
import unittest
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib/apis/trakt_api.py'
FUNCTIONS = ('call_trakt', 'trakt_refresh_token', 'sync_trakt_auth_state', '_set_trakt_auth_state', '_trakt_prompt_for_auth',
			 '_stored_trakt_login', '_acquire_refresh_lock', '_release_refresh_lock', '_renewed_elsewhere',
			 'no_client_key', 'no_secret_key')
CONSTANTS = ('API_ENDPOINT', 'AUTH_ENDPOINT', 'TRAKT_AUTH_PROMPT_PROPERTY', 'TRAKT_REFRESH_LOCK', 'TRAKT_REFRESH_LOCK_STALE',
			 'TRAKT_REFRESH_LOCK_WAIT', '_refresh_thread_lock', 'empty_setting_check', 'timeout')


class FakeResponse:
	def __init__(self, status_code, payload=None):
		self.status_code, self.payload, self.headers, self.encoding = status_code, payload or {}, {}, None

	def json(self):
		return self.payload

	def raise_for_status(self):
		if self.status_code >= 400: raise Exception('%d Client Error' % self.status_code)


class FakeTrakt:
	"""Like Trakt: a renewal hands out a new token pair and retires the old one immediately."""
	def __init__(self, generation=0, renew_seconds=0.3):
		self.generation, self.renew_seconds = generation, renew_seconds
		self.lock = threading.Lock()
		self.renewals, self.refused, self.on_refused = 0, 0, None

	def token(self): return 'T%d' % self.generation
	def refresh(self): return 'R%d' % self.generation

	def post(self, url, json=None, headers=None, timeout=None):
		assert url.endswith('oauth/token'), url
		time.sleep(self.renew_seconds)
		with self.lock:
			if json.get('refresh_token') != self.refresh():
				self.refused += 1
				if self.on_refused: self.on_refused()
				return FakeResponse(400)
			self.generation += 1
			self.renewals += 1
			return FakeResponse(200, {'access_token': self.token(), 'refresh_token': self.refresh()})

	def get(self, url, params=None, headers=None, timeout=None):
		if (headers or {}).get('Authorization') == 'Bearer %s' % self.token(): return FakeResponse(200, {'user': 'ok'})
		return FakeResponse(401)


class TraktTokenRefreshTests(unittest.TestCase):
	def setUp(self):
		self.props, self.store, self.prompts, self.logs = {}, {}, [], []
		self.props_lock = threading.Lock()
		self.trakt = FakeTrakt()
		tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
		body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in FUNCTIONS]
		body += [n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, 'id', None) in CONSTANTS for t in n.targets)]
		missing = set(FUNCTIONS) - {n.name for n in body if isinstance(n, ast.FunctionDef)}
		self.assertFalse(missing, 'trakt_api.py lacks %s' % missing)
		test = self
		kodi_utils = types.SimpleNamespace(set_property=self.set_property)
		self.ns = {'json': json, 'os': os, 'random': random, 'threading': threading, 'time': time,
				   'requests': self.trakt, 'kodi_utils': kodi_utils,
				   'get_setting': self.get_setting, 'set_setting': self.set_setting,
				   'get_property': self.get_property, 'clear_property': self.clear_property,
				   'logger': lambda heading, line: test.logs.append(line), 'notification': lambda *a, **k: None,
				   'sleep': lambda ms: time.sleep(ms / 1000.0), 'sort_list': lambda *a: a[-1],
				   'xbmc_player': lambda: types.SimpleNamespace(isPlaying=lambda: False),
				   'confirm_dialog': lambda **kw: test.prompts.append(kw) or False,
				   'trakt_client': lambda: 'client-id', 'trakt_secret': lambda: 'client-secret'}
		exec(compile(ast.Module(body=body, type_ignores=[]), str(SOURCE), 'exec'), self.ns)
		settings_cache = types.ModuleType('caches.settings_cache')
		settings_cache.settings_cache = types.SimpleNamespace(get=self.db_get)
		caches = types.ModuleType('caches')
		caches.__path__ = []
		self.saved_modules = {k: sys.modules.get(k) for k in ('caches', 'caches.settings_cache')}
		sys.modules.update({'caches': caches, 'caches.settings_cache': settings_cache})
		self.addCleanup(self.restore_modules)
		self.save_login('T0', 'R0', time.time() - 60)    # an expired login, as on 2026-12-15

	def restore_modules(self):
		for k, v in self.saved_modules.items():
			if v is None: sys.modules.pop(k, None)
			else: sys.modules[k] = v

	# Fen's settings: a database plus a Window(10000) property copy shared by every process.
	def get_property(self, prop):
		with self.props_lock: return self.props.get(prop, '')

	def set_property(self, prop, value):
		with self.props_lock: self.props[prop] = value

	def clear_property(self, prop):
		with self.props_lock: self.props.pop(prop, None)

	def db_get(self, setting_id):
		value = self.store.get(setting_id.replace('fenlight.', ''))
		self.set_property('fenlight.%s' % setting_id.replace('fenlight.', ''), value)
		return value

	def get_setting(self, setting_id, fallback=''):
		return self.get_property(setting_id) or self.store.get(setting_id.replace('fenlight.', '')) or fallback

	def set_setting(self, setting_id, value):
		self.store[setting_id] = value
		self.set_property('fenlight.%s' % setting_id, value)

	def save_login(self, token, refresh, expires):
		self.set_setting('trakt.token', token)
		self.set_setting('trakt.refresh', refresh)
		self.set_setting('trakt.expires', str(expires))
		self.set_setting('trakt.user', 'someone')

	def run_concurrently(self, count, separate_processes):
		if separate_processes:
			# Each Kodi plugin call is its own Python process: only the shared window property protects them.
			class NoLock:
				def __enter__(self): return self
				def __exit__(self, *a): return False
			self.ns['_refresh_thread_lock'] = NoLock()
		results, start = [None] * count, threading.Barrier(count)
		def worker(i):
			start.wait()
			results[i] = self.ns['call_trakt']('users/settings')
		threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
		for t in threads: t.start()
		for t in threads: t.join(60)
		return results

	def assert_one_clean_renewal(self, results):
		self.assertEqual(results, [{'user': 'ok'}] * len(results))
		self.assertEqual(self.trakt.renewals, 1, 'the login must be renewed exactly once')
		self.assertEqual(self.trakt.refused, 0, 'no part of Fen may send a retired refresh token')
		self.assertEqual(self.store['trakt.token'], self.trakt.token())
		self.assertEqual(self.store['trakt.refresh'], self.trakt.refresh())
		self.assertGreater(float(self.store['trakt.expires']), time.time() + 80 * 86400)
		self.assertEqual(self.store['trakt.auth_state'], 'authorized')
		self.assertEqual(self.prompts, [], 'the user must not be asked to authorize Trakt')
		self.assertEqual(self.props.get('fenlight.trakt.refresh_lock'), None, 'the renewal lock must be released')

	def test_threads_of_one_process_renew_once(self):
		self.assert_one_clean_renewal(self.run_concurrently(6, separate_processes=False))

	def test_separate_processes_renew_once(self):
		self.assert_one_clean_renewal(self.run_concurrently(6, separate_processes=True))

	def test_refused_renewal_counts_when_another_part_renewed_meanwhile(self):
		# A process that did not wait for the lock renews first; ours is refused but must not log the user out.
		def other_process_renews():
			self.trakt.generation += 1
			self.save_login(self.trakt.token(), self.trakt.refresh(), time.time() + 7776000)
		self.trakt.on_refused = other_process_renews
		self.trakt.generation = 5                      # Trakt already moved past R0
		self.assertTrue(self.ns['trakt_refresh_token'](expired_at=float(self.store['trakt.expires'])))
		self.assertEqual(self.store['trakt.auth_state'], 'authorized')
		self.assertEqual(self.prompts, [])

	def test_401_after_a_renewal_elsewhere_retries_with_the_new_token(self):
		# The login was renewed by another process after this call read its token: retry, do not renew again.
		self.save_login('T0', 'R0', time.time() + 3600)
		self.trakt.generation = 1
		self.save_login('T1', 'R1', time.time() + 7776000)
		self.assertTrue(self.ns['trakt_refresh_token'](used_token='T0'))
		self.assertEqual(self.trakt.renewals, 0)

	def test_really_revoked_login_still_asks_to_authorize(self):
		self.trakt.generation = 9                      # the stored refresh token is dead and nobody renewed
		self.assertIsNone(self.ns['call_trakt']('users/settings'))
		self.assertEqual(self.store['trakt.auth_state'], 'authorization_expired')
		self.assertEqual(len(self.prompts), 1)
		self.assertEqual(self.props.get('fenlight.trakt.refresh_lock'), None)

	def test_stale_lock_from_a_dead_process_is_taken_over(self):
		self.set_property('fenlight.trakt.refresh_lock', '%s|dead.process' % (time.time() - 120))
		self.assertEqual(self.ns['call_trakt']('users/settings'), {'user': 'ok'})
		self.assertEqual(self.trakt.renewals, 1)


if __name__ == '__main__':
	unittest.main()
