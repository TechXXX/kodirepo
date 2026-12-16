"""Remote widget rows (family_widgets.py) on a fake Skin Variables skin, without Kodi.

special://profile and special://skin point at a temporary folder that holds files shaped
like Arctic Fuse 3's: a placeholder entry, rows with guid, icon, target and widget_style,
and a "disabled": "True" row.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

LIB = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
for name in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'):
	sys.modules.setdefault(name, MagicMock())
sys.path.insert(0, str(LIB))

from apis import family_api as fa  # noqa: E402
from apis import family_widgets as fw  # noqa: E402

SKIN = 'skin.dutchtech.fuse.3'
FEN = 'plugin://plugin.video.fenlight.patched/?mode=build_movie_list&action='
HUB = [{'label': '', 'icon': '', 'path': '', 'target': '', 'submenu': [], 'widgets': [], 'guid': 'guid-dd02ddba'},
	   {'label': 'Trending', 'path': FEN + 'trakt_movies_trending', 'icon': '', 'target': 'videos', 'guid': 'guid-1', 'disabled': 'True'},
	   {'label': 'Verder kijken', 'path': FEN + 'in_progress_movies', 'icon': '', 'target': 'videos', 'guid': 'guid-2', 'widget_style': 'Poster'},
	   {'label': 'Populair', 'path': FEN + 'tmdb_movies_popular', 'icon': '', 'target': 'videos', 'guid': 'guid-3'}]


class WidgetTest(unittest.TestCase):
	def setUp(self):
		self.root = tempfile.mkdtemp()
		self.profile = os.path.join(self.root, 'profile')
		self.skin = os.path.join(self.root, 'skin')
		os.makedirs(os.path.join(self.skin, 'shortcuts'))
		Path(self.skin, 'shortcuts', 'skinvariables-shortcut-config.json').write_text('{}')
		Path(self.skin, 'shortcuts', 'skinvariables-shortcut-homewidgets.json').write_text(json.dumps(
			[{'label': 'Skin default', 'path': 'videodb://movies/titles/', 'icon': '', 'target': 'videos', 'guid': 'guid-d'}]))
		self.nodes = os.path.join(self.profile, 'addon_data/script.skinvariables/nodes', SKIN)
		os.makedirs(self.nodes)
		self.hub = os.path.join(self.nodes, 'skinvariables-shortcut-1102widgets.json')
		Path(self.hub).write_text(json.dumps(HUB))
		self.saved = (fw._real, fw.xbmc)
		fw._real = lambda p: p.replace('special://profile/', self.profile + '/').replace('special://skin/', self.skin + '/')
		fw.xbmc = MagicMock()
		fw.xbmc.getSkinDir.return_value = SKIN

	def tearDown(self):
		fw._real, fw.xbmc = self.saved
		shutil.rmtree(self.root)

	def rows(self, path=None):
		return [e.get('label') for e in json.loads(Path(path or self.hub).read_text())]

	def test_list_numbers_real_rows_only(self):
		note, changed = fw.apply({'menu': '1102', 'op': 'list'})
		self.assertFalse(changed)
		self.assertIn('1 Trending (off) | 2 Verder kijken | 3 Populair', note)

	def test_add_at_a_position_keeps_the_placeholder_and_other_rows(self):
		fw.apply({'menu': '1102', 'op': 'add', 'position': 2, 'label': 'Trakt', 'path': FEN + 'trakt_movies_anticipated', 'style': 'Landscape'})
		self.assertEqual(self.rows(), ['', 'Trending', 'Trakt', 'Verder kijken', 'Populair'])
		new = json.loads(Path(self.hub).read_text())[2]
		self.assertEqual((new['target'], new['widget_style']), ('videos', 'Landscape'))
		self.assertRegex(new['guid'], r'^guid-[0-9a-f]{8}$')
		self.assertEqual(json.loads(Path(self.hub).read_text())[3], HUB[2])

	def test_add_without_position_goes_last(self):
		fw.apply({'menu': '1102', 'op': 'add', 'label': 'Last', 'path': FEN + 'x'})
		self.assertEqual(self.rows()[-1], 'Last')

	def test_remove_move_disable_enable(self):
		fw.apply({'menu': '1102', 'op': 'remove', 'match': 'populair'})
		self.assertEqual(self.rows(), ['', 'Trending', 'Verder kijken'])
		fw.apply({'menu': '1102', 'op': 'move', 'match': 'Verder kijken', 'position': 1})
		self.assertEqual(self.rows(), ['', 'Verder kijken', 'Trending'])
		fw.apply({'menu': '1102', 'op': 'enable', 'match': '2'})
		self.assertNotIn('disabled', json.loads(Path(self.hub).read_text())[2])
		fw.apply({'menu': '1102', 'op': 'disable', 'match': 'Verder kijken'})
		self.assertEqual(json.loads(Path(self.hub).read_text())[1]['disabled'], 'True')

	def test_undo_puts_back_each_step(self):
		fw.apply({'menu': '1102', 'op': 'remove', 'match': '3'})
		fw.apply({'menu': '1102', 'op': 'remove', 'match': '2'})
		fw.apply({'menu': '1102', 'op': 'undo'})
		self.assertEqual(self.rows(), ['', 'Trending', 'Verder kijken'])
		fw.apply({'menu': '1102', 'op': 'undo'})
		self.assertEqual(json.loads(Path(self.hub).read_text()), HUB)
		with self.assertRaises(ValueError): fw.apply({'menu': '1102', 'op': 'undo'})

	def test_first_change_starts_from_the_skin_defaults_and_can_be_undone(self):
		home = os.path.join(self.nodes, 'skinvariables-shortcut-homewidgets.json')
		fw.apply({'menu': 'home', 'op': 'add', 'position': 1, 'label': 'Nieuw', 'path': FEN + 'y'})
		self.assertEqual(self.rows(home), ['Nieuw', 'Skin default'])
		fw.apply({'menu': 'home', 'op': 'undo'})
		self.assertEqual(self.rows(home), ['Skin default'])

	def test_refusals_leave_the_file_alone(self):
		before = Path(self.hub).read_text()
		for action in ({'menu': '1102', 'op': 'add', 'label': 'x', 'path': 'ActivateWindow(10025)'},
					   {'menu': '1102', 'op': 'add', 'label': 'x', 'path': 'RunScript(evil)'},
					   {'menu': '1102', 'op': 'add', 'label': 'x', 'path': 'plugin://Bad Id/'},
					   {'menu': '1102', 'op': 'add', 'label': '', 'path': FEN},
					   {'menu': '../../etc', 'op': 'list'},
					   {'menu': 'mainmenu', 'op': 'list'},
					   {'menu': '1102', 'op': 'remove', 'match': 'Nope'},
					   {'menu': '1102', 'op': 'remove', 'match': '9'},
					   {'menu': '1102', 'op': 'delete_all'}):
			with self.assertRaises(ValueError, msg=str(action)): fw.apply(action)
		self.assertEqual(Path(self.hub).read_text(), before)

	def test_skin_without_skin_variables_is_refused(self):
		os.remove(os.path.join(self.skin, 'shortcuts', 'skinvariables-shortcut-config.json'))
		with self.assertRaises(ValueError): fw.apply({'menu': '1102', 'op': 'list'})

	def test_changes_wait_for_idle_and_listing_does_not(self):
		self.assertTrue(fa._needs_idle({'actions': [{'type': 'skin_widget', 'op': 'add'}]}))
		self.assertFalse(fa._needs_idle({'actions': [{'type': 'skin_widget', 'op': 'list'}]}))

	def test_apply_action_asks_for_one_rebuild(self):
		del fa._REBUILD[:]
		fa.apply_action({'type': 'skin_widget', 'menu': '1102', 'op': 'list'})
		self.assertEqual(fa._REBUILD, [])
		fa.apply_action({'type': 'skin_widget', 'menu': '1102', 'op': 'remove', 'match': '1'})
		self.assertEqual(fa._REBUILD, [True])


if __name__ == '__main__':
	unittest.main()
