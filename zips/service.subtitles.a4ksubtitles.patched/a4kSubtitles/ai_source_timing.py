# -*- coding: utf-8 -*-
"""Check the English source of a full-file AI translation against the video's timing.

Translated cues keep the source timing, so the Dutch result can only line up
with the video if the English source does. The translation starts at once and
this check runs beside it (`start_source_verification`), with the same full
probe the Dutch subtitle path runs in the background: the source is compared
with the embedded English cue timings of the playing video. An aligned source,
or too little evidence, leaves the translation alone; a confirmed fixed offset
is applied to the translated cues; a source that does not match is replaced by
the best-timed of up to three other subtitles in the source language, or fitted
per section (broadcast ad breaks) when nothing fits with one shift, and the
translation restarts from it. When no downloaded subtitle fits at all, the
video's own English text track is the new source (`EMBEDDED_SOURCE`, read
and translated while the video plays by `embedded_translate`). The timing reads wait until `TIMING_READ_START_DELAY_SECONDS` after
playback start. Log lines start with `AI source timing`.
"""

import collections
import threading

from a4kSubtitles import selector_handoff as selector
from a4kSubtitles.embedded_translate import EMBEDDED_SOURCE, embedded_track_available
from a4kSubtitles.subtitle_sync import (
    MAX_READ_SECONDS,
    embedded_cue_candidates,
    find_best_section_offsets,
    retime_srt,
    retime_srt_sections,
    subtitle_starts,
)
from a4kSubtitles.timing_rules import (
    FALLBACK_MIN_EXTERNAL_CUES,
    autosync_path,
    best_embedded_match,
    describe_reference,
    describe_sections,
    eligible_reference_candidates,
    fallback_match_is_confirmed,
    fallback_match_rank,
    is_hearing_impaired_result,
    max_embedded_cues,
    offset_to_apply,
    pick_confirmed_candidate,
    section_autosync_path,
    wait_before_timing_reads,
)

# The check runs beside the translation, so it gets the same full budget as
# background sync; sampling uses it only for a file whose Cue index lists too
# few subtitle starts, and stops early once it has enough. A file without a
# subtitle Cue index reports too little evidence and the translation is kept.
AI_SOURCE_TIMING_MAX_SECONDS = MAX_READ_SECONDS
AI_SOURCE_MAX_ALTERNATIVES = 3


def read_srt_starts(path):
    with open(path, 'rb') as handle:
        text = handle.read().decode('utf-8-sig')
    return text, subtitle_starts(text)


def timed_copy(path, text, result):
    """Return path, or a retimed copy when the match needs a real shift."""
    offset_ms = offset_to_apply(result)
    if not offset_ms:
        return path, 0
    output_file = autosync_path(path, offset_ms)
    with open(output_file, 'w', encoding='utf-8') as handle:
        handle.write(retime_srt(text, offset_ms))
    return output_file, offset_ms


def best_timed_alternative_source(ctx, reference_candidates, selected_result, language, rejected=None):
    """Download up to three other subtitles in the source language and keep the best confirmed timing match.

    With `rejected` (a list), alternatives that fail the fixed-offset check are added to it as
    (path, text, starts, name) and their files are kept for the per-section last resort; the caller removes them.
    """
    core, api = ctx.core, ctx.api
    try:
        alternatives = api.search({
            'action': 'search',
            'languages': language,
            'preferredlanguage': language,
        }) or []
    except Exception as exc:
        core.logger.debug('AI source timing: alternative search failed: %s' % exc)
        return None

    selected_identity = selector.result_identity(selected_result)
    confirmed, downloaded, attempted = [], [], 0
    for alternative in alternatives:
        if selector.result_identity(alternative) == selected_identity:
            continue
        attempted += 1
        if attempted > AI_SOURCE_MAX_ALTERNATIVES:
            break
        name = selector.matched_subtitle_name(alternative)
        try:
            alternative_file = api.download(alternative, preserve_existing=True)
            if not alternative_file:
                continue
            downloaded.append(alternative_file)
            text, starts = read_srt_starts(alternative_file)
            if len(starts) < FALLBACK_MIN_EXTERNAL_CUES:
                core.logger.debug('AI source timing: rejected alternative, too few cues | subtitle=%s | cues=%s' % (name, len(starts)))
                continue
            result = best_embedded_match(reference_candidates, starts)
            if not fallback_match_is_confirmed(result):
                core.logger.debug('AI source timing: rejected alternative, no strong timing match | subtitle=%s | result=%s' % (name, result))
                if rejected is not None:
                    rejected.append((alternative_file, text, starts, name))
                continue
            core.logger.debug('AI source timing: confirmed alternative | subtitle=%s | result=%s' % (name, result))
            confirmed.append(((alternative_file, text, name), result, is_hearing_impaired_result(alternative, name)))
        except Exception as exc:
            core.logger.debug('AI source timing: alternative comparison failed | subtitle=%s | error=%s' % (name, exc))

    best = None
    if confirmed:
        chosen, beaten_hi = pick_confirmed_candidate(confirmed)
        if beaten_hi:
            core.logger.debug('AI source timing: preferring the normal subtitle over the hearing-impaired one | normal=%s | hearing_impaired=%s' % (
                chosen[0][2], beaten_hi[0][2]))
        (best_file, best_text, best_name), best_result, _hi = chosen
        best = (best_file, best_text, best_result, best_name)
    kept = set(item[0] for item in rejected or [])
    for path in downloaded:
        if (best is None or path != best[0]) and path not in kept:
            try:
                core.os.remove(path)
            except Exception:
                pass
    if best is None:
        core.logger.debug('AI source timing: no alternative matched the embedded timing | compared=%s' % min(attempted, AI_SOURCE_MAX_ALTERNATIVES))
        return None

    alternative_file, text, result, name = best
    output_file, offset_ms = timed_copy(alternative_file, text, result)
    core.logger.debug(
        'AI source timing: translating better-timed alternative | subtitle=%s | applied_offset_ms=%s | matched_cues=%s | file=%s' % (
            name, offset_ms, result.get('matched_cues'), output_file,
        )
    )
    return output_file


def best_sectioned_source(ctx, reference_candidates, candidates):
    """Last resort: fit a source per section (broadcast ad breaks), as background sync does.

    Only a source whose sections explain far more of its cues than any single shift is used.
    Returns the best `(path, text, result, name)` candidate, or None.
    """
    core = ctx.core
    best = None
    for candidate_file, candidate_text, candidate_starts, candidate_name in candidates:
        if len(candidate_starts) < FALLBACK_MIN_EXTERNAL_CUES:
            continue
        try:
            result = find_best_section_offsets(reference_candidates, candidate_starts)
        except Exception as exc:
            core.logger.debug('AI source timing: section fit failed | subtitle=%s | error=%s' % (candidate_name, exc))
            continue
        if not result:
            core.logger.debug('AI source timing: no clean per-section fit | subtitle=%s | cues=%s' % (candidate_name, len(candidate_starts)))
            continue
        ratio = result['matched_cues'] / float(result['target_cues'])
        if best is None or ratio > best[0]:
            best = (ratio, candidate_file, candidate_text, result, candidate_name)
    return best[1:] if best else None


SourceCheck = collections.namedtuple('SourceCheck', 'path kind offset_ms sections')
SourceCheck.__new__.__defaults__ = (0, None)
SourceCheck.__doc__ = """Outcome of the source timing check.

`kind` is one of:
- skipped, no_evidence, aligned, unmatched: keep the source as it is (`path` is the original);
- offset: the source is `offset_ms` away from the video, as a whole;
- sections: the source itself fits per section (`sections`, as `retime_srt_sections` takes them);
- alternative: translate `path` instead, a better-timed (already retimed) other subtitle.

For offset and sections the translation of the original only needs retiming: its cues keep the
source timing, so no file is written here.
"""


def check_ai_source(ctx, subfile, selected_result, language):
    """Compare the English source with the video's embedded timing; return a `SourceCheck`.

    None when playback stopped or changed while waiting for the timing reads, so
    nothing is done for nobody.
    """
    core = ctx.core
    try:
        if not core.kodi.get_bool_setting('general', 'auto_sync_subtitles'):
            core.logger.debug('AI source timing check skipped: auto-sync setting is disabled')
            return SourceCheck(subfile, 'skipped')
    except Exception:
        return SourceCheck(subfile, 'skipped')

    playback_url = selector.direct_playback_url(core)
    if not playback_url:
        core.logger.debug('AI source timing check skipped: no direct playback URL')
        return SourceCheck(subfile, 'skipped')

    try:
        text, starts = read_srt_starts(subfile)
    except Exception as exc:
        core.logger.debug('AI source timing check skipped: subtitle unreadable | error=%s' % exc)
        return SourceCheck(subfile, 'skipped')

    playing_file = core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
    if not wait_before_timing_reads(core, ctx.monitor, ctx.state.playback_started_at, 'AI source timing'):
        return None
    if (not core.kodi.xbmc.Player().isPlayingVideo()
            or (core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or '') != playing_file):
        core.logger.debug('AI source timing: playback stopped or changed during the start delay, not checking')
        return None

    reference_candidates = embedded_cue_candidates(playback_url, max_seconds=AI_SOURCE_TIMING_MAX_SECONDS)
    eligible = eligible_reference_candidates(reference_candidates)
    embedded_cues = max_embedded_cues(reference_candidates)
    core.logger.debug(
        'AI source timing probe | embedded_tracks=%s | embedded_cues=%s | subtitle_cues=%s' % (
            len(reference_candidates), embedded_cues, len(starts),
        )
    )
    if reference_candidates:
        core.logger.debug('AI source timing reference | %s' % describe_reference(reference_candidates))
    if not eligible or len(starts) < FALLBACK_MIN_EXTERNAL_CUES:
        core.logger.debug('AI source timing: not enough embedded timing evidence, translating the subtitle as downloaded')
        return SourceCheck(subfile, 'no_evidence')

    result = best_embedded_match(eligible, starts)
    if fallback_match_is_confirmed(result):
        # One shift can be confirmed by only the largest section of a stepped subtitle (ad breaks):
        # a per-section fit that explains clearly more cues (find_section_offsets' own rules) wins.
        sectioned = find_best_section_offsets(eligible, starts)
        if sectioned:
            core.logger.debug(
                'AI source timing: per-section fit beats one shift | one_shift_matches=%s | matched_cues=%s/%s | track=%s | sections=%s' % (
                    sectioned['one_shift_matches'], sectioned['matched_cues'], sectioned['target_cues'],
                    sectioned.get('track_number'), describe_sections(sectioned['sections']),
                )
            )
            return SourceCheck(subfile, 'sections', 0, sectioned['sections'])
        offset_ms = offset_to_apply(result)
        if offset_ms:
            core.logger.debug(
                'AI source timing: source is a fixed offset from the video | offset_ms=%s | matched_cues=%s' % (
                    offset_ms, result.get('matched_cues'),
                )
            )
            return SourceCheck(subfile, 'offset', offset_ms)
        core.logger.debug(
            'AI source timing: source matches embedded timing | detected_offset_ms=%s | matched_cues=%s' % (
                result.get('offset_ms'), result.get('matched_cues'),
            )
        )
        return SourceCheck(subfile, 'aligned')

    core.logger.debug('AI source timing: source does not match embedded timing | result=%s' % result)
    rejected = [(subfile, text, starts, core.os.path.basename(subfile))]
    try:
        alternative = best_timed_alternative_source(ctx, eligible, selected_result, language, rejected)
        if alternative:
            return SourceCheck(alternative, 'alternative')
        best = best_sectioned_source(ctx, eligible, rejected)
        if best:
            candidate_file, candidate_text, section_result, candidate_name = best
            sections = section_result['sections']
            if candidate_file == subfile:
                core.logger.debug(
                    'AI source timing: source fits per section | matched_cues=%s/%s | track=%s | sections=%s' % (
                        section_result['matched_cues'], section_result['target_cues'],
                        section_result.get('track_number'), describe_sections(sections),
                    )
                )
                return SourceCheck(subfile, 'sections', 0, sections)
            output_file = section_autosync_path(candidate_file, sections)
            with open(output_file, 'w', encoding='utf-8') as handle:
                handle.write(retime_srt_sections(candidate_text, sections))
            core.logger.debug(
                'AI source timing: translating per-section fitted source | subtitle=%s | matched_cues=%s/%s | track=%s | sections=%s | file=%s' % (
                    candidate_name, section_result['matched_cues'], section_result['target_cues'],
                    section_result.get('track_number'), describe_sections(sections), output_file,
                )
            )
            return SourceCheck(output_file, 'alternative')
    finally:
        for path, _text, _starts, _name in rejected[1:]:
            try:
                core.os.remove(path)
            except Exception:
                pass
    if embedded_track_available(ctx):
        core.logger.debug('AI source timing: no downloaded subtitle matched; translating the video\'s own English track instead')
        return SourceCheck(EMBEDDED_SOURCE, 'alternative')
    core.logger.info('AI source timing: no subtitle matched the embedded timing; translating the selected one anyway')
    return SourceCheck(subfile, 'unmatched')


def start_source_verification(ctx, subfile, selected_result, language, playback_is_current, on_retime, on_replacement):
    """Check a source that is already being translated, in the background.

    The translation starts at once; this runs the full source check beside it.
    A fixed offset or a per-section fit of the source goes to `on_retime(fix)`, with `fix`
    `('offset', ms)` or `('sections', sections)`: the translation retimes its cues. A better
    other subtitle goes to `on_replacement(path)`: the translation restarts from it. Anything
    else leaves the translation alone. Both callbacks return True when they took effect.
    """
    core, state = ctx.core, ctx.state
    key = 'ai|%s' % subfile
    if key in state.sync_started_subfiles:
        return False
    state.sync_started_subfiles.add(key)

    def worker():
        try:
            if not playback_is_current():
                return
            check = check_ai_source(ctx, subfile, selected_result, language)
            if check is None or not playback_is_current():
                return
            if check.kind == 'offset':
                if on_retime(('offset', check.offset_ms)):
                    core.logger.debug('AI source timing: shifted the running translation | offset_ms=%s' % check.offset_ms)
            elif check.kind == 'sections':
                if on_retime(('sections', check.sections)):
                    core.logger.debug('AI source timing: retimed the running translation per section | sections=%s' % describe_sections(check.sections))
            elif check.kind == 'alternative':
                core.logger.debug('AI source timing: restarting the translation from a better-timed source | file=%s' % check.path)
                on_replacement(check.path)
            else:
                core.logger.debug('AI source timing: kept the running translation | kind=%s' % check.kind)
        except Exception as exc:
            core.logger.debug('AI source timing verification failed: %s' % exc)

    thread = threading.Thread(target=worker, name='a4k-ai-source-verification')
    thread.daemon = True
    thread.start()
    return True
