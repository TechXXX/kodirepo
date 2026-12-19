# Playback service structure

The long-running Kodi service (`main_service.py` → `a4kSubtitles.service.start`)
watches playback, picks and attaches subtitles, checks their timing and runs AI
translation. Until 3.23.63 almost all of it lived in one 1,550-line `start()`
function with 42 nested functions sharing state through `nonlocal`. The
refactor below split it into modules with one explicit state object. The
behavior and every log line stayed the same.

Read this before changing any of the modules below, and update it when you
move, add or remove a function.

## Modules

| Module | Job | Main entry points |
| --- | --- | --- |
| `service.py` | The poll loop only: settings checks, playback-change detection, fast polling while a selector payload waits, then hands off. An error in one video's subtitle pass is logged and marks that video done; it never ends the loop. | `start(api)`, `log_pass_failure` |
| `service_state.py` | All per-playback state and the context passed everywhere. | `PlaybackState`, `ServiceContext` |
| `subtitle_attach.py` | One pass per video: existing stream, the video's own Dutch sidecar file, Fen selector pick, runtime search. Direct attach starts background sync; the English AI fallback is translated at once and timing-checked in the background. With nothing found, the English sidecar file that came with the video is translated, and after that the video's own English text track is the last resort. | `attach_runtime_subtitle`, `download_and_attach_result`, `update_sub_stream`, `prepare_runtime_attach_subfile`, `attach_sidecar_preferred`, `translate_sidecar_english` |
| `selector_handoff.py` | Fen Light Patched selector window properties, and checks that a payload belongs to the video playing now. `current_playing_url` answers `''` when Kodi plays nothing (`getPlayingFile` raises then). `sidecar_subtitle` reads `subs.sidecar_subtitles`: the subtitle files of the video's torrent or TorBox Cloud folder that Fen downloaded, trusted only for the playback URL they name. | `forced_subtitle_result`, `payload_requires_ai_translation`, `direct_playback_url`, `current_playing_url`, `sidecar_subtitle`, `result_identity`, `matched_subtitle_name` |
| `ai_translate.py` | AI settings, the `gpt-6-luna` pin, full-file translation with live partial attach and stop on playback end, and the older chunked mode. A full-file translation with a `source_check` starts the background source verification after its first partial attach, retimes its cues for a fixed offset or a per-section fit of the source (live file, later refreshes, final file) and restarts from a better other source (`SOURCE_REPLACED` stop reason; after the translator finished, on the worker thread); `embedded_translate.EMBEDDED_SOURCE` as that source starts the live translation of the video's own English track instead. A per-call token keeps a late result of an older translation from touching a newer one. | `ai_settings`, `pinned_ai_model`, `disable_ai_without_api_key`, `translate_and_attach_subfile`, `write_translation_copy`, `retimed_text`, `translate_next_chunk` |
| `ai_source_timing.py` | Check of the English source against the embedded timing, with the same full probe as background sync: aligned, a fixed offset, a better-timed alternative, or a per-section fit; when no downloaded subtitle fits, the video's own English text track (`EMBEDDED_SOURCE`, when `embedded_translate.embedded_track_available`). Runs in the background beside a full-file translation (it no longer delays it). Logs start with `AI source timing`. | `check_ai_source`, `start_source_verification`, `best_timed_alternative_source`, `best_sectioned_source` |
| `background_sync.py` | Daemon thread that checks a directly attached subtitle against the embedded timing, retimes it or replaces it; as a last resort fits a subtitle per section, and when nothing fits AI-translates a timing-confirmed English subtitle, or else the video's own English text track. Logs start with `Background subtitle` (`Manual subtitle` for the sync button). `embedded_timing` reads the video's cue starts once per video and playback URL: later runs reuse it, a run during a read waits for it (at most 150 s), an empty result is not kept. | `start_background_subtitle_sync`, `embedded_timing` |
| `manual_sync.py` | The OSD sync button. `take_manual_sync_request` reads and clears the Home property `a4k.manual_sync` the skin sets; `run_manual_sync` finds the subtitle a4k attached last for this video (`subtitle_positions.ACTIVE_SUBTITLE_PROP`), refuses with a notification when subtitles are off, the video's own track is on screen or an AI translation still runs, goes back from an `.autosync.` copy to its original, and starts `background_sync` with `manual=True` (no setting check, no once-per-file key, one manual run at a time via `state.manual_sync_token`, a notification for every outcome, the original re-attached when it fits as it is, and shifts from `timing_rules.MANUAL_MIN_RETIME_MS` (200 ms) instead of the automatic 1 s). Logs start with `Manual subtitle sync`. | `take_manual_sync_request`, `run_manual_sync`, `active_subtitle`, `original_subtitle` |
| `timing_rules.py` | Thresholds and decisions shared by both timing checks. `offset_to_apply` takes the minimum shift (1 s automatic, 200 ms for the sync button). | `best_embedded_match`, `fallback_match_is_confirmed`, `fallback_match_rank`, `pick_confirmed_candidate`, `is_hearing_impaired_result`, `normal_is_nearly_as_strong`, `offset_to_apply`, `autosync_path`, `describe_reference`, `section_autosync_path`, `describe_sections` |
| `runtime_languages.py` | Language-code helpers. | `language_code`, `normalize_language_list`, `subtitle_result_matches_languages`, `remove_english_search_languages_for_ai` |
| `embedded_text.py` | Opens an English text subtitle track (UTF-8, ASS/SSA, WebVTT; zlib or header-stripped) whose lines the Cue index lists with a CueRelativePosition (at least 100), and reads the lines it is asked for: one small range read each, at most 2 kept-alive connections and 4 requests a second, `blocked` for good after a refused connection or 4 failed reads in a row. | `open_english_track`, `EnglishTrack`, `ParallelRangeReader`, `lines_to_srt` |
| `embedded_translate.py` | Translates the video's own English track while it plays, on its own thread: reads the lines from 10 s behind to 4 min ahead of the playhead (first chunk 10 lines, then 40), translates each chunk as a small SRT and refreshes one live file `embedded <video>.translated.live.nld.srt`. Stops on playback stop or change (`state.reset()` clears its token), a blocked server, or Kodi shutdown. `EMBEDDED_ENGLISH_SOURCE` turns the fallback off. Logs start with `Embedded English`. | `translate_embedded_live`, `embedded_track_available`, `EMBEDDED_SOURCE` |
| `caption_case.py` | All-caps broadcast captions and a4k's AI translations. Before translating, the English source is sentence-cased (full file: a copy in `embedded_work_dir`, the downloaded file untouched; embedded track: each chunk, continuing a sentence from the line before it when that line was read) so the AI reads normal English and gives names their capitals back. After, the same pass is the safety net for lines that still come back in capitals. The pass: a cue with at least 4 letters, 80% of them capitals, is lowercased with a capital at each sentence start (carried over cues), Dutch `IJ` and a short acronym list kept, `>>`/`>>>` turned into `- `. Applied to the full-file live file and final file and to the embedded-track live file; never to downloaded subtitles (names would lose their capitals). Imports nothing from a4k. Log: `Calmed N all-caps subtitle lines`. | `calm_srt_file`, `calm_srt_text`, `calm_cue_texts`, `is_shouting` |
| `viewer_choice.py` | Keeps a refreshing AI translation (full-file live attach, its timing-fix copy and final file, and the embedded-track translation) from undoing the viewer's pick: once Kodi has shown a4k's subtitle (subtitles on), a later look that finds another stream or subtitles off sets `state.viewer_chose_subtitle`; nothing re-attaches for the rest of the video and the translation stops (stop reason `the viewer chose another subtitle`), keeping its files so the viewer can switch back. a4k's subtitle is an external stream whose name matches a file a4k attached to this video (`a4k.attached_subtitles`, written by `set_subtitles`; Kodi drops the language tag from the name), so an external file Fen attached (a torrent subtitle) is the viewer's choice; with nothing remembered for the video every external stream counts. Switching between a4k's own external files is not a choice. Imports nothing from a4k. Logs: `Live AI subtitle is on screen`, `Viewer chose another subtitle`. | `viewer_chose_other_subtitle`, `confirm_live_subtitle_shown`, `is_a4k_subtitle`, `remember_attached`, `is_external_subtitle` |
| `subtitle_positions.py` | The one way a4k attaches a subtitle: centres the position tags of an SRT (broadcast captions put `{\an1}` bottom left before most lines; the height is kept), ends runaway lines and lengthens too-short lines (`subtitle_durations`) and calls `setSubtitles`, then writes the file and video to the Home property `a4k.active_subtitle` for the sync button (`remember_active_subtitle`), and adds the file to the Home property `a4k.attached_subtitles` (`viewer_choice.remember_attached`). ASS/SSA are left alone. Imports nothing from a4k but `subtitle_durations` and `viewer_choice`, so every module may use it. | `set_subtitles`, `centre_positions`, `centre_text` |
| `subtitle_durations.py` | Repairs line end times before Kodi shows a subtitle; start times never move and a second run changes nothing. A runaway line (over 10 s while at least two later lines start during it: a typo in its end time) ends at its reading time, at least 2 s, before the next line, in every SRT (log `Ended N runaway subtitle lines before the next line`). Only in an SRT whose median line lasts under 1.3 s (a speech-timed file such as the YTS one, median 0.67 s), each line stays up for at least 1.2 s, 15 letters a second, at most 6 s, never closer than 0.08 s to the next line (log `Kept N too-short subtitle lines up longer`). Normally timed files come out byte-for-byte the same. | `end_runaway_lines`, `end_runaway_text`, `lengthen_short_lines`, `lengthen_text` |
| `subtitle_sync.py` | Reads embedded cue start times from the Matroska Cue index over bounded HTTP range reads, picks the reference tracks by tier (English text, English image, other languages), and matches cue timelines, with one offset or per section. | `read_matroska_header`, `read_top_level_element`, `embedded_cue_candidates`, `find_best_offset`, `find_best_section_offsets`, `subtitle_starts`, `retime_srt`, `retime_srt_sections` |

`service` also imports `manual_sync`, which imports `background_sync`, `subtitle_positions` and `viewer_choice`.
Imports only go down this table: `service` → `subtitle_attach` → (`ai_translate`,
`ai_source_timing`, `background_sync`) → (`selector_handoff`, `timing_rules`,
`runtime_languages`) → `subtitle_sync`. `ai_translate`, `ai_source_timing`, `background_sync` and
`subtitle_attach` also import `embedded_translate`, which imports `embedded_text` (→ `subtitle_sync`),
`selector_handoff` and `runtime_languages`, never the modules above it. Within the middle group,
`background_sync` imports `ai_source_timing` and `ai_translate` for its AI last
resort; those two never import `background_sync`. Nothing imports `service.py`, and no
module imports Kodi directly: everything goes through `ctx.core`, which is what
lets the tests run without Kodi.

## State

`ServiceContext` holds `api`, `core`, `monitor` and `state`. Functions that need
more than `core` take `ctx` as their first argument. `PlaybackState` fields
(documented in `service_state.py`):

- `has_done_subs_check`: this video has been handled.
- `prev_playing_filename`: the video being handled.
- `fast_selector_poll_until`: poll timing.
- `playback_started_at`, `subtitle_stream_settle_until`, `embedded_wait_over`,
  `embedded_wait_logged`: the embedded-track wait and the timing-read delay.
- `ai_last_timestamp`, `ai_tries`, `ai_translation_active`, `ai_translation_source`:
  AI translation progress.
- `attached_subtitle_active`: keep the temp folder while a4k's subtitle is in use.
- `sync_started_subfiles`: background sync workers already started (`ai|<subtitle>` keys for the AI source verification).
- `sync_selected`: `(subtitle, search result)` last handed to background sync, so the sync button can search alternatives in that subtitle's language.
- `manual_sync_token`: the sync-button run in progress; None when idle.
- `embedded_timing`, `embedded_timing_reads`: the video's embedded cue starts by playback URL, and the reads running now; `timing_lock` (made once, not reset) guards both.
- `ai_translation_token`: the full-file translation that owns the next two fields; set per call.
- `ai_timing_fix`: timing fix the source verification applied to the running full-file translation, `('offset', ms)` or `('sections', sections)`; None when a translation starts.
- `ai_source_replacement`: a better-timed English source found by the verification; the running translation stops before its next batch and restarts from it.
- `live_subtitle_seen`, `live_subtitle_wait_spent`, `viewer_chose_subtitle`: `viewer_choice`; Kodi showed a4k's live translation, the one-time 2 s wait for that after the first attach is spent, and the viewer then picked another stream or turned subtitles off.
- `last_subfile`: kept across `reset()` on purpose.

`state.reset()` runs when playback stops or the video changes.

## One video, start to finish

1. `service.start` notices a new video, resets state, records
   `playback_started_at` and opens a window of at most 5 seconds
   (`subtitle_stream_settle_until`) for an embedded Dutch track to appear.
2. `subtitle_attach.attach_runtime_subtitle`:
   - `update_sub_stream` picks a preferred-language stream the player already
     has. An embedded track always wins.
   - `embedded_track_wait_active` holds off sidecars and downloads during that
     window. It ends the wait early once Kodi lists the video's own tracks (an
     embedded subtitle, or audio for a video without subtitles): Kodi reads an
     MKV or MP4 track list from the header at once, so no Dutch track can
     appear later. A sidecar listed alone does not end it (Kodi can list one
     before the embedded tracks), and TS/M2TS files keep the full 5 seconds
     because they can list tracks late. Logs: `Embedded-track wait ended
     early` with `waited=…`, or `Embedded-track wait kept`.
   - Otherwise a Dutch subtitle file that came with the video (Fen's
     `subs.sidecar_subtitles` hand-off) that Kodi did not select is attached
     (`attach_sidecar_preferred`, log `Attaching the Dutch subtitle that came
     with the video`) and checked by background sync.
   - Otherwise `selector_handoff.forced_subtitle_result` gives Fen's pick. A
     Dutch pick is attached directly and `background_sync` checks its timing.
     An English pick with `requires_ai_translation` goes straight to
     `ai_translate.translate_and_attach_subfile(..., full_file=True, source_check=...)`;
     its source timing is verified in the background (see step 4).
   - Otherwise a runtime search in the preferred languages
     (`keep_translated=True`, it never AI-translates). When that finds nothing
     and AI is on, an English subtitle file that came with the video is
     translated as a whole file (`translate_sidecar_english`, source
     `sidecar_english_full`, log `Translating the English subtitle that came with
     the video`); without one, the video's own English text track is the last resort
     (`embedded_translate.translate_embedded_live`).
3. Both timing checks read the video's timing no earlier than
   `timing_rules.TIMING_READ_START_DELAY_SECONDS` (5 s) after playback start,
   so the reads (tens of MB) do not compete with Kodi buffering the start of
   the video; the subtitle itself is attached before that. Log: `… waiting
   N.Ns after playback start before reading the video timing`. If playback
   stops or changes during that delay, the AI source check does nothing; the
   translation itself stops before its next batch.
4. Once the first translated cues are attached (the Luna notification),
   `ai_source_timing.start_source_verification` runs the full probe beside the translation,
   with the same steps as background sync for a Dutch subtitle: fixed offset, alternatives,
   per-section fit. Aligned, too little evidence or no fit leaves the translation as it is. A fixed
   offset, or a per-section fit of the source itself, retimes the translation without translating
   again: a retimed copy (`….translated.live.autosync.plus2000ms.nld.srt`, `…autosync.3sections.nld.srt`)
   is attached at once and at every later refresh and at the end, while the uncorrected translation
   stays attached and up to date so the viewer can switch back, as on the Dutch path (notifications
   `Subtitle timing corrected: ±N ms` / `Subtitle timing corrected per section`). A better other subtitle (an
   alternative, possibly fitted per section) stops the translation before its next batch and
   restarts it from that source, not verified again; if the translator already finished, the
   worker translates the better source itself. When no downloaded subtitle fits at all, the
   video's own English text track is that better source: the running translation stops and
   `embedded_translate` translates the track while the video plays.
   The own track is only used after downloaded subtitles failed: every line is a seek in the
   remote file (about 0.5 s on the TorBox CDN), so it is read a few minutes ahead of the
   playhead, never all at once. Logs: `Embedded English subtitle track found | …`,
   `Embedded English subtitle not usable: <reason> | …`, `Embedded English chunk translated |
   lines=… | from=… | to=… | total=…`, `Embedded English translation ended: <reason> | …`.
5. The full-file translation stops before the next batch when playback stops or
   another video plays, and the loop resets.

## Decisions that must survive later changes

- A timing correction never removes the uncorrected subtitle: the corrected copy is attached
  next to it. The embedded reference is sometimes the one that is off, and the owner switches
  back in Kodi's subtitle list (Dutch path: original vs `.autosync.`; AI path: the uncorrected
  live translation vs its `.autosync.` copy).

- A full-file AI translation never waits for the source timing check: Dutch subtitles must
  appear within seconds (a play measured 67 s when the 60 s probe ran first, and it only found the
  source already aligned). The check runs beside it with the same steps as background sync for a
  Dutch subtitle; a source found to be wrong costs the batches translated meanwhile.

- A subtitle the viewer picks during a running AI translation stays picked. Every refresh used
  to call `setSubtitles` and `showSubtitles(True)`, so on 2026-12-12 (Dateline S35E10, the
  embedded-track translation) choosing the video's English track lasted 4.5 s. Check
  `viewer_choice.viewer_chose_other_subtitle` before any new re-attach in these paths.

- a4k's AI translations are shown in sentence case even when the English source is in all caps
  (Dateline S35E09, 2026-12-12: the translator copied the broadcast captions' capitals). The
  AI must read sentence-cased English (the instruction in `instructions.txt` alone was ignored on a
  10-line chunk), because only the AI can tell names apart; `caption_case` after the translation
  only catches the lines it still returned in capitals. Downloaded subtitles shown as they are are
  not changed.

- An embedded subtitle track in the preferred language is always preferred.
- Embedded subtitle text is only read by `embedded_text.py`, a pure-Python
  reader, and only for an English text track whose lines the Cue index lists.
  Timing checks still use start times only (`subtitle_sync.py`). An
  ffmpeg/ffprobe extraction path existed but was never called and was removed in
  the first refactor step; Android TV devices such as the Shield have no
  ffmpeg. Do not bring it back. Do not scan Clusters for unindexed subtitle
  lines either: over a remote stream that reads most of the video.
- Never read the embedded track in bursts. On 2026-12-09 a 45-second read of all 1,079 lines
  of Miss Scarlet S02E01 (BTN) with 8 connections, followed by a 32-connection speed test, got
  this Mac refused by every `tb-cdn.st` host. Keep `embedded_text`'s 2 connections, 4 requests a
  second and stop-on-refusal, and read only the minutes ahead of the playhead.
- Automatic (API mode) searches drop other sites' AI/machine translations when
  a4k can translate itself (`search.__drop_translated_results`); the runtime
  search passes `keep_translated=True` because it never AI-translates.
- The OpenAI model stays pinned to `gpt-6-luna` (see README for all three pins).
- Timing replacement stays conservative: a weak or ambiguous probe leaves the
  subtitle as it is (`timing_rules.py`, `docs/subtitle-timing-validation.md`).
- The embedded subtitle tracks are the timing reference for a downloaded
  subtitle. English text tracks come first and behave as before; English image
  tracks (PGS/VobSub) are next, then up to three other-language tracks.
  Commentary and forced tracks are never used in the image and other-language
  tiers. Image tracks contribute timestamps only, never their pictures.
- Never accept a sidecar or download while an embedded Dutch track could still
  appear. Ending the embedded-track wait early is only safe once Kodi has
  listed the video's own tracks, and never for TS/M2TS files.
- Per-section timing never replaces a clean single shift. It runs when the selected subtitle
  and every downloaded alternative failed the fixed-offset check, and also when one shift is
  confirmed but a per-section fit of the same subtitle explains clearly more cues (its own
  rules: at least 65% of the cues and 10 percentage points more than the best single shift).
  One shift can be confirmed by only the largest section of a stepped subtitle: on Tracker
  S04E07 (2026-12-01) a 0 / +1.4 / +3.0 s source passed as -3000 ms with 471 of 592 cues and
  shifted the first eleven minutes wrongly. Sections start only after a pause in the subtitle.
- Among timing-confirmed alternatives a normal subtitle beats a hearing-impaired one (HI/SDH,
  by flag or name) when it has at least 90% of its matched cues and at most 25 ms more mean
  residual, the same rule as the reference-track choice (`timing_rules.pick_confirmed_candidate`).
  A translated HI subtitle carries its sound descriptions into the Dutch.
- The AI English fallback comes after the section step only, and only with AI
  translation on and a key; the English source must pass the fixed-offset
  check first.
- When even that finds nothing, `source_skip.request_source_skip` asks Fen Light for the next
  source (`subs.skip_source`), but only after an automatic run, when every other subtitle in
  the selected language was compared and rejected too (none left out by the limit of three)
  and every embedded subtitle track Kodi lists is Russian. Fen decides whether another source is left (at most two skips per play, within 120 s
  of the start). Miss Scarlet S04E03 (2026-12-19): a Russian voice-over release whose only
  Dutch subtitle was made for a cut 7 minutes shorter.
- The timing fallback's own downloads (`preserve_existing=True`) never write
  the suspend marker. The marker makes the poll loop reset the video, and a
  reset in the middle of the fallback reselected the rejected first Dutch
  stream and cleared the temp folder.
- Every log line keeps its wording; the owner and earlier reports search the
  Kodi log for them.
- No error in one video's subtitle pass may end the service. On 2026-12-14 (Hansel & Gretel's
  Halloween) playback stopped 1.6 s in, during the runtime search; the embedded-track step then
  asked Kodi for the playing file, `getPlayingFile` raised `Kodi is not playing any file`, and a4k
  did nothing for any video until Kodi restarted. `service.start` catches errors around
  `attach_runtime_subtitle` and `translate_next_chunk` (log: `Subtitle pass failed for this video,
  service keeps running`) and marks the video done so it is not retried every poll.
- Lengthening lines never moves a start time, and only touches a file that flashes as a whole
  (median line under 1.3 s). The first version changed every short line and touched 15-35% of
  the lines in good English files (+0.2 s each); the whole-file check keeps those exactly as
  they were.
- A runaway line is a typo in its end time and is ended in every file: Elf's OpenSubtitles Dutch
  file (2026-12-14) showed "Dat weet ik." from 00:14:32 to 00:29:03, under 205 later lines. A
  long line with at most one other line during it (a sign, a song) is kept.
- Automatic timing shifts under 0.8 seconds are never made (`timing_rules.MIN_RETIME_MS`): they are the
  English reference's timing style. Only the OSD sync button goes lower (`MANUAL_MIN_RETIME_MS`, 200 ms). The 16-start minimum for a reference track stays, because a file
  without a subtitle Cue index is sampled to about 30 starts.
- A sidecar hand-off is used only for the URL it names: Fen sets it before each playback and
  clears it with its other properties, but a4k still compares it with the playing URL (without
  the `|headers` part) so a later video never gets an earlier video's subtitle.

## Tests

`tests/service_fakes.py` has a fake `core` (Kodi, player, settings, window
properties), a fake API that serves SRT text per result name, and timeline
helpers. `tests/test_service_modules.py` covers state, selector hand-off,
languages and AI settings; `tests/test_service_flow.py` covers the timing check
outcomes, full-file and chunked translation, attach paths and one run of the
real poll loop; `tests/test_embedded_wait.py` covers the early end of the
embedded-track wait, the TS/M2TS exception and the timing-read delay;
`tests/test_embedded_text.py` builds small Matroska files in memory and covers
the text extraction (codecs, compression, unindexed tracks, SDH choice, failed
reads, stop); `tests/test_service_crash_guard.py` covers playback that stops during
a pass (no URL instead of an error, and the poll loop surviving a failed pass);
`tests/test_sidecar_subtitles.py` covers the sidecar hand-off (wrong video, Dutch attach, English
translation, AI off); `tests/test_subtitle_durations.py` covers line lengthening (start times kept,
normal files untouched, CRLF, cp1252) and runaway lines (Elf's line 204, a long sign kept). Run `python3 -m unittest discover -s tests` from the addon folder.

## Refactor history

Done in one release after 3.23.63, tested live by the owner before publishing:

1. Deleted the unused ffmpeg/ffprobe embedded-extraction code (11 functions)
   and a branch for an `'embedded_english'` source no caller sent. service.py
   went from 1,904 to 1,614 lines.
2. Moved AI translation to `ai_translate.py`, with `PlaybackState` replacing
   the shared `nonlocal` variables.
3. Moved the selector hand-off to `selector_handoff.py` and the source timing
   check to `ai_source_timing.py`; the shared thresholds went to
   `timing_rules.py`, background sync to `background_sync.py`.
4. Left `service.start()` as the poll loop (about 90 lines); attaching moved to
   `subtitle_attach.py`.
5. Added `tests/service_fakes.py`, `test_service_modules.py` and
   `test_service_flow.py` (28 tests).

Module-level names lost their leading underscore when they moved (for example
`_offset_to_apply` is now `timing_rules.offset_to_apply`).
