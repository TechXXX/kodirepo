"""Subtitle files shipped inside a torrent, and the source list's file name, without Kodi."""
import ast
import re
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from time import time


LIB = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
if str(LIB) not in sys.path: sys.path.insert(0, str(LIB))

from modules.torrent_subtitles import kodi_language_name, pick_torrent_subtitles, language_hint  # noqa: E402
from modules.subtitle_language import detect_srt_language  # noqa: E402

YTS_VIDEO = 'Hansel Gretels Halloween (2026) [1080p] [WEBRip] [5.1] [YTS.GG - YTS.BZ]/Hansel.Gretels.Halloween.2026.1080p.WEBRip.x264.AAC5.1-[YTS.GG - YTS.BZ].mp4'
YTS_FILES = [
	{'id': 0, 'name': YTS_VIDEO, 'short_name': YTS_VIDEO.split('/')[-1], 'size': 1852742095},
	{'id': 1, 'name': YTS_VIDEO[:-4] + '.srt', 'short_name': YTS_VIDEO.split('/')[-1][:-4] + '.srt', 'size': 62439},
	{'id': 2, 'name': 'Hansel Gretels Halloween (2026) [1080p] [WEBRip] [5.1] [YTS.GG - YTS.BZ]/YIFYStatus.com.txt', 'short_name': 'YIFYStatus.com.txt', 'size': 848},
]


def srt(lines):
	return ''.join('%d\n00:00:%02d,000 --> 00:00:%02d,500\n%s\n\n' % (i + 1, i % 60, i % 60, line) for i, line in enumerate(lines))


ENGLISH = srt(['What are you doing here? I told you not to come back.', 'They would never have found the house without your help.',
			'Where is she? Why did you leave them alone in the woods?', 'You should have stayed with your sister, this is not a game.'] * 20)
DUTCH = srt(['Wat doe jij hier? Ik heb je gezegd dat je niet terug moest komen.', 'Zij hadden het huis nooit gevonden zonder jouw hulp, misschien.',
			'Waar is ze? Waarom heb je hen alleen gelaten in het bos?', 'Je had bij je zus moeten blijven, dit is geen spelletje.'] * 20)


class PickTorrentSubtitlesTest(unittest.TestCase):
	def test_yts_ships_its_english_srt_next_to_the_video(self):
		picked = pick_torrent_subtitles(YTS_FILES, YTS_VIDEO)
		self.assertEqual([1], [i['id'] for i in picked])
		self.assertTrue(picked[0]['same_stem'])

	def test_rarbg_subs_folder_for_a_movie(self):
		files = [{'id': 0, 'name': 'Movie.2020.1080p.WEB-GRP/Movie.2020.1080p.WEB-GRP.mkv', 'size': 10 ** 9},
				{'id': 1, 'name': 'Movie.2020.1080p.WEB-GRP/Subs/2_English.srt', 'size': 80000},
				{'id': 2, 'name': 'Movie.2020.1080p.WEB-GRP/Subs/3_English.srt', 'size': 90000},
				{'id': 3, 'name': 'Movie.2020.1080p.WEB-GRP/Subs/4_Dutch.srt', 'size': 70000},
				{'id': 4, 'name': 'Movie.2020.1080p.WEB-GRP/Subs/5_English_forced.srt', 'size': 3000}]
		self.assertEqual([3, 1, 2], [i['id'] for i in pick_torrent_subtitles(files, files[0]['name'])])

	def test_season_pack_takes_only_this_episodes_subtitles(self):
		files = [{'id': 0, 'name': 'Show.S01.1080p/Show.S01E01.1080p.mkv', 'size': 10 ** 9},
				{'id': 1, 'name': 'Show.S01.1080p/Show.S01E02.1080p.mkv', 'size': 10 ** 9},
				{'id': 2, 'name': 'Show.S01.1080p/Subs/Show.S01E01.1080p/2_English.srt', 'size': 40000},
				{'id': 3, 'name': 'Show.S01.1080p/Subs/Show.S01E02.1080p/2_English.srt', 'size': 40000}]
		match = lambda path: 'S01E02' in path
		self.assertEqual([3], [i['id'] for i in pick_torrent_subtitles(files, files[1]['name'], match, video_count=2)])

	def test_other_films_subtitles_in_a_multi_film_torrent_are_left(self):
		files = [{'id': 0, 'name': 'Pack/Film.A.2001.mkv', 'size': 10 ** 9}, {'id': 1, 'name': 'Pack/Film.B.2003/Film.B.2003.mkv', 'size': 10 ** 9},
				{'id': 2, 'name': 'Pack/Film.B.2003/Film.B.2003.srt', 'size': 40000}, {'id': 3, 'name': 'Pack/Film.A.2001.en.srt', 'size': 40000}]
		self.assertEqual([3], [i['id'] for i in pick_torrent_subtitles(files, files[0]['name'], video_count=2)])

	def test_language_hint_reads_the_file_name_only(self):
		self.assertEqual('English', language_hint('Subs/2_English.srt'))
		self.assertEqual('Dutch', language_hint('Movie.2020.nl.srt'))
		self.assertEqual('', language_hint('English Subs/Movie.2020.srt'))


class KodiLanguageNameTest(unittest.TestCase):
	def test_a_regional_tag_keeps_only_its_language(self):
		# Kodi listed `.pt-BR.srt` as Breton ('BR') with 'pt' left in the name (2026-12-19).
		self.assertEqual('You.Can.See.Everything.2026.1080p.AMZN.WEB-DL.DDP5.1.H.264-N4B1L.pt.srt',
						kodi_language_name('You.Can.See.Everything.2026.1080p.AMZN.WEB-DL.DDP5.1.H.264-N4B1L.pt-BR.srt'))
		self.assertEqual('Movie.es.srt', kodi_language_name('Movie.es-419.srt'))
		self.assertEqual('Movie.zh.srt', kodi_language_name('Movie.zh-Hans.srt'))
		self.assertEqual('Movie en.SRT', kodi_language_name('Movie en_US.SRT'))

	def test_release_words_and_plain_tags_stay(self):
		for name in ('Movie.1080p.WEB-DL.srt', 'Movie.web-DL.srt', 'Movie.HDR-DV.srt', 'Movie.H.264-N4B1L.srt',
					'Movie.x264-SPARKS.srt', 'Movie.pt.srt', 'Movie.eng.srt', '2_English.srt', 'Movie.pt-BR.ass', ''):
			self.assertEqual(name, kodi_language_name(name))


class DetectSrtLanguageTest(unittest.TestCase):
	def detect(self, text):
		with tempfile.NamedTemporaryFile('w', suffix='.srt', delete=False, encoding='utf-8') as handle:
			handle.write(text)
		self.addCleanup(Path(handle.name).unlink)
		return detect_srt_language(handle.name)

	def test_english_and_dutch(self):
		self.assertEqual('en', self.detect(ENGLISH))
		self.assertEqual('nl', self.detect(DUTCH))

	def test_too_little_text_is_unknown(self):
		self.assertEqual('', self.detect(srt(['Hello there.'] * 5)))


class TorBoxResolveSubtitleLinksTest(unittest.TestCase):
	def make_api(self, logs):
		source = LIB / 'apis/torbox_api.py'
		tree = ast.parse(source.read_text(encoding='utf-8'))
		node = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'TorBoxAPI')
		movie_files = {}
		exec(compile((LIB / 'modules/movie_files.py').read_text(encoding='utf-8'), 'movie_files.py', 'exec'), movie_files)
		namespace = {'time': time, 'sha256': sha256, 'logger': lambda name, line: logs.append(line), 'sleep': lambda ms: None,
					'download': 'torrents/requestdl', 'get_setting': lambda *args: '0', 'supported_video_extensions': lambda: ('.mkv', '.mp4'),
					'EXTRAS': (), 'seas_ep_filter': lambda *args, **kwargs: True, 'is_multi_episode': lambda *args, **kwargs: False,
					'pick_movie_files': movie_files['pick_movie_files'],
					'Thread': type('T', (), {'__init__': lambda self, target, args: None, 'start': lambda self: None})}
		exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
		api = namespace['TorBoxAPI'].__new__(namespace['TorBoxAPI'])
		api.token = 'test-token'
		api._queue_temporary_transfer = lambda *args, **kwargs: None
		api.cleanup_temporary_transfer = lambda *args: None
		api.add_magnet = lambda *args: {'success': True, 'data': {'torrent_id': 70}}
		api.torrent_info = lambda *args: {'success': True, 'data': {'files': YTS_FILES}}
		requested = []
		api.unrestrict_link = lambda key: requested.append(key) or 'https://example.invalid/%s' % key
		return api, requested

	def test_resolve_keeps_links_to_the_torrents_subtitles(self):
		logs = []
		api, requested = self.make_api(logs)
		url = api.resolve_magnet('magnet', 'hash', False, "Hansel & Gretel's Halloween", None, None, year='2026', aliases=[])
		self.assertEqual('https://example.invalid/70,0', url)
		self.assertEqual(['70,0', '70,1'], requested)
		self.assertEqual(['https://example.invalid/70,1'], [i['url'] for i in api.torrent_subtitles])
		self.assertTrue(any('TorBox resolve found subtitles in torrent | torrent_id=70 | subtitles=1 | links=1' in line for line in logs))

	def test_download_mode_skips_subtitles(self):
		api, requested = self.make_api([])
		api.resolve_magnet('magnet', 'hash', False, "Hansel & Gretel's Halloween", None, None, temporary_download=True, year='2026', aliases=[])
		self.assertEqual(['70,0'], requested)
		self.assertEqual([], api.torrent_subtitles)


class SourceDisplayNameTest(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		text = (LIB / 'modules/utils.py').read_text(encoding='utf-8')
		tree = ast.parse(text)
		namespace = {'re': re}
		for name in ('source_display_name', 'clean_file_name', 'batch_replace'):
			node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
			exec(compile(ast.Module(body=[node], type_ignores=[]), 'utils.py', 'exec'), namespace)
		cls.name = staticmethod(namespace['source_display_name'])

	def test_torrentio_yts_title_gets_the_file_name(self):
		item = {'display_name': 'Hansel & Gretels Halloween (2026) [1080p] [WEBRip] [5 1]',
				'torrent_file_name': 'Hansel.Gretels.Halloween.2026.1080p.WEBRip.x264.AAC5.1-[YTS.GG - YTS.BZ].mp4'}
		self.assertEqual('Hansel & Gretels Halloween (2026) [1080p] [WEBRip] [5 1]  |  FILE: Hansel Gretels Halloween 2026 1080p WEBRip x264 AAC5 1 [YTS GG YTS BZ]',
						self.name(item))

	def test_a_tracker_tag_alone_adds_no_file_name(self):
		# Miss Scarlet S05E01 (2026-12-19): the file name differed only by "[EZTVx.to]".
		self.assertEqual('Miss Scarlet and the Duke S05E01 1080p WEB H264 BAWD', self.name({
			'display_name': 'Miss Scarlet and the Duke S05E01 1080p WEB H264 BAWD',
			'torrent_file_name': 'Miss.Scarlet.and.the.Duke.S05E01.1080p.WEB.H264-BAWD[EZTVx.to].mkv'}))
		for tag in ('[TGx]', '[eztv.re]', '[ www.Torrenting.com ]', '[rartv]'):
			self.assertEqual('Show S01E01 1080p WEB x264 GRP', self.name({
				'display_name': 'Show S01E01 1080p WEB x264 GRP', 'torrent_file_name': 'Show.S01E01.1080p.WEB.x264-GRP%s.mkv' % tag}))
		# A file name that says more still shows, without the tag.
		self.assertEqual('Show S01E01  |  FILE: Show S01E01 1080p WEB x264 GRP', self.name({
			'display_name': 'Show S01E01', 'torrent_file_name': 'Show.S01E01.1080p.WEB.x264-GRP[EZTVx.to].mkv'}))

	def test_same_name_or_no_file_name_stays_as_it_was(self):
		self.assertEqual('A B 2026 1080p WEB DL BobDobbs', self.name({'display_name': 'A B 2026 1080p WEB DL BobDobbs', 'torrent_file_name': 'A.B.2026.1080p.WEB-DL-BobDobbs.mkv'}))
		self.assertEqual('Some Movie 2020 1080p', self.name({'display_name': 'Some Movie 2020 1080p'}))


if __name__ == '__main__':
	unittest.main()
