"""Movies.worker() called directly, as build_trakt_list and random_lists do, without Kodi.

Before 2.0.195 worker() read self.build_started, which only fetch_list() set, so every
Trakt list with films raised AttributeError in its thread and came up empty.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

LIB = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
for name in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'):
	sys.modules.setdefault(name, MagicMock())
sys.path.insert(0, str(LIB))

from indexers import movies  # noqa: E402

STUBS = ('get_datetime', 'get_current_timestamp', 'watched_indicators', 'digital_release_indicators_movies', 'tmdb_api_key',
		 'mpaa_region', 'get_database', 'watched_info_movie', 'get_bookmarks_movie', 'media_open_action')


class DirectWorkerTest(unittest.TestCase):
	def setUp(self):
		self.saved = {name: getattr(movies, name) for name in STUBS + ('settings',)}
		for name in STUBS:
			setattr(movies, name, MagicMock(return_value=0))
		movies.settings = MagicMock()

	def tearDown(self):
		for name, value in self.saved.items():
			setattr(movies, name, value)

	def test_trakt_list_style_call(self):
		obj = movies.Movies({'list': [], 'id_type': 'trakt_dict', 'custom_order': 'true'})
		self.assertEqual(obj.worker(), [])
		self.assertIn('settings', obj.timing)


if __name__ == '__main__':
	unittest.main()
