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


if __name__ == '__main__':
	unittest.main()
