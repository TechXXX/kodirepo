# -*- coding: utf-8 -*-
"""Translate the video's own English text subtitle track while it plays.

Used only when no downloaded subtitle fits the video. The track's lines are
read with `embedded_text.EnglishTrack` a few minutes ahead of the playhead,
never all at once: every line is a seek in the remote video file, and bursts
of them got this Mac refused by the TorBox CDN. Each new run of lines is
translated as its own small SRT with the bundled translator and merged into
one live Dutch file, which stays attached and is refreshed after each chunk.

The run lives on its own thread for as long as the video plays; it stops when
playback stops or changes (`state.reset()` clears its token), on a CDN
refusal, when the viewer picks another subtitle (`viewer_choice`), or when Kodi
shuts down. Log lines start with `Embedded English`.
"""

import re
import threading

from a4kSubtitles import selector_handoff as selector
from a4kSubtitles.caption_case import calm_srt_text, ends_sentence, first_shouting_sample
from a4kSubtitles.embedded_text import lines_to_srt, open_english_track
from a4kSubtitles.runtime_languages import language_code
from a4kSubtitles.subtitle_positions import set_subtitles
from a4kSubtitles.viewer_choice import confirm_live_subtitle_shown, viewer_chose_other_subtitle

# Experiment: False turns the whole embedded-English fallback off.
EMBEDDED_ENGLISH_SOURCE = True
# Stands for the video's own English track where a source subtitle path is expected
# (`ai_source_timing.check_ai_source` -> `ai_translate` restart).
EMBEDDED_SOURCE = '<video English subtitle track>'
# Stop reason once the viewer picked another subtitle stream: the translation is no longer watched.
VIEWER_CHOSE_SUBTITLE = 'the viewer chose another subtitle'

# Lines are read and translated from a little behind the playhead to this far ahead.
LOOKAHEAD_MS = 240000
BEHIND_MS = 10000
# The first chunk is small so Dutch appears within seconds; later chunks give the
# translator more context per request.
FIRST_CHUNK_LINES = 10
CHUNK_LINES = 40
# A line that could not be read or translated this often is left out.
MAX_LINE_ATTEMPTS = 2
IDLE_WAIT_SECONDS = 1

SRT_BLOCK = re.compile(
    r'(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*\d{2}:\d{2}:\d{2}[,.]\d{3}[^\n]*\n(.*?)(?:\n\s*\n|\Z)',
    re.S,
)


def srt_texts_by_start(text):
    """{start_ms: [text, ...]} of an SRT, in file order per start time."""
    result = {}
    for hours, minutes, seconds, millis, body in SRT_BLOCK.findall(text.replace('\r\n', '\n')):
        start = ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(millis)
        body = body.strip()
        if body:
            result.setdefault(start, []).append(body)
    return result


def video_stem(core):
    try:
        video_filename = core.kodi.xbmc.getInfoLabel('Player.Filename') or ''
    except Exception:
        video_filename = ''
    stem = core.os.path.splitext(core.os.path.basename(video_filename))[0]
    return ' '.join(stem.replace('.', ' ').replace('_', ' ').split())[:120] or 'video'


def open_track(ctx):
    """The playing video's English text track, or None (the reason is logged)."""
    core = ctx.core
    if not EMBEDDED_ENGLISH_SOURCE:
        return None
    playback_url = selector.direct_playback_url(core)
    if not playback_url:
        core.logger.debug('Embedded English subtitle skipped: no direct playback URL')
        return None
    try:
        prefer_sdh = core.kodi.get_bool_setting('general', 'prefer_sdh')
    except Exception:
        prefer_sdh = False
    track, details = open_english_track(playback_url, prefer_sdh=prefer_sdh)
    summary = ' | '.join('%s=%s' % (key, details[key]) for key in sorted(details) if key != 'reason')
    if not track:
        core.logger.debug('Embedded English subtitle not usable: %s | %s' % (details['reason'], summary))
        return None
    core.logger.debug('Embedded English subtitle track found | %s' % summary)
    return track


def embedded_track_available(ctx):
    return open_track(ctx) is not None


def translate_embedded_live(ctx, target_preferredlang, ai_provider, ai_api_key, ai_model, reason, source='embedded_english_live'):
    """Start translating the video's own English track while it plays. False when it cannot run.

    Returns at once after the track index was read (two or three requests);
    the reading and translating run on their own thread.
    """
    core, state = ctx.core, ctx.state
    translator = getattr(core.utils, 'gptsubtrans', None)
    if not translator:
        core.logger.error('Embedded English translation unavailable: bundled gptsubtrans could not be imported')
        return False
    target_language = language_code(core, target_preferredlang)
    if not target_language:
        core.logger.debug('Embedded English translation skipped: no target subtitle language')
        return False
    if 'embedded-live' in state.sync_started_subfiles:
        core.logger.debug('Embedded English translation already runs for this video')
        return True
    track = open_track(ctx)
    if not track:
        return False
    state.sync_started_subfiles.add('embedded-live')
    token = object()
    state.ai_translation_token = token
    state.ai_timing_fix = None
    state.ai_source_replacement = ''
    state.has_done_subs_check = True
    # Keeps the temp folder: the poll loop clears it every second otherwise, chunk files included.
    state.attached_subtitle_active = True
    state.ai_translation_source = source
    core.logger.debug('Using AI to translate %s while it plays | lines=%s' % (reason, len(track.entries)))
    worker = LiveTranslation(ctx, track, token, translator, target_language, ai_provider, ai_api_key, ai_model)
    thread = threading.Thread(target=worker.run, name='a4k-embedded-translation')
    thread.daemon = True
    thread.start()
    return True


class LiveTranslation(object):
    def __init__(self, ctx, track, token, translator, target_language, provider, api_key, model):
        self.ctx, self.core, self.state, self.monitor = ctx, ctx.core, ctx.state, ctx.monitor
        self.track, self.token, self.translator = track, token, translator
        self.target_language, self.provider, self.api_key, self.model = target_language, provider, api_key, model
        self.translated = {}
        self.english = {}
        self.attempts = {}
        self.attached = False
        try:
            self.started_file = self.core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
        except Exception:
            self.started_file = ''
        folder = self.core.utils.temp_dir
        # Chunk files live outside temp_dir: a4k clears temp_dir as soon as playback
        # stops, and a chunk still in flight would then fail to save.
        work = self.core.utils.embedded_work_dir
        stem = video_stem(self.core)
        self.chunk_source = self.core.os.path.join(work, 'embedded %s.chunk.eng.srt' % stem)
        self.chunk_output = self.core.os.path.join(work, 'embedded %s.chunk.%s.srt' % (stem, target_language))
        self.live_file = self.core.os.path.join(folder, 'embedded %s.translated.live.%s.srt' % (stem, target_language))
        meta = self.core.last_meta
        self.moviename = '%s (%s)' % (meta.title, meta.year) if meta else ''

    def stop_reason(self):
        if self.monitor.abortRequested():
            return 'Kodi is shutting down'
        if self.state.ai_translation_token is not self.token:
            return 'playback changed or another translation took over'
        if self.track.blocked:
            return 'the video server stopped answering (%s)' % self.track.blocked
        if self.state.viewer_chose_subtitle:
            return VIEWER_CHOSE_SUBTITLE
        try:
            player = self.core.kodi.xbmc.Player()
            if player.isPlayingVideo():
                playing = self.core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
                if self.started_file and playing and playing != self.started_file:
                    return 'a different video is playing'
                return None
            # Give Kodi a few seconds in case the stream is only reopening.
            for _ in range(5):
                if self.monitor.waitForAbort(1):
                    return 'Kodi is shutting down'
                if player.isPlayingVideo():
                    return None
            return 'playback stopped'
        except Exception:
            return None

    def playhead_ms(self):
        try:
            return int(self.core.kodi.xbmc.Player().getTime() * 1000)
        except Exception:
            return 0

    def next_chunk(self):
        playhead = self.playhead_ms()
        window = self.track.indices_between(playhead - BEHIND_MS, playhead + LOOKAHEAD_MS)
        pending = [index for index in window
                   if index not in self.translated and self.attempts.get(index, 0) < MAX_LINE_ATTEMPTS]
        size = CHUNK_LINES if self.translated else FIRST_CHUNK_LINES
        return pending[:size]

    def run(self):
        core = self.core
        stop = None
        try:
            while True:
                stop = self.stop_reason()
                if stop:
                    break
                chunk = self.next_chunk()
                if not chunk:
                    if self.monitor.waitForAbort(IDLE_WAIT_SECONDS):
                        stop = 'Kodi is shutting down'
                        break
                    continue
                # Not worth translating once the viewer moved to another subtitle.
                if self.attached and viewer_chose_other_subtitle(core, self.state):
                    stop = VIEWER_CHOSE_SUBTITLE
                    break
                try:
                    self.translate_chunk(chunk)
                except Exception as exc:
                    stopping = self.stop_reason()
                    if stopping:
                        core.logger.debug('Embedded English chunk stopped: %s' % stopping)
                    else:
                        # Its lines count one attempt; the next chunk is tried as usual.
                        core.logger.debug('Embedded English chunk failed: %s' % exc)
        except Exception as exc:
            stop = 'error: %s' % exc
        for path in (self.chunk_source, self.chunk_output):
            try:
                core.os.remove(path)
            except Exception:
                pass
        stats = self.track.reader
        core.logger.debug(
            'Embedded English translation ended: %s | translated_lines=%s/%s | requests=%s | kib=%s | failed_reads=%s' % (
                stop, len(self.translated), len(self.track.entries), stats.requests,
                int(stats.bytes_read / 1024), stats.failures,
            )
        )
        if self.state.ai_translation_token is self.token and not self.attached:
            self.state.has_done_subs_check = True

    def translate_chunk(self, chunk):
        core = self.core
        for index in chunk:
            self.attempts[index] = self.attempts.get(index, 0) + 1
        lines = self.track.read_lines(chunk, should_stop=self.stop_reason)
        english = [(index,) + lines[index] for index in chunk if index in lines and lines[index][2]]
        for index in chunk:
            if index in lines and not lines[index][2]:
                self.attempts[index] = MAX_LINE_ATTEMPTS  # a block without text: nothing to translate
        if not english or self.stop_reason():
            return
        folder = core.os.path.dirname(self.chunk_source)
        if not core.os.path.isdir(folder):
            core.os.makedirs(folder)
        for index, _start, _end, text in english:
            self.english[index] = text
        # All-caps broadcast captions: the AI reads them sentence-cased and restores the names' capitals.
        before = self.english.get(english[0][0] - 1)
        source, calmed = calm_srt_text(lines_to_srt([line[1:] for line in english]),
                                       capitalize_first=before is None or ends_sentence(before))
        if calmed:
            core.logger.debug('English source in all caps: sentence-cased %s lines before translating' % calmed)
        with open(self.chunk_source, 'w', encoding='utf-8') as handle:
            handle.write(source)
        try:
            core.os.remove(self.chunk_output)
        except Exception:
            pass
        stopped = self.translator.translate(
            input_file=self.chunk_source,
            target_language=self.target_language,
            output_file=self.chunk_output,
            moviename=self.moviename,
            provider=self.provider,
            api_key=self.api_key,
            model=self.model,
            log=core.logger.debug,
            should_stop=self.stop_reason,
        )
        try:
            with open(self.chunk_output, 'r', encoding='utf-8-sig') as handle:
                by_start = srt_texts_by_start(handle.read())
        except Exception:
            by_start = {}
        added = 0
        for index, start_ms, end_ms, _text in english:
            texts = by_start.get(start_ms)
            if texts:
                self.translated[index] = (start_ms, end_ms, texts.pop(0))
                added += 1
        core.logger.debug(
            'Embedded English chunk translated | lines=%s/%s | from=%.1fs | to=%.1fs | total=%s/%s%s' % (
                added, len(english), english[0][1] / 1000.0, english[-1][1] / 1000.0,
                len(self.translated), len(self.track.entries), (' | stopped=%s' % stopped) if stopped else '',
            )
        )
        if added and self.state.ai_translation_token is self.token:
            self.attach()

    def attach(self):
        core = self.core
        folder = core.os.path.dirname(self.live_file)
        if not core.os.path.isdir(folder):
            core.os.makedirs(folder)
        raw = lines_to_srt(list(self.translated.values()))
        text, calmed = calm_srt_text(raw)
        if calmed:
            core.logger.debug('Calmed %s all-caps subtitle lines | first=%s | file=%s' % (
                calmed, first_shouting_sample(raw), self.live_file))
        with open(self.live_file, 'w', encoding='utf-8') as handle:
            handle.write(text)
        if viewer_chose_other_subtitle(core, self.state):
            return
        set_subtitles(core, self.live_file)
        try:
            core.kodi.xbmc.Player().showSubtitles(True)
        except Exception:
            pass
        confirm_live_subtitle_shown(core, self.state, self.monitor.waitForAbort)
        self.state.attached_subtitle_active = True
        self.state.last_subfile = self.live_file
        if not self.attached:
            self.attached = True
            core.kodi.notification(core.kodi.gpt_translated_notification_text(self.model), time=4000)
