# -*- coding: utf-8 -*-
"""Notice when the viewer picks another subtitle while a translation keeps refreshing its own.

A running AI translation re-attaches its file after each batch or chunk, and every
`setSubtitles` makes it the active stream again. Without this check, picking the
video's own English track in Kodi's subtitle list lasted only until the next refresh
(a few seconds). The rule: once Kodi has shown a4k's subtitle (an external stream,
subtitles on), a later look that finds an embedded stream or subtitles off means the
viewer chose; `state.viewer_chose_subtitle` is then set and the translation leaves
the player alone for the rest of this video. Switching between a4k's own external
files (the live translation and its `.autosync.` copy) is not seen as a choice.

Imports nothing from a4k, so every module may use it.
"""

# After the first attach, wait at most this long for Kodi to show the subtitle.
CONFIRM_WAIT_SECONDS = 2.0
CONFIRM_STEP_SECONDS = 0.25


def is_external_subtitle(subtitle):
    name = (subtitle.get('name') or '').lower()
    return subtitle.get('isexternal') is True or name.endswith((' (extern)', ' (external)'))


def _player_subtitles(core):
    try:
        return core.kodi.get_kodi_player_subtitles() or {}
    except Exception:
        return {}


def _a4k_subtitle_on_screen(props):
    return bool(props.get('subtitleenabled')) and is_external_subtitle(props.get('currentsubtitle') or {})


def _describe(props):
    current = props.get('currentsubtitle') or {}
    return 'enabled=%s | index=%s | language=%s | name=%s' % (
        bool(props.get('subtitleenabled')), current.get('index'), current.get('language') or '', current.get('name') or '',
    )


def _note_on_screen(core, state, props):
    if not state.live_subtitle_seen:
        state.live_subtitle_seen = True
        core.logger.debug('Live AI subtitle is on screen | %s' % _describe(props))


def viewer_chose_other_subtitle(core, state):
    """True once the viewer moved off a4k's subtitle during this video. Call before each re-attach."""
    if state.viewer_chose_subtitle:
        return True
    props = _player_subtitles(core)
    if not props.get('currentsubtitle'):
        # Kodi did not answer, or the player just closed (no current stream): no choice was made.
        return False
    if _a4k_subtitle_on_screen(props):
        _note_on_screen(core, state, props)
        return False
    if not state.live_subtitle_seen:
        return False  # a4k's subtitle was never on screen yet: nothing to undo
    state.viewer_chose_subtitle = True
    core.logger.debug('Viewer chose another subtitle; the AI translation stops replacing it | %s' % _describe(props))
    return True


def confirm_live_subtitle_shown(core, state, wait_for_abort):
    """After an attach: note once that Kodi shows a4k's subtitle, waiting a little the first time.

    Without the note, a switch made before the next refresh could not be told apart from
    Kodi still applying the first attach.
    """
    if state.live_subtitle_seen:
        return
    waits = 0 if state.live_subtitle_wait_spent else int(CONFIRM_WAIT_SECONDS / CONFIRM_STEP_SECONDS)
    state.live_subtitle_wait_spent = True
    for step in range(waits + 1):
        props = _player_subtitles(core)
        if _a4k_subtitle_on_screen(props):
            _note_on_screen(core, state, props)
            return
        if step < waits and wait_for_abort(CONFIRM_STEP_SECONDS):
            return
