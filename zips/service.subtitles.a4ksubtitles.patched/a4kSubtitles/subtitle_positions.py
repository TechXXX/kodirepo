# -*- coding: utf-8 -*-
"""Centre the position tags of an SRT subtitle before Kodi shows it.

Subtitles made from broadcast captions (PBS, BBC) put a `{\\an1}` (bottom left) or `{\\an7}`
(top left) in front of most lines, to sit near the speaker. Kodi obeys those tags, so the
lines end up in a corner, and an AI translation copies them. Lines keep their height
(bottom, middle or top) but are centred: an1-an3 lose the tag (Kodi's default is bottom
centre), an4-an6 become an5 and an7-an9 become an8. ASS/SSA files are left alone: their
positions are real typesetting.
"""

import json
import re

try:
    from .subtitle_durations import end_runaway_lines, lengthen_short_lines
    from .viewer_choice import remember_attached
except ImportError:  # loaded on its own, outside the package
    from subtitle_durations import end_runaway_lines, lengthen_short_lines
    from viewer_choice import remember_attached

POSITION_TAG = re.compile(r'\\an([1-9])')
TAG_BLOCK = re.compile(r'\{([^{}\n]*)\}')
CENTRED_EXTENSIONS = ('.srt',)
# Home-window property naming the subtitle a4k attached last and the video it was for, as JSON.
# Written from the service and from the subtitle-search plugin, read by `manual_sync`.
ACTIVE_SUBTITLE_PROP = 'a4k.active_subtitle'


def _centred(number):
    number = int(number)
    if number <= 3:
        return ''
    return '\\an5' if number <= 6 else '\\an8'


def _block(match):
    inner = match.group(1)
    if not POSITION_TAG.search(inner):
        return match.group(0)
    inner = POSITION_TAG.sub(lambda tag: _centred(tag.group(1)), inner)
    return '{%s}' % inner if inner else ''


def centre_text(text):
    """The text with every position tag centred; other tags and text are kept."""
    if '\\an' not in text:
        return text
    return TAG_BLOCK.sub(_block, text)


def centre_positions(path):
    """Rewrite an SRT file with centred position tags. Returns how many tags changed."""
    if not path or not str(path).lower().endswith(CENTRED_EXTENSIONS):
        return 0
    try:
        with open(path, 'rb') as handle:
            raw = handle.read()
    except (IOError, OSError):
        return 0
    # surrogateescape keeps any non-UTF-8 byte (cp1252 downloads) exactly as it was.
    text = raw.decode('utf-8', 'surrogateescape')
    centred = centre_text(text)
    if centred == text:
        return 0
    changed = sum(1 for tag in POSITION_TAG.finditer(text) if tag.group(1) not in '258')
    with open(path, 'wb') as handle:
        handle.write(centred.encode('utf-8', 'surrogateescape'))
    return changed


def set_subtitles(core, path):
    """Attach a subtitle to the playing video, with its position tags centred, runaway lines ended and too-short lines lengthened first."""
    changed = centre_positions(path)
    if changed:
        core.logger.debug('Centred %s subtitle position tags | file=%s' % (changed, path))
    try:
        ended = end_runaway_lines(path)
    except Exception:
        ended = 0
    if ended:
        core.logger.debug('Ended %s runaway subtitle lines before the next line | file=%s' % (ended, path))
    try:
        lengthened = lengthen_short_lines(path)
    except Exception:
        lengthened = 0
    if lengthened:
        core.logger.debug('Kept %s too-short subtitle lines up longer | file=%s' % (lengthened, path))
    core.kodi.xbmc.Player().setSubtitles(path)
    remember_active_subtitle(core, path)
    remember_attached(core, path)  # so a refreshing translation can tell its own file from the viewer's pick


def remember_active_subtitle(core, path):
    """Note which file a4k attached, so the OSD sync button knows what to sync."""
    try:
        video = core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
        core.kodi.set_property(ACTIVE_SUBTITLE_PROP, json.dumps({'path': path, 'video': video}))
    except Exception:
        pass
