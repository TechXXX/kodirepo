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


# Apt Pupil (1998), 2026-12-14: the seven Dutch subtitles a4k found, by release name.
APT_PUPIL_SUBTITLES = [{'action_args': {'release_name': name, 'filename': name}, 'name': name} for name in (
	'Apt Pupil', 'Apt Pupil', 'Apt Pupil (1998)', 'Stephen.Kings.Apt.Pupil.1998.DVDRip.XviD.iNTERNAL-PorphyriA',
	'Apt.Pupil.1998.720p.BluRay.x264-x0r', 'Apt.Pupil.1998.1080p.BluRay.x264.AAC-[YTS.MX]', 'Apt Pupil')]


def apt_pupil_sources():
	return [
		{'name': 'Apt.Pupil.1998.1080p.x265.DTS-HD.MA.5.1-N0DS13', 'size': 8.01, 'quality': '1080p',
		 'torrent_file_name': 'The.Good.Son.1993.1080p.BluRay.x265.AAC.Stereo-N0DS13.mkv'},
		{'name': 'Apt.Pupil.(1998).(1080p.x265.HEVC.10bit.BluRay.AC3.5.1).[Prof]', 'size': 6.27, 'quality': '1080p',
		 'torrent_file_name': 'Apt Pupil (1998).mkv'},
		{'name': 'Apt.Pupil.1998.1080p.BluRay.x264-OFT', 'size': 4.82, 'quality': '1080p'},
		{'name': 'Apt.Pupil.1998.1080p.BluRay', 'size': 1.85, 'quality': '1080p',
		 'torrent_file_name': 'Apt.Pupil.1998.1080p.BluRay.x264.AAC-[YTS.MX].mp4'},
	]


class TitleYearAndInnerFileNameTests(unittest.TestCase):
	def rank(self, sources):
		from fenlightsubs import integration
		return integration.rank_kodi_sources_by_subtitles(sources, APT_PUPIL_SUBTITLES)

	def test_title_and_year_subtitle_is_generic(self):
		ranked = selector.rank_sources_by_subtitle_match(
			[{'name': 'Apt.Pupil.1998.1080p.x265.DTS-HD.MA.5.1-N0DS13', 'size': 8.01}], [{'name': 'Apt Pupil (1998)'}])
		self.assertEqual((25, 'generic_title_only_fallback'), (ranked[0]['score'], ranked[0]['match_reason']))

	def test_torrent_file_name_finds_the_exact_release_subtitle(self):
		ranked = self.rank(apt_pupil_sources())
		top = ranked[0]
		self.assertEqual('Apt.Pupil.1998.1080p.BluRay', top['source']['name'])
		self.assertEqual((100, 'exact_normalized_match'), (top['score'], top['match_reason']))
		self.assertEqual('Apt.Pupil.1998.1080p.BluRay.x264.AAC-[YTS.MX]', top['matched_subtitle']['action_args']['release_name'])
		# The Good Son inside an Apt Pupil torrent has only the generic subtitle left.
		self.assertEqual('Apt.Pupil.1998.1080p.x265.DTS-HD.MA.5.1-N0DS13', ranked[-1]['source']['name'])
		self.assertEqual(25, ranked[-1]['score'])

	def test_bare_inner_file_name_is_no_release_identity(self):
		# "Apt Pupil (1998).mkv" equals the subtitle "Apt Pupil (1998)" and sits inside the DVDRip
		# subtitle's name; neither says which release it is.
		prof = [s for s in apt_pupil_sources() if '[Prof]' in s['name']]
		ranked = self.rank(prof)
		self.assertEqual(68, ranked[0]['score'])
		self.assertEqual('Apt.Pupil.1998.1080p.BluRay.x264.AAC-[YTS.MX]', ranked[0]['matched_subtitle']['action_args']['release_name'])

	def test_without_file_names_nothing_scores_a_fake_80(self):
		sources = [dict(s) for s in apt_pupil_sources()]
		for s in sources: s.pop('torrent_file_name', None)
		scores = {r['source']['name']: r['score'] for r in self.rank(sources)}
		self.assertTrue(all(score < 80 for score in scores.values()), scores)

	def test_adapter_passes_the_file_name_only_when_it_differs(self):
		from fenlightsubs import integration
		self.assertEqual(['A.mkv'], integration.adapt_fenlight_source({'name': 'A', 'torrent_file_name': 'A.mkv'})['alternate_release_names'])
		self.assertEqual([], integration.adapt_fenlight_source({'name': 'A.mkv', 'torrent_file_name': 'A.mkv'})['alternate_release_names'])
		self.assertEqual([], integration.adapt_fenlight_source({'name': 'A'})['alternate_release_names'])


# Miss Scarlet S04E05 (2026-12-19): the source list as Fen had it.
MISS_SCARLET_S04E05_SOURCES = [
	{'name': 'Miss.Scarlet.And.The.Duke.S04E05.1080p.WEB.h264-EDITH.mkv', 'quality': '1080p', 'size': 2.5},
	{'name': 'Miss.Scarlet.and.The.Duke.S04E05.MVO.Iyuno.Russia.WEB-DL.1080p.mkv', 'quality': '1080p', 'size': 3.1},
	{'name': 'Miss.Scarlet.S04.MULTi.1080p.WEB.DDP.x264-THESYNDiCATE.', 'quality': '1080p', 'size': 20.0},
	{'name': 'Miss.Scarlet.and.the.Duke.S04E05.1080p.PBS.WEB-DL.AAC2.0.H.264-WoKE.mkv', 'quality': '1080p', 'size': 3.4},
	{'name': 'Miss.Scarlet.And.The.Duke.S04E05.1080p.HEVC.x265-MeGusta[TGx]', 'quality': '1080p', 'size': 0.9},
	{'name': 'Miss.Scarlet.and.the.Duke.S04E05.720p.WEBRip.x264-GalaxyTV.mkv', 'quality': '720p', 'size': 0.4},
]


def opensubtitles_result(filename, release_name, lang='Dutch'):
	return {'service_name': 'opensubtitles', 'service': 'OpenSubtitles', 'lang': lang, 'name': filename, 'comment': None,
			'comments': '', 'ai_translated': False, 'machine_translated': False,
			'action_args': {'filename': filename, 'release_name': release_name, 'lang': lang}}


class ReleaseNameWithoutTitleTests(unittest.TestCase):
	def test_release_named_only_by_quality_and_group_finds_its_release(self):
		# OpenSubtitles listed "The Calling" with the release "1080p.WEB.h264-EDITH": it matched
		# no source, and Fen played an AI translation of an English subtitle instead.
		from fenlightsubs import integration
		dutch = opensubtitles_result('Miss Scarlet and the Duke - S04E05 - The Calling.dut', '1080p.WEB.h264-EDITH')
		ranked = integration.rank_kodi_sources_by_subtitles(MISS_SCARLET_S04E05_SOURCES, [dutch])
		self.assertEqual('Miss.Scarlet.And.The.Duke.S04E05.1080p.WEB.h264-EDITH.mkv', ranked[0]['source']['name'])
		self.assertEqual((90, 'release_group_and_token_overlap'), (ranked[0]['score'], ranked[0]['match_reason']))
		self.assertIs(dutch, ranked[0]['matched_subtitle'])
		self.assertTrue(all(item['score'] < 90 for item in ranked[1:]))

	def test_a_titled_release_name_is_used_as_it_is(self):
		from fenlightsubs import integration
		self.assertEqual('Miss.Scarlet.and.the.Duke.S04E05.WEB', integration._titled_release_alias(
			'Miss.Scarlet.and.the.Duke.S04E05.WEB', 'Miss.Scarlet.and.the.Duke.S04E05.WEB (SDH)'))
		self.assertEqual('Apt Pupil (1998) 1080p.BluRay.x264-SPARKS',
						 integration._titled_release_alias('1080p.BluRay.x264-SPARKS', 'Apt Pupil (1998).srt'))
		self.assertEqual('1080p.WEB.h264-EDITH', integration._titled_release_alias('1080p.WEB.h264-EDITH', ''))
		self.assertEqual('', integration._titled_release_alias('', 'Movie.srt'))


if __name__ == '__main__':
	unittest.main()
