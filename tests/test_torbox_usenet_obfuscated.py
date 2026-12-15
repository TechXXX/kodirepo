"""TorBox Usenet episode resolve with scrambled file names, without Kodi or a TorBox account.

Dexter: Resurrection S02E07 (2026-12-15): the NZBs Dexter.Resurrection.S02E07.Game.On.2160p.ATV.WEB-DL...-FLUX and
dexter.resurrection.s02e07.2160p.web.h265-cakes were cached on TorBox, but each held one video file named like
8usEYk14jarSwMIpWBX5jubByReNjgpS.mkv. Fen looked for S02E07 in that file name and threw both away.
"""
import ast
import re
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
UTILS = ('seas_ep_filter', 'is_multi_episode', 'multi_episode_span', 'EPISODE_MARKER_PATTERN', 'string', 'EXTRAS')


def load_functions(path, names, namespace):
	tree = ast.parse(path.read_text(encoding='utf-8'))
	nodes = [node for node in tree.body
			 if (isinstance(node, ast.FunctionDef) and node.name in names)
			 or (isinstance(node, ast.Assign) and any(getattr(target, 'id', '') in names for target in node.targets))]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
	return namespace


class ObfuscatedUsenetEpisodeTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		utils = load_functions(ROOT / 'modules/source_utils.py', UTILS, {'re': re, 'string': str, 'unquote': unquote})
		source = (ROOT / 'apis/torbox_api.py').read_text(encoding='utf-8')
		node = next(n for n in ast.parse(source).body if isinstance(n, ast.ClassDef) and n.name == 'TorBoxAPI')
		cls.logs = []
		cls.namespace = {'re': re, 'Thread': None, 'logger': lambda name, line: cls.logs.append(line),
						 'get_setting': lambda *args: '0', 'supported_video_extensions': lambda: ('.mkv', '.mp4'),
						 'seas_ep_filter': utils['seas_ep_filter'], 'is_multi_episode': utils.get('is_multi_episode', lambda *a: False),
						 'EXTRAS': utils.get('EXTRAS', ())}
		exec(compile(ast.Module(body=[node], type_ignores=[]), 'torbox_api.py', 'exec'), cls.namespace)
		cls.api_class = cls.namespace['TorBoxAPI']

	def resolve(self, release_name, files, season=2, episode=7):
		api = self.api_class.__new__(self.api_class)
		api.create_usenet_transfer = lambda link, name, nzb_bytes=None: 3464218
		api._queue_temporary_transfer = lambda *a, **k: None
		api.cleanup_temporary_transfer = lambda *a: None
		api._usenet_transfer_video_files = lambda usenet_id, extensions: [
			{'filename': name, 'size': size, 'url': 'file-%d' % i} for i, (name, size) in enumerate(files)]
		api.unrestrict_usenet = lambda file_key: 'https://cdn.example/%s' % file_key
		self.namespace['Thread'] = lambda target, args: type('T', (), {'start': lambda self: target(*args)})()
		self.logs.clear()
		return api.resolve_usenet_search('https://nzb.example/get', release_name, 'Dexter: Resurrection', season, episode)

	def test_single_scrambled_file_in_the_right_episode_nzb_plays(self):
		self.assertEqual(self.resolve('Dexter.Resurrection.S02E07.Game.On.2160p.ATV.WEB-DL.DDP5.1.Atmos.DV.HDR.H.265-FLUX',
									  [('8usEYk14jarSwMIpWBX5jubByReNjgpS.mkv', 10556698849)]), 'https://cdn.example/file-0')
		self.assertTrue(any('accepted obfuscated file' in line for line in self.logs))

	def test_named_files_still_pick_the_episode(self):
		self.assertEqual(self.resolve('Dexter.Resurrection.S02E07.1080p.WEB.H264-GROUP',
									  [('Dexter.Resurrection.S02E07.1080p.WEB.H264-GROUP.mkv', 3935802562)]), 'https://cdn.example/file-0')

	def test_scrambled_pack_is_not_guessed(self):
		# Several scrambled files: no way to tell which is S02E07.
		self.assertIsNone(self.resolve('Dexter.Resurrection.S02.2160p.WEB.H265-GROUP',
									   [('a8sd7f6a8sd7f6.mkv', 6000000000), ('q9w8e7r6t5y4.mkv', 6100000000)]))

	def test_single_file_named_for_another_episode_is_rejected(self):
		self.assertIsNone(self.resolve('Dexter.Resurrection.S02E07.1080p.WEB.H264-GROUP',
									   [('Dexter.Resurrection.S02E06.1080p.WEB.H264-GROUP.mkv', 3900000000)]))

	def test_scrambled_file_in_another_episodes_nzb_is_rejected(self):
		self.assertIsNone(self.resolve('Dexter.Resurrection.S02E06.2160p.WEB.H265-cakes', [('ONvmgYx4gaPexFzIlDW4olQMw71e5pKH.mkv', 6552381276)]))


if __name__ == '__main__':
	unittest.main()
