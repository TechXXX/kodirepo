"""Temporary TorBox transfer cleanup without Kodi or a TorBox account."""
import ast
import sqlite3
import tempfile
import unittest
import unittest.mock
from hashlib import sha256
from pathlib import Path
from time import time


SOURCE = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib/apis/torbox_api.py'
MOVIE_FILES = {}
exec(compile((SOURCE.parents[1] / 'modules/movie_files.py').read_text(encoding='utf-8'), 'movie_files.py', 'exec'), MOVIE_FILES)


class ImmediateThread:
	def __init__(self, target, args):
		self.target, self.args = target, args

	def start(self):
		self.target(*self.args)


class TorBoxCleanupTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		tree = ast.parse(SOURCE.read_text(encoding='utf-8'))
		node = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'TorBoxAPI')
		cls.logs, cls.sleeps = [], []
		cls.namespace = {'time': time, 'Thread': ImmediateThread, 'sha256': sha256,
					 'logger': lambda name, line: cls.logs.append(line),
					 'sleep': lambda ms: cls.sleeps.append(ms),
					 'download': 'torrents/requestdl',
					 'get_setting': lambda *args: '0',
					 'supported_video_extensions': lambda: ('.mkv',),
					 'EXTRAS': (),
					 'seas_ep_filter': lambda *args, **kwargs: True,
					 'is_multi_episode': lambda *args, **kwargs: False,
					 'pick_movie_files': MOVIE_FILES['pick_movie_files']}
		exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'), cls.namespace)
		cls.api_class = cls.namespace['TorBoxAPI']

	def setUp(self):
		self.tempdir = tempfile.TemporaryDirectory()
		self.addCleanup(self.tempdir.cleanup)
		path = Path(self.tempdir.name) / 'maincache.db'
		self.namespace['connect_database'] = lambda name: sqlite3.connect(path, isolation_level=None)
		self.api = self.api_class.__new__(self.api_class)
		self.api.token = 'test-token'
		self.api.clear_user_cloud_cache = lambda: True
		self.logs.clear()
		self.sleeps.clear()

	def pending(self):
		with self.namespace['connect_database']('maincache_db') as db:
			try: return db.execute('SELECT kind, transfer_id, attempts FROM torbox_cleanup').fetchall()
			except sqlite3.OperationalError: return []

	def test_failed_delete_is_retried_and_manual_items_are_untouched(self):
		called = []
		def delete(transfer_id):
			called.append(transfer_id)
			return {'success': len(called) > 1}
		self.api.delete_torrent = delete
		self.api._queue_temporary_transfer('torrent', 10)
		self.assertFalse(self.api.cleanup_temporary_transfer('torrent', 10))
		self.assertEqual([('torrent', 10, 1)], self.pending())
		with self.namespace['connect_database']('maincache_db') as db:
			db.execute('UPDATE torbox_cleanup SET retry_at=0')
		other_account = self.api_class.__new__(self.api_class)
		other_account.token = 'other-token'
		self.assertEqual(0, other_account.retry_pending_cleanup())
		self.assertEqual([10], called)
		self.assertEqual(1, self.api.retry_pending_cleanup())
		self.assertEqual([], self.pending())
		self.assertEqual([10, 10], called)

	def test_usenet_early_return_still_deletes_transfer(self):
		deleted = []
		self.api.create_usenet_transfer = lambda *args: 20
		self.api._usenet_transfer_video_files = lambda *args: []
		self.api._debug_usenet_files = lambda *args: ''
		self.api.delete_usenet = lambda transfer_id: deleted.append(transfer_id) or {'success': True}
		self.assertIsNone(self.api.resolve_usenet_search('nzb', 'release', 'Show', 1, 1))
		self.assertEqual([20], deleted)
		self.assertEqual([], self.pending())

	def test_torrent_early_return_still_deletes_transfer(self):
		deleted = []
		self.api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 30}}
		self.api.torrent_info = lambda *args: {'data': {'files': []}}
		self.api.delete_torrent = lambda transfer_id: deleted.append(transfer_id) or {'success': True}
		self.assertIsNone(self.api.resolve_magnet('magnet', 'hash', False, 'Show', 1, 1))
		self.assertEqual([30], deleted)
		self.assertEqual([], self.pending())

	def test_intentionally_stored_transfer_is_not_deleted(self):
		deleted = []
		self.api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 40}}
		self.api.torrent_info = lambda *args: {'data': {'files': [{'id': 1, 'short_name': 'Show.S01E01.mkv', 'size': 10}]}}
		self.api.unrestrict_link = lambda *args: 'https://example.invalid/video'
		self.api.delete_torrent = lambda transfer_id: deleted.append(transfer_id) or {'success': True}
		self.assertEqual('https://example.invalid/video', self.api.resolve_magnet('magnet', 'hash', True, 'Show', 1, 1))
		self.assertEqual([], deleted)
		self.assertEqual([], self.pending())

	def test_cached_torrent_waits_briefly_for_file_list_and_link(self):
		# Miss Scarlet S01E01: TorBox answered without files right after createtorrent, then played 80s later.
		info = [{'success': True, 'data': None},
				{'success': True, 'data': {'files': [{'id': 1, 'short_name': 'Show.S01E01.mkv', 'size': 10}]}}]
		links = [{'success': False, 'error': 'DOWNLOAD_NOT_READY'}, {'success': True, 'data': 'https://example.invalid/video'}]
		self.api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 50}}
		self.api.torrent_info = lambda *args: info.pop(0)
		self.api._get = lambda *args, **kwargs: links.pop(0)
		self.api.delete_torrent = lambda transfer_id: {'success': True}
		self.assertEqual('https://example.invalid/video', self.api.resolve_magnet('magnet', 'hash', False, 'Show', 1, 1))
		self.assertEqual([700, 700], self.sleeps)
		self.assertTrue(any('file list ready after retry' in line for line in self.logs))
		self.assertTrue(any('download link ready after retry' in line for line in self.logs))

	def test_failed_resolve_logs_step_and_reason_without_token(self):
		deleted = []
		self.api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 60}}
		self.api.torrent_info = lambda *args: {'data': {'files': [{'id': 1, 'short_name': 'Show.S01E01.mkv', 'size': 10}]}}
		def broken_get(*args, **kwargs): raise ValueError('timeout for token=test-token')
		self.api._get = broken_get
		self.api.delete_torrent = lambda transfer_id: deleted.append(transfer_id) or {'success': True}
		self.assertIsNone(self.api.resolve_magnet('magnet', 'hash', False, 'Show', 1, 1))
		self.assertEqual([60], deleted)
		failure = [line for line in self.logs if 'TorBox resolve failed' in line]
		self.assertEqual(1, len(failure))
		self.assertIn('step=requestdl', failure[0])
		self.assertIn('ValueError', failure[0])
		self.assertNotIn('test-token', failure[0])

	def test_rejected_magnet_logs_torbox_error(self):
		self.api.add_magnet = lambda *args: {'success': False, 'error': 'ACTIVE_LIMIT', 'detail': 'Too many active torrents'}
		self.assertIsNone(self.api.resolve_magnet('magnet', 'hash', False, 'Show', 1, 1))
		self.assertTrue(any('step=add_magnet' in line and 'ACTIVE_LIMIT' in line for line in self.logs))

	def test_pack_prefers_the_single_episode_file_over_a_bigger_combined_one(self):
		import re
		from urllib.parse import unquote
		utils = SOURCE.parents[1] / 'modules/source_utils.py'
		tree = ast.parse(utils.read_text(encoding='utf-8'))
		real = {'re': re, 'unquote': unquote, 'string': str}
		nodes = [node for node in tree.body
				 if (isinstance(node, ast.FunctionDef) and node.name in ('seas_ep_filter', 'multi_episode_span', 'is_multi_episode'))
				 or (isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == 'EPISODE_MARKER_PATTERN' for t in node.targets))]
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(utils), 'exec'), real)
		files = [{'id': 1, 'short_name': 'Show.S05E01E02.1080p.DDP5.1.mkv', 'size': 9000},
				 {'id': 2, 'short_name': 'Show.S05E01.1080p.DDP5.1.mkv', 'size': 4000},
				 {'id': 3, 'short_name': 'Show.S05E12.1080p.DDP5.1.mkv', 'size': 9999}]
		requested = []
		self.api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 70}}
		self.api.torrent_info = lambda *args: {'data': {'files': files}}
		self.api.unrestrict_link = lambda key: requested.append(key) or 'https://example.invalid/video'
		self.api.delete_torrent = lambda transfer_id: {'success': True}
		with unittest.mock.patch.dict(self.namespace, {'seas_ep_filter': real['seas_ep_filter'], 'is_multi_episode': real['is_multi_episode']}):
			self.assertEqual('https://example.invalid/video', self.api.resolve_magnet('magnet', 'hash', False, 'Show', 5, 1))
		# Not the bigger combined E01E02 file, and not E12 through its "DDP5.1" audio tag.
		self.assertEqual(['70,2'], requested)

	def _resolve_movie(self, files, title, year, aliases=None):
		requested = []
		self.api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 80}}
		self.api.torrent_info = lambda *args: {'data': {'files': [{'id': index, 'short_name': name, 'size': size} for index, (name, size) in enumerate(files, 1)]}}
		self.api.unrestrict_link = lambda key: requested.append(key) or 'https://example.invalid/video'
		self.api.delete_torrent = lambda transfer_id: {'success': True}
		url = self.api.resolve_magnet('magnet', 'hash', False, title, None, None, year=year, aliases=aliases)
		return url, requested

	def test_movie_in_a_collection_plays_its_own_file_not_the_biggest(self):
		url, requested = self._resolve_movie([('The.Matrix.1999.1080p.mkv', 9000), ('The.Matrix.Reloaded.2003.1080p.mkv', 9500),
											  ('The.Matrix.Revolutions.2003.1080p.mkv', 9900)], 'The Matrix', 1999)
		self.assertEqual(['80,1'], requested)
		self.assertTrue(any('picked movie file by name' in line and 'The.Matrix.1999' in line for line in self.logs))

	def test_torrent_holding_only_other_films_is_skipped(self):
		# Apt Pupil (1998) via Torrentio file 12 of an N0DS13 torrent: The Good Son (1993).
		url, requested = self._resolve_movie([('The.Good.Son.1993.1080p.BluRay.x265.AAC.Stereo-N0DS13.mkv', 8600),
											  ('Se7en.1995.1080p.BluRay.x265-N0DS13.mkv', 7000)], 'Apt Pupil', 1998)
		self.assertIsNone(url)
		self.assertEqual([], requested)
		self.assertTrue(any('reason=other_film' in line and 'The.Good.Son.1993' in line for line in self.logs))

	def test_translated_title_still_plays(self):
		url, requested = self._resolve_movie([('The.Good.Son.1993.1080p.mkv', 8600), ('Sposobnyi.Uchenik.1998.DUAL.BDRip.mkv', 1400)], 'Apt Pupil', 1998)
		self.assertEqual(['80,2'], requested)
		url, requested = self._resolve_movie([('Alien.Romulus.2024.2160p.mkv', 30000), ('Gladiador 4Kremux2160.descargas2020.org.mkv', 20000)],
											 'Gladiator', 2000, aliases=['Gladiador'])
		self.assertEqual(['80,2'], requested)

	def test_single_video_of_another_film_is_skipped(self):
		url, requested = self._resolve_movie([('The.Good.Son.1993.1080p.BluRay.x265.AAC.Stereo-N0DS13.mkv', 8600)], 'Apt Pupil', 1998)
		self.assertIsNone(url)
		self.assertEqual([], requested)
		self.assertTrue(any('reason=other_film' in line and 'videos=1' in line for line in self.logs))

	def test_single_video_with_a_foreign_name_still_plays(self):
		url, requested = self._resolve_movie([('Sposobnyi.Uchenik.1998.DUAL.BDRip.mkv', 1400)], 'Apt Pupil', 1998)
		self.assertEqual(['80,1'], requested)


if __name__ == '__main__':
	unittest.main()
