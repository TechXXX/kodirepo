"""Context menu order and names, without Kodi.

Scrape Usenet arrived in 2.0.180, after the context menu editor (2.0.170), and was never added to
its catalog: the editor did not list it, and once you saved an order it sank to the bottom of the menu.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
sys.path.insert(0, str(ROOT))

from modules import context_menu_layout as layout  # noqa: E402

MEDIA_INDEXERS = ('movies.py', 'tvshows.py', 'seasons.py', 'episodes.py')


def menu(*keys):
	return [('[B]%s[/B]' % key, 'action:%s' % key) for key in keys]


def labels(items):
	return [re.sub(r'\[/?B\]', '', label) for label, action in items]


class ContextMenuLayoutTests(unittest.TestCase):
	def setUp(self):
		layout._parsed.update({'raw': None, 'rank': {}, 'names': {}})

	def test_every_media_menu_item_is_in_the_catalog(self):
		found = set()
		for name in MEDIA_INDEXERS:
			text = (ROOT / 'indexers' / name).read_text(encoding='utf-8')
			for label in re.findall(r"\(\('\[B\]([^'%]+?)(?: %s)?\[/B\]'", text):
				found.add(label.strip())
		missing = sorted(i for i in found if layout.item_key('[B]%s[/B]' % i) is None)
		self.assertEqual(missing, [], 'Add these to CATALOG in context_menu_layout.py')
		self.assertIn('Scrape Usenet', found)

	def test_scrape_usenet_defaults_after_select_source_in_an_older_saved_order(self):
		saved = [k for k in layout.CATALOG_KEYS if k != 'Scrape Usenet']
		saved.insert(0, saved.pop(saved.index('Options')))
		order = layout.full_order(saved)
		self.assertEqual(order.index('Scrape Usenet'), order.index('Select Source') + 1)
		self.assertEqual(order[0], 'Options')

	def test_scrape_usenet_follows_the_saved_order(self):
		raw = '{"order":["Scrape Usenet","Extras","Options"]}'
		items = menu('Extras', 'Rescrape & Select Source', 'Select Source', 'Scrape Usenet', 'Options')
		self.assertEqual(labels(layout.apply_layout(items, raw))[0], 'Scrape Usenet')

	def test_scrape_usenet_can_be_renamed(self):
		raw = '{"names":{"Scrape Usenet":"Usenet"}}'
		items = menu('Select Source', 'Scrape Usenet')
		self.assertEqual(labels(layout.apply_layout(items, raw)), ['Select Source', 'Usenet'])

	def test_item_missing_from_catalog_keeps_its_place(self):
		raw = '{"order":["Options","Extras"]}'
		items = menu('Extras', 'Brand New Item', 'Options', 'Another New One')
		self.assertEqual(labels(layout.apply_layout(items, raw)), ['Options', 'Another New One', 'Extras', 'Brand New Item'])

	def test_item_missing_from_catalog_at_the_top_stays_on_top(self):
		raw = '{"order":["Options","Extras"]}'
		items = menu('Brand New Item', 'Extras', 'Options')
		self.assertEqual(labels(layout.apply_layout(items, raw)), ['Brand New Item', 'Options', 'Extras'])


if __name__ == '__main__':
	unittest.main()
