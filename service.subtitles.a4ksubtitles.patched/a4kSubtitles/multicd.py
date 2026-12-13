"""Join a two-CD movie subtitle without guessing the length of disc one."""

import re

from a4kSubtitles import subtitle_sync as sync


def _cues(text):
    cues = []
    previous = -1
    for block in re.split(r'\n[ \t]*\n+', text.lstrip('\ufeff').strip()):
        lines = block.split('\n')
        if lines[0].strip().isdigit():
            lines.pop(0)
        timing = sync.TIMING_LINE.match(lines[0].strip()) if len(lines) >= 2 else None
        if not timing:
            raise ValueError('invalid SRT block')
        start = sync._parse_timestamp(timing.group('start'))
        end = sync._parse_timestamp(timing.group('end'))
        if start < previous or end <= start:
            raise ValueError('invalid SRT timeline')
        cues.append((start, end, '\n'.join(lines)))
        previous = start
    return cues


def _align(reference, cues, base):
    # The last line can precede the disc change by a long silent scene.
    # Search around it, then require a unique ordered fit for each disc.
    starts = [cue[0] + base for cue in cues]
    match = sync.find_offset(reference, starts, maximum_offset_ms=120000)
    if (not match or match['method'] != 'ordered'
            or match['matched_cues'] < max(30, len(starts) * 0.55)
            or match['mean_abs_residual_ms'] > 200):
        raise ValueError('no reliable full-length timing match')
    return base + match['offset_ms'] + match['median_residual_ms']


def join_discs(first, second, read_reference):
    """Keep CD1 on its own clock. A common shift belongs to normal auto-sync."""
    left, right = _cues(first), _cues(second)
    end = max(cue[1] for cue in left)
    shift = 0
    if right[0][0] < end:
        reference = sync.subtitle_starts(read_reference())
        shift = _align(reference, right, end) - _align(reference, left, 0)
        if shift + right[0][0] < end:
            raise ValueError('overlapping discs')

    blocks = []
    for cues, offset in ((left, 0), (right, shift)):
        for _, _, body in cues:
            if offset:
                timing, caption = body.split('\n', 1)
                body = sync.retime_srt(timing, offset) + '\n' + caption
            blocks.append('%d\n%s' % (len(blocks) + 1, body))
    return '\n\n'.join(blocks) + '\n', shift, len(blocks)
