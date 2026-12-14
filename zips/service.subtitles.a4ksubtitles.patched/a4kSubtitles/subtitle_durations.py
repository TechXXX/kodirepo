# -*- coding: utf-8 -*-
"""Keep too-short SRT lines on screen long enough to read, before Kodi shows them.

Some subtitles are timed to the speech so tightly that most lines flash by: the English
.srt in the YTS torrent of Hansel & Gretel's Halloween (2026) shows a line for 0.67 s on
average, and an AI translation copies those times. Only a line's end time is moved:
start times are never touched, so lines still appear with the speech. A line is kept
up for its reading time (MIN_SECONDS, longer for more text, at most MAX_SECONDS), but
never past GAP_SECONDS before the next line starts. Running it twice changes nothing more.

Only a file that flashes as a whole is changed: half its lines or more shorter than
FLASHING_MEDIAN_SECONDS. Normal subtitles (median 1.8-3.4 s in 28 files checked on
2026-12-14) are left exactly as they are; the YTS file's median is 0.67 s.

A runaway line is ended in every file: one that lasts over RUNAWAY_SECONDS while at least
two later lines start during it, a typo in its end time. Elf's OpenSubtitles Dutch file
(2026-12-14) has "Dat weet ik." from 00:14:32 to 00:29:03, under 205 later lines. It is
ended at its reading time (at least RUNAWAY_KEEP_SECONDS), before the next line.
"""

import re

MIN_SECONDS = 1.2
MAX_SECONDS = 6.0
CHARS_PER_SECOND = 15.0
GAP_SECONDS = 0.08
FLASHING_MEDIAN_SECONDS = 1.3
RUNAWAY_SECONDS = 10.0
RUNAWAY_KEEP_SECONDS = 2.0
EXTENSIONS = ('.srt',)

TIMECODE = re.compile(
    r'^(?P<indent>[ \t]*)(?P<start>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})(?P<arrow>[ \t]*-->[ \t]*)'
    r'(?P<end>\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})', re.M)
TAGS = re.compile(r'<[^>]*>|\{[^}]*\}')


def _seconds(stamp):
    hours, minutes, rest = stamp.replace('.', ',').split(':')
    seconds, millis = rest.split(',')
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis.ljust(3, '0')) / 1000.0


def _stamp(seconds, like):
    millis_total = int(round(seconds * 1000))
    hours, rest = divmod(millis_total, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, millis = divmod(rest, 1000)
    separator = ',' if ',' in like else '.'
    return '%02d:%02d:%02d%s%03d' % (hours, minutes, secs, separator, millis)


def _reading_seconds(text):
    letters = len(''.join(TAGS.sub('', text).split()))
    return min(MAX_SECONDS, max(MIN_SECONDS, letters / CHARS_PER_SECOND))


def lengthen_text(text):
    """The SRT text with too-short lines kept up longer; returns (text, lines changed)."""
    matches = list(TIMECODE.finditer(text))
    if not matches:
        return text, 0
    starts = [_seconds(match.group('start')) for match in matches]
    durations = sorted(_seconds(match.group('end')) - start for match, start in zip(matches, starts))
    if durations[len(durations) // 2] >= FLASHING_MEDIAN_SECONDS:
        return text, 0
    pieces, position, changed = [], 0, 0
    for index, match in enumerate(matches):
        start, end = starts[index], _seconds(match.group('end'))
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():body_end]
        body = body.split('\n\n', 1)[0].split('\r\n\r\n', 1)[0]
        target = start + _reading_seconds(body)
        if index + 1 < len(matches):
            later = [value for value in starts[index + 1:index + 4] if value > start]
            if later:
                target = min(target, min(later) - GAP_SECONDS)
        if target - end >= 0.05:
            pieces.append(text[position:match.start('end')])
            pieces.append(_stamp(target, match.group('end')))
            position = match.end('end')
            changed += 1
    if not changed:
        return text, 0
    pieces.append(text[position:])
    return ''.join(pieces), changed


def end_runaway_text(text):
    """The SRT text with runaway lines ended; returns (text, lines changed)."""
    matches = list(TIMECODE.finditer(text))
    if len(matches) < 3:
        return text, 0
    starts = [_seconds(match.group('start')) for match in matches]
    pieces, position, changed = [], 0, 0
    for index, match in enumerate(matches):
        start, end = starts[index], _seconds(match.group('end'))
        if end - start <= RUNAWAY_SECONDS:
            continue
        later = [value for value in starts[index + 1:] if start < value < end]
        if len(later) < 2:
            continue
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end():body_end].split('\n\n', 1)[0].split('\r\n\r\n', 1)[0]
        target = min(start + max(RUNAWAY_KEEP_SECONDS, _reading_seconds(body)), min(later) - GAP_SECONDS)
        if target <= start:
            continue
        pieces.append(text[position:match.start('end')])
        pieces.append(_stamp(target, match.group('end')))
        position = match.end('end')
        changed += 1
    if not changed:
        return text, 0
    pieces.append(text[position:])
    return ''.join(pieces), changed


def _rewrite(path, change):
    if not path or not str(path).lower().endswith(EXTENSIONS):
        return 0
    try:
        with open(path, 'rb') as handle:
            raw = handle.read()
    except (IOError, OSError):
        return 0
    # surrogateescape keeps any non-UTF-8 byte (cp1252 downloads) exactly as it was.
    text = raw.decode('utf-8', 'surrogateescape')
    try:
        changed_text, changed = change(text)
    except (ValueError, IndexError):
        return 0
    if not changed:
        return 0
    with open(path, 'wb') as handle:
        handle.write(changed_text.encode('utf-8', 'surrogateescape'))
    return changed


def end_runaway_lines(path):
    """Rewrite an SRT file with runaway lines ended. Returns how many lines changed."""
    return _rewrite(path, end_runaway_text)


def lengthen_short_lines(path):
    """Rewrite an SRT file with too-short lines kept up longer. Returns how many lines changed."""
    return _rewrite(path, lengthen_text)
