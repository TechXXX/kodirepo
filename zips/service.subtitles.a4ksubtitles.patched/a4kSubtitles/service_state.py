# -*- coding: utf-8 -*-
"""State the playback service keeps between poll iterations.

One `ServiceContext` is created by `service.start()` and passed to every
service module. Code reads and writes `ctx.state.<field>`; nothing else keeps
per-playback state.
"""

import threading


class PlaybackState(object):
    """Per-playback state. `reset()` runs when playback stops or the video changes."""

    def __init__(self):
        # The subtitle that was last attached or translated. Not cleared by
        # reset(): the loop compares it with the file in temp to notice a new one.
        self.last_subfile = None
        # Guards embedded_timing and embedded_timing_reads, which worker threads share.
        self.timing_lock = threading.Lock()
        self.reset()

    def reset(self):
        # True once this video has been handled (subtitle attached, or nothing to do).
        self.has_done_subs_check = False
        # Kodi's Player.Filenameandpath of the video being handled.
        self.prev_playing_filename = ''
        # Poll faster until this time while a selector payload is waiting.
        self.fast_selector_poll_until = 0.0
        # When the service noticed this video, and the latest time to wait for an
        # embedded preferred-language track before taking a sidecar or downloading.
        self.playback_started_at = 0.0
        self.subtitle_stream_settle_until = 0.0
        # Set once Kodi has listed the video's own tracks, so the wait above ends early.
        self.embedded_wait_over = False
        # The wait decision already logged for this video, so it is logged once.
        self.embedded_wait_logged = ''
        # Chunked AI translation: playback time of the last chunk, and failures in a row.
        self.ai_last_timestamp = None
        self.ai_tries = 0
        # True while the chunked (60-second) AI translation keeps running; full-file translation never sets it.
        self.ai_translation_active = False
        # Label of the AI translation source, for example 'downloaded_english_full'.
        self.ai_translation_source = ''
        # True while a4k's attached subtitle is in use, so the temp folder is kept.
        self.attached_subtitle_active = False
        # Background sync workers already started, as 'playback_url|subtitle_path'.
        self.sync_started_subfiles = set()
        # (subtitle_path, search result) of the last subtitle handed to background sync, so a
        # manual sync of that file can still search alternatives in its language.
        self.sync_selected = None
        # The manual (OSD button) sync running now, an object per run; None when idle.
        self.manual_sync_token = None
        # Embedded cue starts background sync read for this video, by playback URL, so the
        # sync button does not read the video again; and the reads running now (threading.Event).
        self.embedded_timing = {}
        self.embedded_timing_reads = {}
        # The full-file AI translation that owns the two fields below (an object per call);
        # callbacks of an older translation compare it and do nothing.
        self.ai_translation_token = None
        # Timing fix the background source check applied to the running full-file
        # translation: None, ('offset', ms) or ('sections', sections).
        self.ai_timing_fix = None
        # A better-timed English source found by the background source check; the
        # running translation stops before its next batch and restarts from it.
        self.ai_source_replacement = ''
        # viewer_choice: Kodi has shown a4k's live translation (an external stream, subtitles on);
        # the one-time wait for that after the first attach is spent; and the viewer then picked
        # another stream or turned subtitles off, so no translation re-attaches for this video.
        self.live_subtitle_seen = False
        self.live_subtitle_wait_spent = False
        self.viewer_chose_subtitle = False


class ServiceContext(object):
    def __init__(self, api, monitor):
        self.api = api
        self.core = api.core
        self.monitor = monitor
        self.state = PlaybackState()
