"""Subtitle files inside a debrid torrent, picked for the video Fen is about to play.

Many releases ship their subtitles next to the video (YTS: one English .srt with the
video's own name; RARBG-style packs: Subs/<episode>/2_English.srt). Fen used to keep
only the video file, so a torrent with the right subtitle in it played without one
(Hansel & Gretel's Halloween, 2026-12-14). The resolver asks for these files' links
while the temporary transfer still exists; `sources.py` downloads them before playback.
"""

import os
import re

SUBTITLE_EXTENSIONS = ('.srt',)
MAX_SUBTITLE_BYTES = 2 * 1024 * 1024
MIN_SUBTITLE_BYTES = 2048 # smaller files are forced/sign-only tracks
DUTCH_TAGS = frozenset(('dutch', 'nederlands', 'nl', 'nld', 'dut', 'flemish'))
ENGLISH_TAGS = frozenset(('english', 'eng', 'en'))
FORCED_TAGS = frozenset(('forced', 'signs', 'songs'))
SDH_TAGS = frozenset(('sdh', 'hi', 'cc', 'impaired', 'hearing'))
_TOKEN = re.compile(r'[a-z0-9]+')


# A regional language tag ending a subtitle's name: `.pt-BR.srt`, `.es-419.srt`, `.zh-Hans.srt`.
# Case-sensitive on purpose, so release words such as `WEB-DL` or `HDR-DV` are never taken for one.
_REGIONAL_TAG = re.compile(r'([._ ])([a-z]{2})[-_](?:[A-Z]{2}|[0-9]{3}|[A-Z][a-z]{3})(\.[sS][rR][tT])$')


def kodi_language_name(file_name):
	"""`Movie.pt-BR.srt` -> `Movie.pt.srt`: the language tag Kodi can read.

	Kodi takes only the last part of an external subtitle's name as its language, so a
	`.pt-BR.srt` from a torrent was listed as Breton ('BR', `bre`) with 'pt' left in its
	name (You Can See Everything, 2026-12-19). The region is dropped; the language stays.
	"""
	return _REGIONAL_TAG.sub(r'\1\2\3', file_name or '')


def _tokens(text):
	return _TOKEN.findall((text or '').lower())


def _stem(name):
	return os.path.splitext(os.path.basename((name or '').replace('\\', '/')))[0]


def _plain(text):
	return ''.join(_tokens(text))


def _folder(path):
	return os.path.dirname((path or '').replace('\\', '/')).lower()


def language_hint(path):
	"""'Dutch', 'English' or '' from the subtitle's own name (not its folder)."""
	tokens = set(_tokens(_stem(path)))
	if tokens & DUTCH_TAGS: return 'Dutch'
	if tokens & ENGLISH_TAGS: return 'English'
	return ''


def pick_torrent_subtitles(files, video_path, episode_match=None, video_count=1, limit=3):
	"""The torrent's subtitle files that belong to `video_path`, best first.

	`files` are TorBox file entries (`id`, `name` with folders, `short_name`, `size`).
	`episode_match(path)` is given for an episode: a subtitle that does not share the
	video's name must name this episode. For a movie torrent with several videos only
	subtitles named after the video, or in its folder, are taken.
	"""
	video_stem = _plain(_stem(video_path))
	video_folder = _folder(video_path)
	picked = []
	for item in files or []:
		path = item.get('name') or item.get('short_name') or ''
		if not path.lower().endswith(SUBTITLE_EXTENSIONS): continue
		try: size = int(item.get('size') or 0)
		except (TypeError, ValueError): size = 0
		if size and (size < MIN_SUBTITLE_BYTES or size > MAX_SUBTITLE_BYTES): continue
		tokens = set(_tokens(_stem(path)))
		if tokens & FORCED_TAGS: continue
		subtitle_stem = _plain(re.sub(r'(?i)[._ -](?:%s)$' % '|'.join(sorted(DUTCH_TAGS | ENGLISH_TAGS)), '', _stem(path)))
		same_stem = bool(video_stem) and subtitle_stem == video_stem
		if not same_stem:
			if episode_match is not None:
				if not episode_match(path): continue
			elif video_count > 1 and _folder(path) != video_folder: continue
		hint = language_hint(path)
		picked.append({'id': item.get('id'), 'name': os.path.basename(path.replace('\\', '/')), 'path': path, 'size': size,
					'same_stem': same_stem, 'language': hint, 'sdh': bool(tokens & SDH_TAGS)})
	picked.sort(key=lambda i: (i['language'] != 'Dutch', not i['same_stem'], i['language'] != 'English', i['sdh'], i['path'].lower()))
	return picked[:limit]
