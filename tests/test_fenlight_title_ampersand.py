"""Titles with an ampersand, without Kodi.

Release groups usually drop the "&": Hansel & Gretel's Halloween (2026) is on NZBGeek only as
Hansel.Gretels.Halloween.2026.1080p.WEBRip.HEVC.10bit.AAC5.1-LuCY. Fen read the title as
hansel.and.gretels.halloween and threw that release away, so the film found no sources.
"""
import ast
import re
import unittest
from pathlib import Path
from string import printable
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'


def load(path, names, namespace):
	tree = ast.parse(path.read_text(encoding='utf-8'))
	nodes = [node for node in tree.body
			 if (isinstance(node, ast.FunctionDef) and node.name in names)
			 or (isinstance(node, ast.Assign) and any(getattr(target, 'id', '') in names for target in node.targets))]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
	return namespace


class AmpersandTitleTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		# check_title swallows any error and accepts the release, so the rejections below prove it ran.
		ns = load(ROOT / 'modules/source_utils.py', ('seas_ep_filter', 'check_title', '_printable_title', 'strip_non_ascii_and_unprintable', 'UNWANTED_TAGS'),
				  {'re': re, 'unquote': unquote, 'string': str, 'printable': printable})
		cls.check_title = staticmethod(ns['check_title'])

	def movie(self, release, title="Hansel & Gretel's Halloween", year='2026'):
		return self.check_title(title, release, [], year, None, None)

	def test_release_without_the_ampersand_matches(self):
		self.assertTrue(self.movie('Hansel.Gretels.Halloween.2026.1080p.WEBRip.HEVC.10bit.AAC5.1-LuCY'))
		self.assertTrue(self.movie('Hansel Gretels Halloween 2026 720p WEB h264'))

	def test_releases_that_keep_or_spell_out_the_ampersand_still_match(self):
		self.assertTrue(self.movie("Hansel & Gretel's Halloween (2026) [1080p] [WEBRip] [5.1] [YTS.MX]"))
		self.assertTrue(self.movie('Hansel.and.Gretels.Halloween.2026.1080p.WEB.H264-GROUP'))

	def test_other_films_are_still_rejected(self):
		self.assertFalse(self.movie('Hansel.Gretel.Witch.Hunters.2026.1080p.WEB.H264-GROUP'))
		self.assertFalse(self.movie('Gretels.Halloween.2026.1080p.WEB.H264-GROUP'))
		self.assertFalse(self.movie('Hansel.Gretels.Halloween.2025.1080p.WEB.H264-GROUP'))

	def test_leading_ampersand_is_not_dropped(self):
		# "& Juliet" must not match a film called "Juliet".
		self.assertFalse(self.movie('Juliet.2024.1080p.WEB-X', title='& Juliet', year='2024'))
		self.assertTrue(self.movie('And.Juliet.2024.1080p.WEB-X', title='& Juliet', year='2024'))

	def test_commas_are_ignored(self):
		self.assertTrue(self.check_title('Love, Death & Robots', 'Love.Death.Robots.S01E01.1080p.WEB-X', [], '2019', 1, 1))
		self.assertFalse(self.check_title('Love, Death & Robots', 'Love.Death.S01E01.1080p.WEB-X', [], '2019', 1, 1))

	def test_titles_without_an_ampersand_are_unchanged(self):
		self.assertTrue(self.check_title('How to Rob a Bank', 'How.to.Rob.a.Bank.2026.1080P.WEB.H264-POKE', [], '2026', None, None))
		self.assertFalse(self.check_title('How to Rob a Bank', 'How.to.Rob.a.Bank.Again.2026.1080P.WEB.H264-POKE', [], '2026', None, None))

	def test_episode_of_a_show_with_an_ampersand(self):
		self.assertTrue(self.check_title('Law & Order', 'Law.Order.S24E05.1080p.WEB.h264-ETHEL', [], '1990', 24, 5))
		self.assertFalse(self.check_title('Law & Order', 'Law.Order.SVU.S24E05.1080p.WEB.h264-ETHEL', [], '1990', 24, 5))


if __name__ == '__main__':
	unittest.main()
