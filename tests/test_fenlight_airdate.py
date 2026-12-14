"""Releases named by air date (The.Daily.Show.2026.12.09...), without Kodi.

Ported from Umbrella 6.7.95: a dated file with no SxxEyy marker matches only the episode
whose own TMDb air date is that day.
"""
import ast
import re
import unittest
from pathlib import Path
from string import printable
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
DAILY = 'The.Daily.Show.2026.12.09.Terence.Tao.1080p.WEB.h264-EDITH.mkv'


def load(path, names, namespace):
	tree = ast.parse(path.read_text(encoding='utf-8'))
	nodes = [node for node in tree.body
			 if (isinstance(node, ast.FunctionDef) and node.name in names)
			 or (isinstance(node, ast.Assign) and any(getattr(target, 'id', '') in names for target in node.targets))]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
	return namespace


class AirdateFilterTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		# check_title swallows any error and accepts the release, so every helper it calls must be loaded.
		ns = load(ROOT / 'modules/source_utils.py', ('seas_ep_filter', 'check_title', '_printable_title', 'strip_non_ascii_and_unprintable', 'UNWANTED_TAGS'),
				  {'re': re, 'unquote': unquote, 'string': str, 'printable': printable})
		cls.match = staticmethod(ns['seas_ep_filter'])
		cls.check_title = staticmethod(ns['check_title'])

	def test_dated_file_matches_only_its_own_air_date(self):
		self.assertTrue(self.match(31, 40, DAILY, premiered='2026-12-09'))
		self.assertFalse(self.match(31, 41, DAILY, premiered='2026-12-10'))
		for name in ('The Daily Show 2026-12-09 Terence Tao 1080p.mkv', 'the_daily_show_2026_12_09_720p.mp4'):
			with self.subTest(name=name):
				self.assertTrue(self.match(31, 40, name, premiered='2026-12-09'))

	def test_dated_file_without_episode_air_date_matches_nothing(self):
		# Before: "2026.12.09" read as episode 12 or 9 of any season.
		for season, episode in ((31, 9), (31, 12), (26, 12), (12, 9), (31, 40)):
			with self.subTest(season=season, episode=episode):
				self.assertFalse(self.match(season, episode, DAILY))
		self.assertFalse(self.match(31, 12, DAILY, premiered='not a date'))
		self.assertFalse(self.match(31, 12, DAILY, premiered='2026-02-30'))

	def test_explicit_marker_still_wins_over_a_date(self):
		name = 'Show.S31E40.2026.12.09.1080p.mkv'
		self.assertTrue(self.match(31, 40, name, premiered='2026-01-01'))
		self.assertFalse(self.match(31, 41, name, premiered='2026-12-09'))

	def test_parent_folder_date_decides_nothing(self):
		self.assertTrue(self.match(1, 5, 'Show.2026.12.09.Pack/Show.S01E05.1080p.mkv'))
		self.assertFalse(self.match(1, 9, 'Show.2026.12.09.Pack/Show.S01E05.1080p.mkv'))
		self.assertFalse(self.match(1, 12, 'Show.2026.12.09.Pack/Show.S01E05.1080p.mkv'))

	def test_split_and_return_match(self):
		self.assertEqual('2026.12.09', self.match(31, 40, DAILY, return_match=True, premiered='2026-12-09'))
		self.assertTrue(self.match(31, 40, DAILY, split=True, premiered='2026-12-09').startswith('.terence.tao'))
		with self.assertRaises(ValueError): self.match(31, 41, DAILY, return_match=True, premiered='2026-12-10')

	def test_check_title_accepts_dated_release_for_the_right_show(self):
		self.assertTrue(self.check_title('The Daily Show', DAILY, [], '1996', 31, 40, premiered='2026-12-09'))
		self.assertFalse(self.check_title('The Daily Show', DAILY, [], '1996', 31, 41, premiered='2026-12-10'))
		self.assertFalse(self.check_title('The Nightly Show', DAILY, [], '1996', 31, 40, premiered='2026-12-09'))

	def test_numbered_names_unchanged(self):
		self.assertTrue(self.match(5, 1, 'Ray.Donovan.S05E01.1080p.mkv', premiered='2026-12-09'))
		self.assertFalse(self.match(5, 2, 'Ray.Donovan.S05E01.1080p.mkv', premiered='2026-12-09'))
		self.assertTrue(self.match(2, 3, 'Show.2x03.mkv'))


class AirdateTorBoxTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.globals = {'re': re, 'unquote': unquote, 'string': str, 'extensions': ('.mkv', '.mp4'),
					   'subtitle_extensions': ('.srt', '.ass', '.ssa', '.vtt', '.sub'),
					   'enabled_debrids_check': lambda provider: True, 'filter_by_name': lambda provider: True,
					   'get_aliases_titles': lambda aliases: aliases, 'clean_file_name': lambda title: title,
					   'check_title': lambda *args, **kwargs: False, 'get_file_info': lambda **kwargs: ('SD', ''),
					   'release_info_format': lambda name: name, 'internal_results': lambda *args: None,
					   'torbox_usenet_search_enabled': lambda *args: False,
					   'cloud_item_is_playable': lambda item: bool(item.get('download_finished') or item.get('cached'))}
		load(ROOT / 'modules/source_utils.py', ('clean_title', 'seas_ep_filter'), cls.globals)
		load(ROOT / 'modules/utils.py', ('normalize',), cls.globals)
		tree = ast.parse((ROOT / 'scrapers/tb_cloud.py').read_text(encoding='utf-8'))
		node = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'source')
		exec(compile(ast.Module(body=[node], type_ignores=[]), 'tb_cloud.py', 'exec'), cls.globals)
		cls.source = cls.globals['source']

	def scraper(self, episode, premiered):
		class Empty:
			def __getattr__(self, name): return lambda *args: {'data': []}
		self.globals['TorBox'] = Empty()
		scraper = self.source()
		scraper.results({'media_type': 'episode', 'title': 'The Daily Show', 'year': 1996, 'season': 31, 'episode': episode,
						 'ep_name': 'Terence Tao', 'aliases': [], 'premiered': premiered})
		return scraper

	def test_usenet_search_keeps_dated_release_for_its_day(self):
		self.assertEqual('episode', self.scraper(40, '2026-12-09')._episode_result_type(DAILY))
		self.assertEqual('', self.scraper(41, '2026-12-10')._episode_result_type(DAILY))
		self.assertEqual('', self.scraper(40, None)._episode_result_type(DAILY))

	def test_cloud_file_named_by_date_matches(self):
		scraper = self.scraper(40, '2026-12-09')
		self.assertTrue(scraper._cloud_episode_matches(DAILY, folder_name='The.Daily.Show.2026.12.09.Terence.Tao.1080p.WEB.h264-EDITH'))
		self.assertFalse(self.scraper(12, '2026-03-12')._cloud_episode_matches(DAILY, folder_name='The.Daily.Show.2026.12.09'))


class ExternalScraperDataTests(unittest.TestCase):
	def test_external_scrapers_receive_the_episode_air_date(self):
		text = (ROOT / 'scrapers/external.py').read_text(encoding='utf-8')
		self.assertIn("if info.get('premiered'): self.data['premiered'] = info['premiered']", text)
		sources = (ROOT / 'modules/sources.py').read_text(encoding='utf-8')
		# Only the episode's own date: meta['premiered'] is the show's premiere when the episode lookup fails.
		self.assertIn("'premiered': self.get_episode_premiered()", sources)
		self.assertIn("self.episode_premiered = episode_data.get('premiered') or None", sources)


if __name__ == '__main__':
	unittest.main()
