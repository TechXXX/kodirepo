# -*- coding: utf-8 -*-
"""Pick the right movie file inside a torrent that holds several videos.

Scrapers such as Torrentio list a file inside a bigger torrent under the movie
it is meant to be, but the debrid resolver only gets the torrent and used to
play its largest video. In a collection that is often another film (the
extended Return of the King for Fellowship), and a wrongly indexed torrent can
hold none of the movie at all: Apt Pupil (1998) played The.Good.Son.1993...mkv
on 2026-12-14.

Files are ranked by what their names say. Translated titles must keep working
(`Sposobnyi.Uchenik.1998.avi`, `Gladiador.mkv`), so the movie's year and its
alternative titles count as much as the English title:

  3  title (or alternative title) and the right year
  2  the right year, or the title without any year
  1  nothing to go by (`Chtivo.avi`, `title00.mkv`)
  0  another film's year: every year in the name is more than one year off

The largest file wins within a rank. When even the best file names another
film's year there is nothing to play and the source is skipped, so the next
source plays instead. That holds for a torrent with a single video too: the
Apt Pupil torrent above lists posters and text files beside one video, The
Good Son, so it never was a collection.

No Kodi imports: tests load this module directly.
"""

import re
import unicodedata

MATCH_TITLE_AND_YEAR, MATCH_YEAR_OR_TITLE, NO_EVIDENCE, OTHER_FILM = 3, 2, 1, 0
YEAR_TOLERANCE = 1
# A year needs a non-alphanumeric neighbour on both sides, so tags such as
# `descargas2020` or `x2652010` are not read as a year.
_YEAR = re.compile(r'(?<![0-9A-Za-z])((?:19|20)\d\d)(?![0-9A-Za-z])')
_EXTENSION = re.compile(r'\.[A-Za-z0-9]{2,4}$')


def _normalize(text):
	text = unicodedata.normalize('NFKD', text or '')
	text = ''.join(c for c in text if unicodedata.category(c) != 'Mn').lower().replace('&', ' and ')
	return ' %s ' % ' '.join(re.split(r'[\W_]+', text, flags=re.UNICODE)).strip()


def title_keys(title, aliases=None):
	"""Normalized titles to look for, with and without a leading article."""
	keys = []
	for value in [title] + list(aliases or []):
		key = _normalize(value).strip()
		if not key: continue
		for candidate in (key, re.sub(r'^(the|a|an) ', '', key)):
			# One-letter leftovers ("a", "m") would match almost any file name.
			if len(candidate.replace(' ', '')) >= 2 and candidate not in keys: keys.append(candidate)
	return keys


def match_rank(filename, keys, year):
	name = _normalize(_EXTENSION.sub('', filename or ''))
	found = [key for key in keys if ' %s ' % key in name]
	has_title = bool(found)
	# A title that is or holds a year (1917, Blade Runner 2049) is not a release year.
	for key in sorted(found, key=len, reverse=True): name = name.replace(' %s ' % key, '  ')
	years = [int(value) for value in _YEAR.findall(name)]
	try: year = int(year)
	except (TypeError, ValueError): year = None
	if year and years:
		if not any(abs(found - year) <= YEAR_TOLERANCE for found in years): return OTHER_FILM
		return MATCH_TITLE_AND_YEAR if has_title else MATCH_YEAR_OR_TITLE
	return MATCH_YEAR_OR_TITLE if has_title else NO_EVIDENCE


def pick_movie_files(files, title, year=None, aliases=None):
	"""Order video files best first; return (files, reason).

	`files` are dicts with `filename` and `size`. The result is empty when every
	video names another film's year (reason `other_film`). Reasons: single_file,
	ranked, other_film, empty.
	"""
	files = list(files or [])
	if not files: return [], 'empty'
	keys = title_keys(title, aliases)
	ranked = sorted(files, key=lambda item: (match_rank(item.get('filename'), keys, year), item.get('size') or 0), reverse=True)
	if match_rank(ranked[0].get('filename'), keys, year) == OTHER_FILM: return [], 'other_film'
	return ranked, 'single_file' if len(ranked) == 1 else 'ranked'
