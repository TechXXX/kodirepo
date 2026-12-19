# -*- coding: utf-8 -*-
"""Notice when the viewer picks another subtitle while a translation keeps refreshing its own.

A running AI translation re-attaches its file after each batch or chunk, and every
`setSubtitles` makes it the active stream again. Without this check, picking the
video's own English track in Kodi's subtitle list lasted only until the next refresh
(a few seconds). The rule: once Kodi has shown a4k's subtitle (subtitles on), a later
look that finds another stream or subtitles off means the viewer chose;
`state.viewer_chose_subtitle` is then set and the translation leaves the player alone
for the rest of this video. Switching between a4k's own external files (the live
translation and its `.autosync.` copy) is not seen as a choice.

a4k's subtitle is an external stream whose name matches a file a4k attached to this
video (`remember_attached`, called by `set_subtitles`). Any external stream used to
count, but Fen also attaches external files (subtitles shipped in the torrent): with a
Portuguese one in the list, Kodi showed it for a moment before a4k's translation and
it was taken for a4k's (2026-12-19), and a viewer who picked such a file was switched
back to the translation at the next refresh. When nothing was remembered for this
video, every external stream still counts, as before.

Imports nothing from a4k, so every module may use it.
"""

import json
import re

# After the first attach, wait at most this long for Kodi to show the subtitle.
CONFIRM_WAIT_SECONDS = 2.0
CONFIRM_STEP_SECONDS = 0.25
# Home-window property: the files a4k attached to the playing video, as JSON
# {'video': <path>, 'stems': ['show translated live nld', ...]}.
ATTACHED_SUBTITLES_PROP = 'a4k.attached_subtitles'
MAX_ATTACHED_STEMS = 30
EXTERNAL_SUFFIXES = (' (extern)', ' (external)')
SUBTITLE_EXTENSIONS = ('srt', 'ass', 'ssa', 'sub', 'vtt')
_TOKEN = re.compile(r'[a-z0-9]+')


def is_external_subtitle(subtitle):
    name = (subtitle.get('name') or '').lower()
    return subtitle.get('isexternal') is True or name.endswith(EXTERNAL_SUFFIXES)


def _tokens(text):
    return _TOKEN.findall((text or '').lower())


def _file_stem(path):
    base = (path or '').replace('\\', '/').rsplit('/', 1)[-1]
    if '.' in base:
        base = base.rsplit('.', 1)[0]
    return ' '.join(_tokens(base))


def _playing_video(core):
    try:
        return core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
    except Exception:
        return ''


def _remembered(core):
    try:
        data = json.loads(core.kodi.get_property(ATTACHED_SUBTITLES_PROP) or '{}')
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def remember_attached(core, path):
    """Note that a4k attached `path` to the playing video. Never raises."""
    try:
        stem = _file_stem(path)
        if not stem:
            return
        video = _playing_video(core)
        data = _remembered(core)
        stems = list(data.get('stems') or []) if data.get('video') == video else []
        if stem in stems:
            stems.remove(stem)
        stems = (stems + [stem])[-MAX_ATTACHED_STEMS:]
        core.kodi.set_property(ATTACHED_SUBTITLES_PROP, json.dumps({'video': video, 'stems': stems}))
    except Exception:
        pass


def _attached_stems(core):
    data = _remembered(core)
    if data.get('video') != _playing_video(core):
        return []
    return [stem.split() for stem in data.get('stems') or [] if stem]


def _shown_tokens(name):
    """Kodi's name for an external stream, as file-name tokens: '(extern)' and an extension dropped."""
    lowered = (name or '').lower().rstrip()
    for suffix in EXTERNAL_SUFFIXES:
        if lowered.endswith(suffix):
            lowered = lowered[:-len(suffix)]
            break
    tokens = _tokens(lowered)
    if tokens and tokens[-1] in SUBTITLE_EXTENSIONS:
        tokens = tokens[:-1]
    return tokens


def _same_file(shown, attached):
    # Kodi names an external file after its file name, without the language tag at the end
    # (`Show.translated.live.nld.srt` is listed as 'Show translated live (extern)').
    return bool(shown) and (shown == attached or (len(attached) == len(shown) + 1 and attached[:len(shown)] == shown))


def is_a4k_subtitle(core, subtitle):
    """True when `subtitle` (Kodi's current stream) is a file a4k attached to this video."""
    if not is_external_subtitle(subtitle):
        return False
    stems = _attached_stems(core)
    shown = _shown_tokens(subtitle.get('name'))
    if not stems or not shown:
        return True  # nothing to compare with: every external stream counts, as before
    return any(_same_file(shown, attached) for attached in stems)


def _player_subtitles(core):
    try:
        return core.kodi.get_kodi_player_subtitles() or {}
    except Exception:
        return {}


def _a4k_subtitle_on_screen(core, props):
    return bool(props.get('subtitleenabled')) and is_a4k_subtitle(core, props.get('currentsubtitle') or {})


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
    if _a4k_subtitle_on_screen(core, props):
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
        if _a4k_subtitle_on_screen(core, props):
            _note_on_screen(core, state, props)
            return
        if step < waits and wait_for_abort(CONFIRM_STEP_SECONDS):
            return
