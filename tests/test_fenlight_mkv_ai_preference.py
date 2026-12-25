"""Sources._prefer_mkv_for_ai_translation, without Kodi.

With no Dutch subtitle and no English one for any source's release, AI translation needs English
text from the video, which a4kSubtitles reads only from Matroska. The Langoliers S01E02 played a
subtitle-less HDTV .mp4 over a CKlicious .mkv (2026-12-25).
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

LIB = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
for name in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'):
	sys.modules.setdefault(name, MagicMock())
sys.path.insert(0, str(LIB))

from modules import sources  # noqa: E402

MP4 = {'name': 'The.Langoliers.(1995).-.s01e02.-.Episode.2.-.HDTV-720p.-.h265.mp4', 'extraInfo': '[B]HEVC[/B] | HDTV | MPEG'}
MKV = {'name': 'Stephen.Kings.The.Langoliers.S01E02.DVDRip.720p.Upscale.x265.QAAC-CKlicious.mkv', 'extraInfo': '[B]HEVC[/B] | DVD | AAC | MKV'}


class MkvPreferenceTest(unittest.TestCase):
	def setUp(self):
		self.saved_logger = sources.logger
		sources.logger = lambda *args: None
		self.owner = MagicMock()
		self.owner._a4k_ai_translation_enabled.return_value = True

	def tearDown(self):
		sources.logger = self.saved_logger

	def rank(self, results, language='Dutch'):
		return [i['name'] for i in sources.Sources._prefer_mkv_for_ai_translation(self.owner, results, None, {'preferredlanguage': language})]

	def test_langoliers_episode_2_picks_the_mkv(self):
		self.assertEqual(self.rank([MP4, MKV]), [MKV['name'], MP4['name']])

	def test_english_target_keeps_order(self):
		self.assertEqual(self.rank([MP4, MKV], 'English'), [MP4['name'], MKV['name']])

	def test_ai_off_keeps_order(self):
		self.owner._a4k_ai_translation_enabled.return_value = False
		self.assertEqual(self.rank([MP4, MKV]), [MP4['name'], MKV['name']])

	def test_groups_keep_their_own_order(self):
		mixed = [{'name': 'A.S01E01.mp4'}, {'name': 'B pack S01', 'extraInfo': 'HEVC'}, {'name': 'C.S01E01.mkv'},
				 {'name': 'D pack', 'extraInfo': '[B]HEVC[/B] | MKV'}, {'name': 'E.avi'}]
		self.assertEqual(self.rank(mixed), ['C.S01E01.mkv', 'D pack', 'B pack S01', 'A.S01E01.mp4', 'E.avi'])


if __name__ == '__main__':
	unittest.main()
