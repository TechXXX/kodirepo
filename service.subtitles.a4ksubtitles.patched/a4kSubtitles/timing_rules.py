# -*- coding: utf-8 -*-
"""When a timing match is strong enough to retime or replace a subtitle.

Shared by background subtitle sync (`background_sync.py`) and the AI source
timing check (`ai_source_timing.py`). The cue matching itself lives in
`subtitle_sync.py`; this module only decides what to do with its result.
"""

import os
import re

from a4kSubtitles.subtitle_sync import find_best_offset

# Both retiming the selected subtitle and replacing it with an alternative
# change what Kodi renders. Require the same evidence for either operation.
# Not higher: a file without a subtitle Cue index is sampled until about 30 starts
# (subtitle_sync.SAMPLE_ENOUGH_STARTS), so 30-42 starts is a normal full track there (Elf).
FALLBACK_MIN_EMBEDDED_CUES = 16
FALLBACK_MIN_EXTERNAL_CUES = 30
FALLBACK_MIN_MATCHED_CUES = 8
FALLBACK_MAX_RESIDUAL_MS = 250
# Matched cues must reach this multiple of what the scan pairs by chance.
FALLBACK_MIN_CHANCE_RATIO = 1.5
# A small shift is the English reference's timing style (CC that lags the dialogue, loosely
# timed web subtitles), not a desync, and a good Dutch subtitle is often timed better than the
# reference. Real desyncs in a week of logs were whole seconds (1.3-8.1 s: another cut or
# intro); 13 of 18 corrections were 0.2-0.6 s and are no longer made. 0.8 s, not 1 s: a Dutch
# subtitle 0.9 s late (Dexter: Resurrection S02E07, 547 matched cues) was visibly off and had to
# be fixed with the sync button.
MIN_RETIME_MS = 800
# The OSD sync button: the viewer sees the subtitle is off, so a confirmed shift from this size
# up is made. Below it the measured offset is noise of the cue-start match.
MANUAL_MIN_RETIME_MS = 200

# Reading the embedded timing can pull tens of megabytes. Do not start it until
# this many seconds after the video started, so it does not compete with Kodi
# buffering the start of the video. The subtitle itself is attached earlier.
TIMING_READ_START_DELAY_SECONDS = 5.0


def fallback_match_is_confirmed(result):
    """Return whether a timing result is safe enough to replace a subtitle."""
    if not result or result.get('matched_cues', 0) < FALLBACK_MIN_MATCHED_CUES:
        return False

    # The histogram fallback can count the same embedded event more than once
    # and reports only a median residual. Keep it for diagnostics, but require
    # the ordered one-to-one match before changing Kodi's active subtitle.
    if result.get('method') == 'histogram':
        return False

    # Subtitles for another video (or another cut) still pair 15-20% of their
    # cues by coincidence on a dense timeline, at roughly any offset, with a
    # mean residual near 200 ms. Apt Pupil (2026-12-14) against a mislabeled
    # TorBox file "matched" 166 cues at -10.1 s where chance alone gave 137,
    # and the Dutch translation ran 10 s early on the wrong film. A real
    # alignment stands well clear of chance (The Mist: 866 against 358).
    chance = result.get('chance_matches')
    if chance and result['matched_cues'] < chance * FALLBACK_MIN_CHANCE_RATIO:
        return False

    # The accepted ordered match must also have tightly clustered starts.
    residual = result.get('mean_abs_residual_ms')
    if residual is None:
        residual = abs(result.get('median_residual_ms', FALLBACK_MAX_RESIDUAL_MS + 1))
    return residual <= FALLBACK_MAX_RESIDUAL_MS


def fallback_match_rank(result):
    """Prefer more shared starts, then a tighter fit and less correction."""
    return (
        result.get('matched_cues', 0),
        -result.get('mean_abs_residual_ms', abs(result.get('median_residual_ms', 0))),
        -abs(result.get('offset_ms', 0)),
    )


# A normal (non-SDH/HI) timeline or subtitle wins over a hearing-impaired one when its ordered
# evidence is nearly as strong: sound descriptions add cues that can create extra chance matches,
# and a translated HI subtitle carries them into the Dutch text.
NORMAL_PREFERENCE_MATCH_RATIO = 0.9
NORMAL_PREFERENCE_EXTRA_RESIDUAL_MS = 25

_HEARING_IMPAIRED_NAME = re.compile(r'(?:^|[ ._\-\[(])(?:hi|sdh)(?:$|[ ._\-\])])', re.I)


def normal_is_nearly_as_strong(normal, strongest):
    return (normal['matched_cues'] >= strongest['matched_cues'] * NORMAL_PREFERENCE_MATCH_RATIO and
            normal.get('mean_abs_residual_ms', 0) <= strongest.get('mean_abs_residual_ms', 0) + NORMAL_PREFERENCE_EXTRA_RESIDUAL_MS)


def is_hearing_impaired_result(result, name=''):
    """A search result for a hearing-impaired (HI/SDH) subtitle, by its flag or its name."""
    result = result or {}
    flag = result.get('impaired')
    if flag is None:
        flag = (result.get('action_args') or {}).get('impaired')
    if isinstance(flag, str):
        flag = flag.strip().lower() in ('true', '1', 'yes')
    if flag:
        return True
    names = [name, result.get('name') or '', (result.get('action_args') or {}).get('filename') or '']
    return any(_HEARING_IMPAIRED_NAME.search(value) for value in names if value)


def pick_confirmed_candidate(confirmed):
    """Best of `(item, match_result, hearing_impaired)` candidates that all passed the fixed-offset check.

    The best fit wins, except that a normal subtitle beats a hearing-impaired one when its
    evidence is nearly as strong (same rule as the reference-track choice). Returns
    `(chosen, preferred_normal_over)`: the second is the HI candidate it beat, or None.
    """
    best = max(confirmed, key=lambda candidate: fallback_match_rank(candidate[1]))
    if not best[2]:
        return best, None
    normal = [candidate for candidate in confirmed if not candidate[2]]
    if not normal:
        return best, None
    best_normal = max(normal, key=lambda candidate: fallback_match_rank(candidate[1]))
    if normal_is_nearly_as_strong(best_normal[1], best[1]):
        return best_normal, best
    return best, None


def best_embedded_match(reference_candidates, target_starts):
    """Use non-SDH timing when it is as convincing as the SDH timeline."""
    strongest = find_best_offset(reference_candidates, target_starts)
    if not strongest or not strongest.get('is_sdh'):
        return strongest

    normal_tracks = [candidate for candidate in reference_candidates if not candidate.get('is_sdh')]
    normal = find_best_offset(normal_tracks, target_starts)
    if not fallback_match_is_confirmed(normal):
        return strongest
    if not fallback_match_is_confirmed(strongest):
        return normal

    # SDH adds sound descriptions that can create extra chance cue matches.
    # Prefer the normal track when its ordered evidence is nearly as strong.
    if normal_is_nearly_as_strong(normal, strongest):
        return normal
    return strongest


def offset_to_apply(result, min_retime_ms=MIN_RETIME_MS):
    """The shift to make: 0 under MIN_RETIME_MS, which is timing style rather than a desync.

    The sync button passes MANUAL_MIN_RETIME_MS.
    """
    offset_ms = result.get('offset_ms', 0)
    if abs(offset_ms) < min_retime_ms:
        return 0
    return offset_ms


def autosync_path(path, offset_ms):
    """Spell out the sign because Kodi drops punctuation in stream labels."""
    root, extension = os.path.splitext(path)
    direction = 'plus' if offset_ms > 0 else 'minus'
    return '%s.autosync.%s%dms%s' % (root, direction, abs(offset_ms), extension or '.srt')


def section_autosync_path(path, sections):
    """Name a per-section retimed copy, e.g. `.autosync.3sections.srt`."""
    root, extension = os.path.splitext(path)
    return '%s.autosync.%dsections%s' % (root, len(sections), extension or '.srt')


def describe_sections(sections):
    """`from 6s -100ms (21/23), from 116s +1400ms (99/124)` for the log."""
    return ', '.join(
        'from %ds %+dms (%d/%d)' % (
            section['start_ms'] // 1000, section['offset_ms'], section['matched_cues'], section['cues'],
        )
        for section in sections
    )


def wait_before_timing_reads(core, monitor, playback_started_at, log_prefix):
    """Hold the embedded timing reads until TIMING_READ_START_DELAY_SECONDS after playback start.

    Returns False when Kodi is shutting down. `playback_started_at` 0 (unknown) does not wait.
    """
    if not playback_started_at:
        return True
    remaining = playback_started_at + TIMING_READ_START_DELAY_SECONDS - core.time.time()
    if remaining <= 0:
        return True
    core.logger.debug('%s waiting %.1fs after playback start before reading the video timing' % (log_prefix, remaining))
    return not monitor.waitForAbort(remaining)


def eligible_reference_candidates(reference_candidates):
    """Embedded tracks with enough cues to judge timing by."""
    return [
        candidate for candidate in reference_candidates
        if len(candidate.get('starts') or []) >= FALLBACK_MIN_EMBEDDED_CUES
    ]


def describe_reference(reference_candidates):
    """Which embedded tracks serve as the timing reference, for the log."""
    if not reference_candidates:
        return 'tier=none'
    tier = reference_candidates[0].get('reference_tier') or 'english_text'
    tracks = ','.join(
        '%s:%s:%s:%s' % (
            candidate.get('track_number'), candidate.get('language') or '?',
            candidate.get('codec') or '?', len(candidate.get('starts') or []),
        )
        for candidate in reference_candidates
    )
    return 'tier=%s | tracks=%s' % (tier, tracks)


def max_embedded_cues(reference_candidates):
    return max([len(candidate.get('starts') or []) for candidate in reference_candidates] or [0])
