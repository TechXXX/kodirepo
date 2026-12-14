# -*- coding: utf-8 -*-
"""The OSD sync button: check the subtitle on screen against the video's own timing, now.

The skin's button sets the Home-window property `a4k.manual_sync`
(`SetProperty(a4k.manual_sync,1,home)`); the service loop takes it at its next
poll (at most a second later) and calls `run_manual_sync`. That finds the
subtitle a4k attached last (`subtitle_positions.ACTIVE_SUBTITLE_PROP`, written by
every attach, including a pick from Kodi's subtitle search), goes back to its
original when the screen shows an earlier `.autosync.` copy, and runs the
background sync on it in manual mode: offset, per-section fit and, for a subtitle
a4k picked itself, the alternatives in its language. Every outcome gets a
notification. Logs start with `Manual subtitle sync`.
"""

import json
import re

from a4kSubtitles.background_sync import start_background_subtitle_sync
from a4kSubtitles.subtitle_positions import ACTIVE_SUBTITLE_PROP
from a4kSubtitles.viewer_choice import is_external_subtitle

MANUAL_SYNC_PROP = 'a4k.manual_sync'
AUTOSYNC_PART = re.compile(r'\.autosync\.(?:plus\d+ms|minus\d+ms|\d+sections)')


def take_manual_sync_request(core):
    """True once per button press: the request property is cleared when read."""
    if not core.kodi.get_property(MANUAL_SYNC_PROP):
        return False
    core.kodi.clear_property(MANUAL_SYNC_PROP)
    return True


def original_subtitle(core, path):
    """The file an `.autosync.` copy was made from, when it is still there; else `path` itself."""
    folder, name = core.os.path.split(path)
    original_name = AUTOSYNC_PART.sub('', name, count=1)
    if original_name == name:
        return path
    original = core.os.path.join(folder, original_name)
    return original if core.os.path.exists(original) else path


def active_subtitle(core):
    """The subtitle file a4k attached last for the video playing now, or ''."""
    try:
        record = json.loads(core.kodi.get_property(ACTIVE_SUBTITLE_PROP) or '{}')
    except ValueError:
        return ''
    path = record.get('path') or ''
    recorded_video = record.get('video') or ''
    current_video = core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
    # A plugin:// label at attach time cannot be compared with the stream URL Kodi reports later.
    if recorded_video and current_video and recorded_video != current_video and not recorded_video.startswith('plugin://'):
        core.logger.debug('Manual subtitle sync: the last a4k subtitle belongs to another video | subtitle=%s' % path)
        return ''
    return path


def _player_subtitles(core):
    try:
        return core.kodi.get_kodi_player_subtitles() or {}
    except Exception:
        return {}


def run_manual_sync(ctx):
    """Handle one button press. Returns True when a sync worker started."""
    core, state = ctx.core, ctx.state
    core.logger.debug('Manual subtitle sync requested')

    def refuse(text, reason):
        core.logger.debug('Manual subtitle sync skipped: %s' % reason)
        core.kodi.notification(text, time=5000)
        return False

    if not core.kodi.xbmc.Player().isPlayingVideo():
        return refuse('No video is playing', 'no video is playing')

    props = _player_subtitles(core)
    if props.get('subtitleenabled') is False:
        return refuse('Turn subtitles on first', 'subtitles are off')
    current = props.get('currentsubtitle') or {}
    if current and 'subtitleenabled' in props and not is_external_subtitle(current):
        return refuse("This subtitle is part of the video and already in sync", 'the video\'s own subtitle track is on')

    path = active_subtitle(core)
    if not path or not core.os.path.exists(path):
        return refuse('No downloaded subtitle to sync', 'no a4k subtitle file for this video | subtitle=%s' % path)
    if '.translated.live.' in core.os.path.basename(path) or state.ai_translation_active:
        return refuse('Wait until the translation is finished', 'an AI translation is still running | subtitle=%s' % path)

    source = original_subtitle(core, path)
    selected_result = None
    if state.sync_selected and state.sync_selected[0] == source:
        selected_result = state.sync_selected[1]
    return start_background_subtitle_sync(ctx, source, selected_result, manual=True, active_subfile=path)
