# -*- coding: utf-8 -*-
"""Ask Fen Light to play the next source when this one's subtitle cannot be made to fit.

Miss Scarlet S04E03 (2026-12-19): Fen played a Russian voice-over release
(`MVO.Iyuno.Russia.WEB-DL`) whose only embedded subtitle track was Russian. The
only Dutch subtitle was made for a cut 7 minutes shorter: no shift, no per-section
fit and no English subtitle for AI translation fitted, so a4k kept a Dutch
subtitle that ran further off all episode. Another release of the same episode
was next in Fen's list. On S04E04 OpenSubtitles had a second Dutch file ("The
Diamond Feather", the same cut) that was compared and rejected as well; 3.23.85
asked for no skip when any other subtitle existed, so that episode kept playing.

When an automatic background sync ends that way, `request_source_skip` sets
`SOURCE_SKIP_PROP` on Kodi's home window, but only when all of these hold:

- the selected subtitle has no confirmed shift and no per-section fit,
- every other subtitle in the selected language was compared and rejected too
  (none left out by the limit of three),
- the AI English fallback found nothing (or AI translation is off),
- every embedded subtitle track Kodi lists is Russian.

Fen's player (`Player.check_subtitle_source_skip`) reads the request for the
source it is playing and moves on to the next source in its list, at the same
playback position. Fen decides whether a next source exists; a4k only reports.
The OSD sync button never asks for a skip.
"""

import json
import time

from a4kSubtitles.viewer_choice import is_external_subtitle

SOURCE_SKIP_PROP = 'subs.skip_source'
RUSSIAN_LANGUAGES = ('rus', 'ru', 'russian')


def embedded_subtitle_languages(core):
    """Languages of the video's own subtitle tracks (a4k's and Fen's external files left out)."""
    try:
        subtitles = (core.kodi.get_kodi_player_subtitles() or {}).get('subtitles') or []
    except Exception:
        return []
    return [(subtitle.get('language') or '').strip().lower()
            for subtitle in subtitles if not is_external_subtitle(subtitle)]


def only_russian_embedded(languages):
    return bool(languages) and all(language in RUSSIAN_LANGUAGES for language in languages)


def request_source_skip(core, playback_url, subfile, other_subtitles, compared, log):
    """Ask Fen for the next source when the conditions above hold. Returns True when asked."""
    if other_subtitles > compared:
        log('Background subtitle source skip not asked: %s of %s other subtitle(s) in this language were not compared' % (
            other_subtitles - compared, other_subtitles))
        return False
    languages = embedded_subtitle_languages(core)
    if not only_russian_embedded(languages):
        log('Background subtitle source skip not asked: embedded subtitle tracks are not only Russian | tracks=%s' % (
            ','.join(languages) or 'none'))
        return False
    core.kodi.set_property(SOURCE_SKIP_PROP, json.dumps({
        'playback_url': playback_url,
        'reason': 'dutch_subtitle_does_not_fit_russian_only_release',
        'subtitle': subfile,
        'embedded_subtitles': languages,
        'time': time.time(),
    }))
    log('Background subtitle source skip asked: no subtitle in this language fits and the video has only Russian subtitles | others_compared=%s | tracks=%s | subtitle=%s' % (
        compared, ','.join(languages), subfile))
    return True
