"""Picking a movie's own file inside a multi-video torrent, by file name."""
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib/modules/movie_files.py'
MODULE = {}
exec(compile(SOURCE.read_text(encoding='utf-8'), str(SOURCE), 'exec'), MODULE)
pick_movie_files, match_rank, title_keys = MODULE['pick_movie_files'], MODULE['match_rank'], MODULE['title_keys']


def best(files, title, year, aliases=None):
	ordered, reason = pick_movie_files([{'filename': name, 'size': size} for name, size in files], title, year, aliases)
	return (ordered[0]['filename'] if ordered else None), reason


class MovieFileTests(unittest.TestCase):
	def test_ranks(self):
		keys = title_keys('Apt Pupil', ['Способный ученик'])
		self.assertEqual(3, match_rank('Apt.Pupil.1998.1080p.mkv', keys, 1998))
		self.assertEqual(3, match_rank('Способный ученик (1998).avi', keys, 1998))
		self.assertEqual(2, match_rank('Sposobnyi.Uchenik.1998.avi', keys, 1998))
		self.assertEqual(2, match_rank('Apt Pupil.mkv', keys, 1998))
		self.assertEqual(3, match_rank('Apt.Pupil.1999.mkv', keys, 1998))  # festival vs release year
		self.assertEqual(1, match_rank('u4enik.avi', keys, 1998))
		self.assertEqual(0, match_rank('The.Good.Son.1993.1080p.mkv', keys, 1998))
		self.assertEqual(0, match_rank('Apt.Pupil.2025.Remake.mkv', keys, 1998))

	def test_release_tags_are_not_years(self):
		keys = title_keys('Gladiator')
		self.assertEqual(1, match_rank('Gladiador 4Kremux2160.descargas2020.org.mkv', keys, 2000))
		self.assertEqual(1, match_rank('Movie.x264-GRP2010.mkv', keys, 2000))

	def test_titles_that_hold_a_year(self):
		self.assertEqual(('1917.mkv', 'ranked'), best([('1917.mkv', 9), ('Dunkirk.2017.mkv', 10)], '1917', 2019))
		self.assertEqual(('Blade.Runner.2049.2017.2160p.mkv', 'ranked'),
						 best([('Blade.Runner.2049.2017.2160p.mkv', 9), ('Blade.Runner.1982.Final.Cut.mkv', 12)], 'Blade Runner 2049', 2017))

	def test_collections(self):
		self.assertEqual('1 The Fellowship Of The Ring (2001) 1080p.mp4', best([
			('1 The Fellowship Of The Ring (2001) 1080p.mp4', 4), ('3 The Return Of The King (2003) 1080p.mp4', 6),
			('4 An Unexpected Journey (2012) 1080p.mp4', 5)], 'The Lord of the Rings: The Fellowship of the Ring', 2001)[0])
		self.assertEqual('Alien.1979.Directors.Cut.mkv', best([
			('Alien.1979.Directors.Cut.mkv', 8), ('Aliens.1986.Special.Edition.mkv', 12), ('Alien.3.1992.mkv', 9)], 'Alien', 1979)[0])
		self.assertEqual('Home.Alone.1990.mkv', best([('Home.Alone.1990.mkv', 5), ('Home.Alone.2.Lost.in.New.York.1992.mkv', 6)], 'Home Alone', 1990)[0])

	def test_largest_file_wins_without_any_evidence(self):
		self.assertEqual(('Other.mkv', 'ranked'), best([('Movie.mkv', 9), ('Other.mkv', 10)], 'Heat', None))
		self.assertEqual(('b.mkv', 'ranked'), best([('a.mkv', 9), ('b.mkv', 10)], 'Heat', 1995))

	def test_only_other_films_means_nothing_to_play(self):
		self.assertEqual((None, 'other_film'), best([('The.Good.Son.1993.mkv', 9), ('Se7en.1995.mkv', 7)], 'Apt Pupil', 1998))
		# The Apt Pupil torrent of 2026-12-14 holds one video beside posters and text files.
		self.assertEqual((None, 'other_film'), best([('The.Good.Son.1993.1080p.BluRay.x265.AAC.Stereo-N0DS13.mkv', 9)], 'Apt Pupil', 1998))
		self.assertEqual((None, 'empty'), best([], 'Apt Pupil', 1998))

	def test_single_files_without_contrary_evidence_still_play(self):
		for name in ('Apt.Pupil.1998.1080p.mkv', 'Sposobnyi.Uchenik.1998.avi', 'u4enik.avi', 'Apt.Pupil.mkv', 'title00.mkv',
					 'Gladiador 4Kremux2160.descargas2020.org.mkv'):
			with self.subTest(name=name):
				self.assertEqual((name, 'single_file'), best([(name, 9)], 'Apt Pupil', 1998))


if __name__ == '__main__':
	unittest.main()
