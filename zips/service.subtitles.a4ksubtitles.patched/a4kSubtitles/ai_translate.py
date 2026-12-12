# -*- coding: utf-8 -*-
"""AI subtitle translation for the playback service.

Two modes, both through the bundled `gptsubtrans` translator:

- Full file (`translate_and_attach_subfile(..., full_file=True)`): used for the
  English subtitle Fen Light's selector hands over when no Dutch subtitle
  exists. Translates the whole file in batches, starting near the playhead,
  attaches a live partial file while it runs, and stops before the next batch
  once playback stops or another video plays (`translation_stop_reason`).
- Chunked (`translate_next_chunk`): the older mode that translates 60 seconds
  around the playhead each poll while `state.ai_translation_active` is true.

The OpenAI model is pinned to `OPENAI_TRANSLATION_MODEL`; see README for the
other two places that must agree.
"""

import threading

from a4kSubtitles.ai_source_timing import start_source_verification
from a4kSubtitles.caption_case import calm_srt_file, calmed_source_copy
from a4kSubtitles.embedded_translate import EMBEDDED_SOURCE, VIEWER_CHOSE_SUBTITLE, translate_embedded_live
from a4kSubtitles.runtime_languages import language_code
from a4kSubtitles.subtitle_sync import retime_srt, retime_srt_sections
from a4kSubtitles.subtitle_positions import set_subtitles
from a4kSubtitles.viewer_choice import confirm_live_subtitle_shown, viewer_chose_other_subtitle

OPENAI_TRANSLATION_MODEL = 'gpt-6-luna'


# The stop reason of a running translation whose source the background check replaced.
SOURCE_REPLACED = 'a better-timed source was found'

# Chunked mode: seconds translated per chunk, and how far playback must move
# past the previous chunk start before the next chunk is translated.
AI_CHUNK_SECONDS = 60
AI_CHUNK_STEP_SECONDS = AI_CHUNK_SECONDS / 2


def pinned_ai_model(core, ai_provider, configured_model):
    if ai_provider != 'OpenAI':
        return configured_model

    configured_model = (configured_model or '').strip()
    if configured_model != OPENAI_TRANSLATION_MODEL:
        core.logger.debug(
            'Forcing OpenAI subtitle translation model to %s (configured=%s)' % (
                OPENAI_TRANSLATION_MODEL,
                configured_model or '<empty>',
            )
        )
        try:
            core.kodi.set_setting('general', 'ai_model', OPENAI_TRANSLATION_MODEL)
        except Exception as exc:
            core.logger.debug('Unable to persist pinned OpenAI subtitle translation model: %s' % exc)

    return OPENAI_TRANSLATION_MODEL


def ai_api_key_configured(core):
    api_key = (core.kodi.get_setting('general', 'ai_api_key') or '').strip()
    return bool(api_key and api_key != 'empty_setting')


def disable_ai_without_api_key(core):
    if not core.kodi.get_bool_setting('general', 'use_ai'):
        return False

    if ai_api_key_configured(core):
        return False

    core.logger.debug('Disabling AI subtitle translation because no API key is configured')
    try:
        core.kodi.set_setting('general', 'use_ai', 'false')
    except Exception as exc:
        core.logger.debug('Unable to persist disabled AI subtitle translation setting: %s' % exc)
    return True


def ai_settings(core, use_ai):
    """Return (use_ai, provider, api_key, model); use_ai turns False when the settings cannot translate."""
    if not use_ai:
        return False, '', '', ''

    ai_provider = core.kodi.get_setting('general', 'ai_provider')
    if ai_provider is None or ai_provider == '':
        ai_provider = '0'

    if ai_provider == '0':
        ai_provider = 'OpenAI'
    else:
        ai_provider = 'NexosAI'

    if ai_provider not in ['OpenAI', 'NexosAI']:
        core.logger.error('Invalid AI provider: %s' % ai_provider)
        use_ai = False

    ai_api_key = (core.kodi.get_setting('general', 'ai_api_key') or '').strip()
    ai_model = pinned_ai_model(core, ai_provider, core.kodi.get_setting('general', 'ai_model'))
    if ai_api_key == 'empty_setting' or not ai_api_key or (ai_provider != 'OpenAI' and (ai_model is None or ai_model == '')):
        use_ai = False
    return use_ai, ai_provider, ai_api_key, ai_model


def ai_translated_subfile_path(core, subfile, target_language, live=False):
    folder = core.os.path.dirname(subfile)
    basename = core.os.path.basename(subfile)
    root, ext = core.os.path.splitext(basename)
    root_parts = root.rsplit('.', 1)
    if len(root_parts) == 2 and root_parts[1].isalpha() and len(root_parts[1]) <= 3:
        root = root_parts[0]
    suffix = 'translated.live.%s.srt' if live else 'translated.%s.srt'
    return core.os.path.join(folder, '%s.%s' % (root, suffix % target_language))


def subtitle_file_looks_usable(core, path):
    try:
        if not path or not core.os.path.exists(path) or core.os.path.getsize(path) <= 0:
            return False
        with open(path, 'r', encoding='utf-8', errors='ignore') as handle:
            return '-->' in handle.read(4096)
    except:
        return False


def retimed_text(text, fix):
    """Apply a source timing fix to SRT text: None, ('offset', ms) or ('sections', sections)."""
    if not fix:
        return text
    kind, value = fix
    if kind == 'offset':
        return retime_srt(text, value)
    return retime_srt_sections(text, value)


def timing_fix_notification(fix):
    if fix[0] == 'offset':
        return 'Subtitle timing corrected: %+d ms' % fix[1]
    return 'Subtitle timing corrected per section'


def timing_fix_path(core, path, target_language, fix):
    """Name of the retimed copy of a translated file, next to the uncorrected one.

    `Show.translated.live.nld.srt` becomes `Show.translated.live.autosync.plus2000ms.nld.srt`
    (or `.autosync.3sections.nld.srt`): the language stays last so Kodi still labels it Dutch,
    and the uncorrected file stays attached and selectable, as on the Dutch subtitle path.
    """
    root, extension = core.os.path.splitext(path)
    language_suffix = '.%s' % target_language
    if root.endswith(language_suffix):
        root = root[:-len(language_suffix)]
    if fix[0] == 'offset':
        tag = 'autosync.%s%dms' % ('plus' if fix[1] > 0 else 'minus', abs(fix[1]))
    else:
        tag = 'autosync.%dsections' % len(fix[1])
    return '%s.%s%s%s' % (root, tag, language_suffix, extension or '.srt')


def write_translation_copy(core, source_path, target_path, fix):
    """Copy a translated SRT to `target_path` with the source timing fix applied (a plain copy without one)."""
    if not fix:
        core.shutil.copyfile(source_path, target_path)
        return
    with open(source_path, 'rb') as handle:
        text = handle.read().decode('utf-8-sig')
    with open(target_path, 'w', encoding='utf-8') as handle:
        handle.write(retimed_text(text, fix))


def translate_and_attach_subfile(ctx, subfile, target_preferredlang, ai_provider, ai_api_key, ai_model, reason, source='', full_file=False, source_check=None):
    """Translate `subfile` and attach the result.

    `source_check` is `(selected_result, source_language)` for a full-file translation whose
    source timing is still unverified: the translation starts at once and the check runs in the
    background (see `ai_source_timing.start_source_verification`).
    """
    core, monitor, state = ctx.core, ctx.monitor, ctx.state
    # This call owns the per-playback translation fields from here on; callbacks of an older
    # translation (its source check may still be running) see a different token and do nothing.
    token = object()
    state.ai_translation_token = token
    state.ai_timing_fix = None
    state.ai_source_replacement = ''

    translator = getattr(core.utils, 'gptsubtrans', None)
    if not translator:
        core.logger.error('AI translation fallback unavailable: bundled gptsubtrans could not be imported')
        return False

    ai_model = pinned_ai_model(core, ai_provider, ai_model)
    target_language = language_code(core, target_preferredlang)
    if not target_language:
        core.logger.debug('AI translation fallback skipped: no target subtitle language')
        return False

    core.logger.debug('Using AI to translate %s: %s' % (reason, subfile))
    subfile_translated = ai_translated_subfile_path(core, subfile, target_language)

    moviename = '%s (%s)' % (core.last_meta.title, core.last_meta.year) if core.last_meta else ''

    core.logger.debug('Translating subtitles with AI provider: %s, model: %s' % (ai_provider, ai_model))
    core.logger.debug('Moviename: %s, target_language: %s' % (moviename, target_language))

    state.ai_last_timestamp = core.kodi.xbmc.Player().getTime()
    begin_seconds = None if full_file else state.ai_last_timestamp
    end_seconds = None if full_file else state.ai_last_timestamp + AI_CHUNK_SECONDS
    if full_file:
        core.logger.debug('Translating complete subtitle file with AI')

    partial_attach_window_seconds = 120.0
    live_partial_file = ai_translated_subfile_path(core, subfile, target_language, True)
    live_partial_state = {'attached_batch': 0, 'attached_coverage_seconds': 0.0, 'attached_playhead_seconds': None, 'attached_file': ''}

    def current_playback_position():
        try:
            player = core.kodi.xbmc.Player()
            return player.getTime() if player.isPlaying() else None
        except Exception:
            return None

    try:
        translation_started_file = core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
    except Exception:
        translation_started_file = ''
    stop_state = {'seen_playing': bool(translation_started_file)}

    def translation_stop_reason():
        """Checked before each AI batch: a reason to stop, or None to keep translating."""
        if monitor.abortRequested():
            return 'Kodi is shutting down'
        if state.viewer_chose_subtitle:
            return VIEWER_CHOSE_SUBTITLE
        # Playback ending wins over a pending better source: nobody would see the restart.
        replacement = SOURCE_REPLACED if (state.ai_source_replacement and state.ai_translation_token is token) else None
        try:
            player = core.kodi.xbmc.Player()
            if player.isPlayingVideo():
                stop_state['seen_playing'] = True
                playing_file = core.kodi.xbmc.getInfoLabel('Player.Filenameandpath') or ''
                if translation_started_file and playing_file and playing_file != translation_started_file:
                    return 'a different video is playing'
                return replacement
            if not stop_state['seen_playing']:
                return replacement
            # Give Kodi a few seconds in case the stream is only reopening.
            for _ in range(5):
                if monitor.waitForAbort(1):
                    return 'Kodi is shutting down'
                if player.isPlayingVideo():
                    return replacement
            return 'playback stopped'
        except Exception:
            return replacement
    notification_state = {'shown': False}
    # The service thread (partial and final attach) and the source verification
    # worker both rewrite and attach the live translated file.
    attach_lock = threading.Lock()
    # True once the translator finished: a later better source is then translated by the worker.
    run_state = {'finished': False}

    def notify_ai_translated_subtitle_selected():
        if notification_state['shown']:
            return
        notification_state['shown'] = True
        core.kodi.notification(core.kodi.gpt_translated_notification_text(ai_model), time=4000)
        if full_file and source_check:
            # The first translated cues are on screen: now verify the source timing, in the background.
            start_source_verification(
                ctx, subfile, source_check[0], source_check[1],
                lambda: translation_stop_reason() is None, apply_timing_fix, request_source_replacement,
            )

    def cleanup_live_partial_files(keep_file='', also_keep=()):
        try:
            temp_dir = core.os.path.dirname(subfile_translated)
            translated_basename = core.os.path.basename(subfile_translated)
            live_basename = core.os.path.basename(live_partial_file)
            legacy_basename = core.os.path.basename(subfile + '.translated')
            for filename in core.os.listdir(temp_dir):
                if filename == live_basename or (
                    filename.startswith(legacy_basename + '.live')
                    and filename.endswith('.srt')
                ) or (
                    filename.startswith(translated_basename + '.live.')
                    and filename.endswith('.srt')
                ):
                    path = core.os.path.join(temp_dir, filename)
                    if (keep_file and path == keep_file) or path in also_keep:
                        continue
                    try:
                        core.os.remove(path)
                    except:
                        pass
        except Exception as exc:
            core.logger.debug('Partial AI subtitle cleanup skipped: %s' % exc)

    if full_file:
        cleanup_live_partial_files()

    def attach_partial_translation(output_file, batch_number, total_batches, coverage_seconds=None):
        if not full_file:
            return
        # Looked at after every batch, so a switch stops the translation before the next one.
        if viewer_chose_other_subtitle(core, state):
            return
        try:
            coverage_seconds = float(coverage_seconds or 0.0)
        except:
            coverage_seconds = 0.0
        playhead = current_playback_position()
        if batch_number < total_batches and live_partial_state['attached_batch'] > 0:
            near_playhead = (
                playhead is not None
                and playhead - 30.0 <= coverage_seconds <= playhead + 300.0
            )
            moved_to_new_area = (
                playhead is not None
                and live_partial_state['attached_playhead_seconds'] is not None
                and abs(playhead - live_partial_state['attached_playhead_seconds']) >= 60.0
            )
            coverage_changed = (
                abs(coverage_seconds - live_partial_state['attached_coverage_seconds'])
                >= partial_attach_window_seconds
            )
            if not (moved_to_new_area or (near_playhead and coverage_changed)):
                return
        if not subtitle_file_looks_usable(core, output_file):
            return

        try:
            with attach_lock:
                try:
                    core.os.remove(live_partial_file)
                except:
                    pass
                core.shutil.copyfile(output_file, live_partial_file)
                calm_srt_file(core, live_partial_file)
                to_attach = live_partial_file
                if state.ai_timing_fix:
                    # The uncorrected live file stays selectable; the retimed copy is the one shown.
                    to_attach = timing_fix_path(core, live_partial_file, target_language, state.ai_timing_fix)
                    write_translation_copy(core, live_partial_file, to_attach, state.ai_timing_fix)
                set_subtitles(core, to_attach)
                try:
                    core.kodi.xbmc.Player().showSubtitles(True)
                except:
                    pass
            live_partial_state['attached_batch'] = batch_number
            live_partial_state['attached_coverage_seconds'] = coverage_seconds
            live_partial_state['attached_playhead_seconds'] = playhead
            live_partial_state['attached_file'] = live_partial_file
            confirm_live_subtitle_shown(core, state, monitor.waitForAbort)
            core.logger.debug(
                'Refreshed live AI subtitle translation: batch=%s/%s coverage=%.1fs file=%s' % (
                    batch_number,
                    total_batches,
                    coverage_seconds,
                    live_partial_file,
                )
            )
            # Last on purpose: the first call also starts the source verification, which needs the state above.
            notify_ai_translated_subtitle_selected()
        except Exception as exc:
            core.logger.debug('Partial AI subtitle attach skipped: %s' % exc)

    def apply_timing_fix(fix):
        """Source check result: retime the translation now, at every later refresh and at the end.

        `fix` is ('offset', ms) or ('sections', sections). The retimed copy is attached as its own
        file (`timing_fix_path`); the uncorrected translation stays attached, so the viewer can
        switch back when the embedded reference itself is off. Returns True once the copy is
        attached. The translator's own output file is never read here because it may be mid-write.
        """
        with attach_lock:
            if state.ai_translation_token is not token:
                return False
            if viewer_chose_other_subtitle(core, state):
                return False
            state.ai_timing_fix = fix
            current = live_partial_state['attached_file']
            if not current or not subtitle_file_looks_usable(core, current):
                core.logger.debug('AI source timing: no translated file on screen yet; the next refresh will be retimed')
                return False
            try:
                fixed_file = timing_fix_path(core, current, target_language, fix)
                write_translation_copy(core, current, fixed_file, fix)
                set_subtitles(core, fixed_file)
                try:
                    core.kodi.xbmc.Player().showSubtitles(True)
                except:
                    pass
                core.kodi.notification(timing_fix_notification(fix), time=5000)
                return True
            except Exception as exc:
                core.logger.debug('AI source timing could not write the retimed translation: %s' % exc)
                return False

    def restart_from(new_source):
        reason = translation_stop_reason()
        if reason == VIEWER_CHOSE_SUBTITLE:
            # Keep the translated files: the viewer can still switch back to them.
            core.logger.debug('Not restarting AI translation from the better-timed source: %s' % reason)
            return True
        if reason and reason != SOURCE_REPLACED:
            core.logger.debug('Not restarting AI translation from the better-timed source: %s' % reason)
            if full_file:
                cleanup_live_partial_files()
            return True
        core.logger.debug('Restarting AI translation from the better-timed source: %s' % new_source)
        if new_source == EMBEDDED_SOURCE:
            handled = translate_embedded_live(
                ctx, target_preferredlang, ai_provider, ai_api_key, ai_model,
                "video's own English subtitle track (no downloaded subtitle fits)", 'ai_replaced_by_embedded',
            )
            if full_file:
                cleanup_live_partial_files()
            return handled
        handled = translate_and_attach_subfile(
            ctx, new_source, target_preferredlang, ai_provider, ai_api_key, ai_model,
            reason, 'ai_replaced_source', full_file,
        )
        if full_file and ai_translated_subfile_path(core, new_source, target_language, True) != live_partial_file:
            cleanup_live_partial_files()
        return handled

    def request_source_replacement(path):
        """Source check result: translate `path` instead. True when it took effect.

        While the translator runs it stops before its next batch and this call restarts it;
        once it has finished, the better source is translated right here, on the worker thread
        (as background sync's AI last resort does).
        """
        with attach_lock:
            if state.ai_translation_token is not token:
                return False
            if not run_state['finished']:
                state.ai_source_replacement = path
                return True
        core.logger.debug('AI source timing: the translation had already finished; translating the better-timed source now')
        restart_from(path)
        return True

    # All-caps broadcast captions: the AI reads them sentence-cased and restores the names' capitals.
    translator_input = calmed_source_copy(core, subfile, core.utils.embedded_work_dir) if full_file else subfile
    stop_reason = translator.translate(
        input_file=translator_input,
        target_language=target_language,
        output_file=subfile_translated,
        moviename=moviename,
        provider=ai_provider,
        api_key=ai_api_key,
        model=ai_model,
        begin_seconds=begin_seconds,
        end_seconds=end_seconds,
        priority_seconds=state.ai_last_timestamp if full_file else None,
        log=core.logger.debug,
        partial_callback=attach_partial_translation if full_file else None,
        playback_position=current_playback_position if full_file else None,
        should_stop=translation_stop_reason,
    )

    with attach_lock:
        # A better source can also arrive while the last batch runs, after the final stop check.
        pending = state.ai_source_replacement if state.ai_translation_token is token else ''
        if pending:
            state.ai_source_replacement = ''
        elif not stop_reason:
            run_state['finished'] = True
    if pending and stop_reason in (None, SOURCE_REPLACED):
        return restart_from(pending)

    if stop_reason == VIEWER_CHOSE_SUBTITLE:
        # The video still plays with the viewer's own pick. The partial translation stays in
        # Kodi's subtitle list, so its files are kept (the service clears temp otherwise).
        core.logger.debug('AI subtitle translation stopped early: %s' % stop_reason)
        state.attached_subtitle_active = bool(live_partial_state['attached_file'])
        return True

    if stop_reason:
        # Nobody is watching this video any more: do not attach, and hand the
        # service loop back so it can reset or handle the next video.
        core.logger.debug('AI subtitle translation stopped early: %s' % stop_reason)
        if full_file:
            cleanup_live_partial_files()
        return True

    state.last_subfile = subfile
    subtitle_to_attach = subfile_translated
    with attach_lock:
        if full_file and live_partial_state['attached_file']:
            try:
                core.shutil.copyfile(subfile_translated, live_partial_state['attached_file'])
                subtitle_to_attach = live_partial_state['attached_file']
                core.logger.debug(
                    'Refreshed partial AI subtitle stream with final translation: file=%s' % subtitle_to_attach
                )
            except Exception as exc:
                core.logger.debug('Final AI subtitle live-file refresh skipped: %s' % exc)
        # The uncorrected translation; a source check that finishes later retimes a copy of it.
        uncorrected_file = subtitle_to_attach
        if full_file:
            calm_srt_file(core, uncorrected_file)
        if full_file and state.ai_timing_fix:
            try:
                fixed_file = timing_fix_path(core, uncorrected_file, target_language, state.ai_timing_fix)
                write_translation_copy(core, uncorrected_file, fixed_file, state.ai_timing_fix)
                subtitle_to_attach = fixed_file
            except Exception as exc:
                core.logger.debug('Final AI subtitle retimed copy skipped: %s' % exc)

        if viewer_chose_other_subtitle(core, state):
            core.logger.debug('Final AI subtitle not attached: %s' % VIEWER_CHOSE_SUBTITLE)
        else:
            set_subtitles(core, subtitle_to_attach)
            try:
                core.kodi.xbmc.Player().showSubtitles(True)
            except:
                pass
        live_partial_state['attached_file'] = uncorrected_file
    notify_ai_translated_subtitle_selected()
    if full_file:
        cleanup_live_partial_files(keep_file=subtitle_to_attach, also_keep=(uncorrected_file,))
    state.ai_tries = 0
    state.has_done_subs_check = bool(full_file)
    state.ai_translation_active = not full_file
    state.ai_translation_source = source
    state.attached_subtitle_active = True
    return True


def translate_next_chunk(ctx, subfile, ai_provider, ai_api_key, ai_model):
    """Chunked mode: translate the next 60 seconds around the playhead. False means give up on this video."""
    core, state = ctx.core, ctx.state

    timestamp = core.kodi.xbmc.Player().getTime()
    previous_ai_last_timestamp = state.ai_last_timestamp

    try:
        active_subfile = subfile
        translation_range = AI_CHUNK_SECONDS

        moviename = '%s (%s)' % (core.last_meta.title, core.last_meta.year) if core.last_meta else ''
        target_language = language_code(core, core.kodi.parse_language(core.kodi.get_kodi_setting('locale.subtitlelanguage')))
        if not target_language:
            core.logger.debug('AI translation skipped: no target subtitle language')
            return False

        subfile_translated = ai_translated_subfile_path(core, active_subfile, target_language)

        if previous_ai_last_timestamp is not None and previous_ai_last_timestamp + AI_CHUNK_STEP_SECONDS > timestamp and timestamp > previous_ai_last_timestamp and core.kodi.xbmcvfs.exists(subfile_translated):
            core.logger.debug('Skipping AI translation, already translated')
            return True

        state.ai_last_timestamp = timestamp
        core.logger.debug('Subtitles file: %s' % active_subfile)
        core.logger.debug('Using AI to translate portion of subtitles between %s and %s seconds in %s' % (state.ai_last_timestamp, state.ai_last_timestamp + translation_range, target_language))

        translator = getattr(core.utils, 'gptsubtrans', None)
        if not translator:
            core.logger.error('AI translation unavailable: bundled gptsubtrans could not be imported')
            return False

        translator.translate(
            input_file=active_subfile,
            target_language=target_language,
            output_file=subfile_translated,
            moviename=moviename,
            provider=ai_provider,
            api_key=ai_api_key,
            model=ai_model,
            begin_seconds=state.ai_last_timestamp,
            end_seconds=state.ai_last_timestamp + translation_range,
            log=core.logger.debug
        )

        state.last_subfile = active_subfile
        core.logger.debug('Translated subtitles file: %s' % subfile_translated)
        set_subtitles(core, subfile_translated)
        state.ai_tries = 0
        return True
    except:
        import traceback
        if 'No scenes to translate' in traceback.format_exc():
            return True

        state.ai_tries += 1
        core.logger.error('Error translating subtitles with AI')
        return state.ai_tries < 3
