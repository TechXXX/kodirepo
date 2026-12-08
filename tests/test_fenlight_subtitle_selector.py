"""Fen Light Patched subtitle selector: release names with a stray dot after the extension."""
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
if str(LIB) not in sys.path:
	sys.path.insert(0, str(LIB))

from fenlightsubs import subtitle_selector as selector  # noqa: E402


class TrailingDotTests(unittest.TestCase):
	def test_trailing_dot_after_extension_keeps_the_release_group(self):
		# 2026-11-29: a scraper named the source "...REMUX-FraMeSToR.mkv." and the group was lost.
		prepared = selector._prepare_release_text('The.Mist.2007.BluRay.1080p.TrueHD.Atmos.7.1.VC-1.HYBRID.REMUX-FraMeSToR.mkv.')
		self.assertEqual('framestor', prepared['release_group'])
		self.assertNotIn('mkv', prepared['meaningful_tokens'])
		self.assertEqual('psa', selector._prepare_release_text(
			'Ted.Lasso.S03E07.1080p.10bit.WEBRip.6CH.x265.HEVC-PSA.mkv.')['release_group'])
		# Names without an extension keep their trailing-dot handling as before.
		self.assertEqual('grym', selector._prepare_release_text('The.Mist.2007.CE.Bluray.1080p.TrueHD.x264-Grym.')['release_group'])

	def test_remux_matches_its_own_group_subtitle_at_90(self):
		ranked = selector.rank_sources_by_subtitle_match(
			[{'name': 'The.Mist.2007.BluRay.1080p.TrueHD.Atmos.7.1.VC-1.HYBRID.REMUX-FraMeSToR.mkv.', 'size': 17.35}],
			[{'name': 'The.Mist.2007.UHD.BluRay.2160p.TrueHD.Atmos.7.1.DV.HEVC.REMUX-FraMeSToR'}])
		self.assertEqual(90, ranked[0]['score'])
		self.assertEqual('release_group_and_token_overlap', ranked[0]['match_reason'])


MISS_SCARLET_SOURCES = [
	{'name': 'Miss.Scarlet.and.the.Duke.S02.1080p.PBS.WEBRip.AAC2.0.x264-BTN', 'size': 2.46},
	{'name': 'Miss.Scarlet.and.The.Duke.S02.MVO.Iyuno-SDI.Group.WEB-DL.1080p', 'size': 9.0},
	{'name': 'Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-NOGRP[TGx]', 'size': 1.5},
	{'name': 'Miss.Scarlet.and.the.Duke.S02.1080p.x265', 'size': 8.0},
	{'name': 'Miss.Scarlet.And.The.Duke.S02E04.720p.HDTV.x265-MiNX[TGx]', 'size': 0.8},
]


class ReleaseGroupAliasTests(unittest.TestCase):
	# 2026-12-08: the only Dutch subtitle was "...HDTV.x264-NGP" and the matching
	# "...-NOGRP" episode tied at 45 with PBS season packs; the bigger pack won and
	# its slower, longer cut could not be synced.
	def test_abbreviated_group_promotes_the_matching_episode(self):
		ranked = selector.rank_sources_by_subtitle_match(
			MISS_SCARLET_SOURCES,
			[{'release_name': 'Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-NGP',
			  'filename': 'Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-NGP.dut'}])
		self.assertEqual('Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-NOGRP[TGx]', ranked[0]['source']['name'])
		self.assertEqual(85, ranked[0]['score'])
		self.assertEqual('release_group_alias_and_token_overlap', ranked[0]['match_reason'])
		self.assertTrue(all(item['score'] == 45 for item in ranked[1:]))

	def test_alias_needs_the_same_episode_and_quality(self):
		subtitle = [{'release_name': 'Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-NGP'}]
		other_episode = selector.rank_sources_by_subtitle_match(
			[{'name': 'Miss.Scarlet.And.The.Duke.S02E05.1080p.HDTV.x264-NOGRP[TGx]'}], subtitle)
		self.assertNotEqual('release_group_alias_and_token_overlap', other_episode[0]['match_reason'])
		lower_quality = selector.rank_sources_by_subtitle_match(
			[{'name': 'Miss.Scarlet.And.The.Duke.S02E04.720p.HDTV.x264-NOGRP[TGx]'}], subtitle)
		self.assertNotEqual('release_group_alias_and_token_overlap', lower_quality[0]['match_reason'])

	def test_alias_rule(self):
		for short, long_ in (('ngp', 'nogrp'), ('flx', 'flux'), ('rbg', 'rarbg')):
			self.assertTrue(selector._is_release_group_alias(short, long_), (short, long_))
			self.assertTrue(selector._is_release_group_alias(long_, short), (long_, short))
		for left, right in (('ntb', 'ntg'), ('btn', 'bone'), ('kg', 'kogi'), ('ngp', 'ngp'), ('ngp', None), ('ab', 'abc')):
			self.assertFalse(selector._is_release_group_alias(left, right), (left, right))


class TieBreakTests(unittest.TestCase):
	def test_more_matching_words_beat_a_bigger_file_on_equal_score(self):
		# No group link at all: every source scores 45, and the episode file that
		# shares the most words with the subtitle must still beat the bigger season pack.
		ranked = selector.rank_sources_by_subtitle_match(
			MISS_SCARLET_SOURCES,
			[{'release_name': 'Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-XYZ'}])
		self.assertTrue(all(item['score'] == 45 for item in ranked))
		self.assertEqual('Miss.Scarlet.And.The.Duke.S02E04.1080p.HDTV.x264-NOGRP[TGx]', ranked[0]['source']['name'])


if __name__ == '__main__':
	unittest.main()
