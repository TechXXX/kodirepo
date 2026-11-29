"""Fen Light Patched episode filter and multi-episode handling, without Kodi."""
import ast
import re
import types
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib/modules'


def load(path, names, namespace):
	tree = ast.parse(path.read_text(encoding='utf-8'))
	nodes = [node for node in tree.body
			 if (isinstance(node, ast.FunctionDef) and node.name in names)
			 or (isinstance(node, ast.Assign) and any(getattr(target, 'id', '') in names for target in node.targets))]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
	return namespace


class EpisodeFilterTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.ns = load(ROOT / 'source_utils.py', ('seas_ep_filter', 'multi_episode_span', 'is_multi_episode', 'EPISODE_MARKER_PATTERN'),
					  {'re': re, 'unquote': unquote, 'string': str})
		cls.match = staticmethod(cls.ns['seas_ep_filter'])

	def test_audio_tag_no_longer_matches_another_episode(self):
		# Ray Donovan S05E01 (2026-11-29): every file of the NTb pack has "DDP5.1", which
		# read as season 5 episode 1, so the largest episode of the pack played.
		pack = ['Ray.Donovan.S05E%02d.Title.1080p.AMZN.WEBRip.DDP5.1.x264-NTb.mkv' % episode for episode in range(1, 13)]
		self.assertEqual([pack[0]], [name for name in pack if self.match(5, 1, name)])
		self.assertEqual([pack[5]], [name for name in pack if self.match(5, 6, name)])
		self.assertFalse(self.match(7, 1, 'Show.S07E03.1080p.AMZN.WEB-DL.DDP7.1.H.264.mkv'))
		self.assertFalse(self.match(2, 0, 'Show.S02E01.1080p.WEB-DL.AAC2.0.H.264.mkv'))

	def test_multi_episode_file_counts_only_for_its_first_episode(self):
		for name in ('Show.S05E01E02.1080p.WEB.mkv', 'MobLand.2025.S01.e01.e02.e03.1080p.WEB-DL', 'Show.S05E01-E03.1080p.mkv', 'Show.S05E01-02.1080p.mkv'):
			with self.subTest(name=name):
				season = 1 if 'MobLand' in name else 5
				self.assertTrue(self.match(season, 1, name))
				self.assertFalse(self.match(season, 2, name))

	def test_names_without_an_episode_marker_are_judged_as_before(self):
		self.assertTrue(self.match(5, 1, 'Show.5.1.Title.mkv'))
		self.assertTrue(self.match(5, 1, 'Show.Season.5.Episode.1.mkv'))
		self.assertTrue(self.match(5, 1, 'Show.5x01.Title.720p.mkv'))
		self.assertTrue(self.match(1, 13, 'UFC.13.Event.1997.WEBRip.H264-Wiz.mp4'))
		self.assertTrue(self.match(1, 13, 'Tracker.S01E13.The.Storm.1080p.mkv'))
		self.assertTrue(self.match(7, 8, 'True-Blood-S07E08-1080p-HDTV-.G2G..mp4'))

	def test_only_the_file_name_is_read_for_the_marker(self):
		self.assertTrue(self.match(1, 2, 'Show.S01E01-E08.Pack/Show.S01E02.1080p.mkv'))
		self.assertFalse(self.match(1, 3, 'Show.S01E01-E08.Pack/Show.S01E02.1080p.mkv'))

	def test_match_text_for_another_episode_raises_like_no_match(self):
		with self.assertRaises(ValueError):
			self.match(5, 1, 'Ray.Donovan.S05E12.Bob.1080p.DDP5.1.mkv', return_match=True)
		self.assertEqual('s05e01.', self.match(5, 1, 'Ray.Donovan.S05E01.Abby.1080p.DDP5.1.mkv', return_match=True))

	def test_multi_episode_span_for_files_and_torrent_names(self):
		span = self.ns['multi_episode_span']
		self.assertEqual((5, 1, 2), span('Show.S05E01E02.1080p.mkv'))
		self.assertEqual((1, 1, 3), span('MobLand.2025.S01.e01.e02.e03.1080p', release=True))
		self.assertEqual((1, 1, 8), span('Crystal.Lake.(2026).Season.1.(S01E01-E08).(1080p)'))
		# A range in a torrent name is a pack of separate files.
		self.assertIsNone(span('Crystal.Lake.(2026).Season.1.(S01E01-E08).(1080p)', release=True))
		self.assertEqual((5, 1, 2), span('Show.S05E01-E02.1080p.WEB.h264-GRP.mkv', release=True))
		for name in ('Vikings-S01E01-1920x1080-HD.mp4', 'Mad-Men-S07E06-720p-HDTV-x264-1c.m4v', 'Show.S05E01.1080p', 'Show.S05.1080p.Pack'):
			with self.subTest(name=name):
				self.assertIsNone(span(name))


class MultiEpisodeSortTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		ns = load(ROOT / 'source_utils.py', ('multi_episode_span', 'is_multi_episode', 'EPISODE_MARKER_PATTERN'), {'re': re, 'unquote': unquote})
		ns['logs'] = []
		ns['logger'] = lambda _name, line: ns['logs'].append(line)
		tree = ast.parse((ROOT / 'sources.py').read_text(encoding='utf-8'))
		sources = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Sources')
		method = next(node for node in sources.body if isinstance(node, ast.FunctionDef) and node.name == 'sort_multi_episode_last')
		exec(compile(ast.Module(body=[method], type_ignores=[]), 'sources.py', 'exec'), ns)
		cls.ns = ns

	def order(self, season, episode, listed, names):
		stub = types.SimpleNamespace(media_type='episode', season_episode_numbers=listed,
									 get_season=lambda: season, get_episode=lambda: episode)
		return [item['name'] for item in self.ns['sort_multi_episode_last'](stub, [{'name': name} for name in names])]

	def test_combined_file_goes_last_and_range_packs_keep_their_place(self):
		names = ['MobLand.2025.S01.e01.e02.e03.1080p.WEB-DL.H.264.Dual.YG', 'MobLand.S01E01.Stick.or.Twist.2160p.PMTP.WEB-DL-FLUX',
				 'MobLand.S01.1080p.Pack', 'MobLand.S01E01-E10.1080p.Pack']
		self.assertEqual(names[1:] + names[:1], self.order(1, 1, set(range(1, 11)), names))

	def test_combined_file_keeps_its_place_when_tmdb_lists_it_as_one_episode(self):
		# Abbott Elementary S03E01 "Career Day (1) / Career Day (2)": TMDB has no E02.
		names = ['Abbott.Elementary.S03E01E02.1080p.AMZN.WEB-DL.DDP5.1.H.264-NTb', 'Abbott.Elementary.S03.1080p.AMZN.WEB-DL.DDP5.1.H.264-NTb']
		self.assertEqual(names, self.order(3, 1, {1, 3, 4, 5}, names))
		self.assertEqual(names[::-1], self.order(3, 1, {1, 2, 3, 4, 5}, names))
		self.assertEqual(names[::-1], self.order(3, 1, None, names))


if __name__ == '__main__':
	unittest.main()
