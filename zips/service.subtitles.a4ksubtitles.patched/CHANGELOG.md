> Maintainer note: Read `README.md` first for the current file map and shipped
> behavior. This file is release history only.

* v3.23.87:
  * `source_skip.request_source_skip(core, playback_url, subfile, other_subtitles, compared, log)`: the skip is asked when every other subtitle in the selected language was compared and rejected (`background_sync` records `compared`, at most three); it holds back only when some were left out by that limit. 3.23.85 asked only when no other subtitle existed. Live on the MacBook (2026-12-19), Miss Scarlet S04E04: EDITH and "The Diamond Feather" (531 cues, the same short cut) were both rejected against the Russian-only release, which kept playing; with this change it was skipped. Log: `source skip asked: no subtitle in this language fits ... | others_compared=1`.
  * Tests in `test_source_skip.py`: skip after a rejected second subtitle, no skip with a fourth left uncompared. Tests: 234.

* v3.23.86:
  * `viewer_choice`: a4k's own subtitle is now an external stream whose name matches a file a4k attached to the playing video. `set_subtitles` calls the new `remember_attached`, which keeps those names in the Home property `a4k.attached_subtitles` (JSON `video`, `stems`, at most 30; Kodi drops the language tag from the name, so that is matched without it). Any external stream used to count, but Fen also attaches torrent subtitle files: on You Can See Everything (2026-12-19) Kodi showed Fen's Portuguese file for a moment and it was taken for a4k's, and a viewer who picked such a file was switched back to the translation at the next refresh. With nothing remembered for the video, every external stream still counts.
  * Five tests in `test_service_flow.py`. Tests: 233.

* v3.23.85:
  * New `source_skip.py`: when an automatic background sync ends with "keeping the original" (no confirmed shift, no per-section fit, no AI English fallback), no other subtitle in the selected language was available to compare, and every embedded subtitle track Kodi lists is Russian, it sets the Home property `subs.skip_source` (JSON: `playback_url`, `reason`, `subtitle`, `embedded_subtitles`, `time`). Fen Light Patched 2.0.189 then plays the next source. Never from the OSD SYNC button. Log: `Background subtitle source skip asked` / `not asked: ...`.
  * `background_sync` records what the alternative search saw (`searched`, `others`) for that decision.
  * Live on the MacBook (2026-12-19), Miss Scarlet S04E03: the `MVO.Iyuno.Russia.WEB-DL` release (only a Russian subtitle track, 901 cues) was skipped 11 s after start; the next release (English track) kept playing. Seven tests in `test_source_skip.py`. Tests: 228.

* v3.23.84:
  * `timing_rules.MIN_RETIME_MS` 1000 -> 800: automatic sync now makes confirmed shifts from 0.8 s. Live on the MacBook (2026-12-15), Dexter: Resurrection S02E07's Dutch OpenSubtitles file was 900 ms late against the release's English SDH track (547 matched cues, residual 120 ms against 217 ms unshifted); auto-sync logged it as aligned and the OSD SYNC button had to fix it.
  * `test_a_shift_under_0_8_seconds_is_timing_style_and_never_made` pins 799 ms (left alone), 800 ms and the Dexter case (made). README and docs updated. Tests: 221.

* v3.23.83:
  * New `manual_sync.py`: the DutchTech Fuse 3 OSD SYNC button sets the Home property `a4k.manual_sync`, the service loop takes it within a second (also with auto-search off) and runs `background_sync` in manual mode on the subtitle a4k attached last: no auto-sync setting check, no once-per-file key, a notification for every outcome. An `.autosync.` copy on screen is checked again from its original, which is put back when it fits as it is. Subtitles picked in Kodi's subtitle search, never synced automatically, can now be synced this way (shift only; alternatives only for a4k's own picks).
  * The button makes confirmed shifts from 200 ms up (`timing_rules.MANUAL_MIN_RETIME_MS`, passed to `offset_to_apply`); automatic sync keeps `MIN_RETIME_MS` 1000. Without that the button could not fix anything auto-sync had not already fixed for a4k's own picks.
  * `subtitle_positions.set_subtitles` writes the attached file and the video to the Home property `a4k.active_subtitle`, from the service and from the subtitle-search plugin.
  * `start_background_subtitle_sync` returns whether it started a worker and records `state.sync_selected`; the automatic path is unchanged.
  * New `background_sync.embedded_timing`: the video's embedded cue starts are read once per video (`state.embedded_timing`, cleared by `reset()`); a later run reuses them and a run during a read waits for it. Live on the MacBook (Elf), a press 30 s in started a second 133 MB read beside the automatic one and took 20 s.
  * The button's log lines start with `Manual subtitle` instead of `Background subtitle`.
  * Live on the MacBook: Elf's Dutch subtitle, -500 ms by the button (23 of 23 sampled starts, residual 94 ms against 328 ms unshifted), which auto-sync had left as aligned.
  * Ten tests in `ManualSyncButtonTest`. Tests: 221.

* v3.23.82:
  * `timing_rules.MIN_RETIME_MS` is 1000 (was 150, with extra evidence up to 399 ms); `offset_to_apply` returns 0 below it and the shift otherwise. Used by background sync and the AI source check. A week of logs: 13 of 18 corrections were 0.2-0.6 s (Elf -0.5 s on its exact-release Dutch subtitle, from a sampled 31-start English track); the real desyncs were 1.3-8.1 s. `FALLBACK_MIN_EMBEDDED_CUES` stays 16: sampled files stop at about 30 starts.
  * New `subtitle_durations.end_runaway_lines`, called first in `set_subtitles`: a line over 10 s while at least two later lines start during it ends at its reading time (at least 2 s), before the next line. Elf's OpenSubtitles Dutch file had "Dat weet ik." from 00:14:32 to 00:29:03; now 00:14:34. No line changes in 28 normal subtitles.
  * Live on the MacBook: Elf with `Ended 1 runaway subtitle lines` and no 0.5 s shift.
  * Tests: the two small-offset tests are replaced by one for the 1 s rule (Elf's and Violent Night's numbers); a sampled 31-start reference still finds a 2.5 s shift; two runaway-line tests. Tests: 211.

* v3.23.81:
  * New `selector_handoff.sidecar_subtitle` reads Fen's `subs.sidecar_subtitles` hand-off (the subtitle files of the video's torrent or TorBox Cloud folder, downloaded by Fen 2.0.178) and only trusts it for the URL that is playing. `subtitle_attach.attach_sidecar_preferred` attaches a Dutch one before the selector step; `translate_sidecar_english` AI-translates an English one (full file, source `sidecar_english_full`) after the runtime Dutch search, before the embedded English track. Hansel & Gretel's Halloween (2026-12-14): the YTS torrent's English `.srt` was the only subtitle anywhere.
  * New `subtitle_durations.py`, called from `subtitle_positions.set_subtitles`: an SRT whose median line lasts under 1.3 s keeps each line up for its reading time (at least 1.2 s, 15 letters a second, at most 6 s), never closer than 0.08 s to the next line. Only end times move. The YTS file (median 0.67 s) gets 839 of 1,117 lines lengthened; 28 normal files from TorBox Cloud (median 1.8-3.4 s) and Elf's OpenSubtitles Dutch file (2.07 s) stay byte-for-byte the same.
  * Live on the MacBook: Hansel translated from the torrent's subtitle with `Kept N too-short subtitle lines up longer`; Spider-Man's embedded Dutch track and Elf's downloaded Dutch subtitle untouched.
  * New `tests/test_sidecar_subtitles.py` and `tests/test_subtitle_durations.py`; four tests that read an attached file's exact text now expect the longer end times. Tests: 209.

* v3.23.80:
  * `selector_handoff.current_playing_url` answers `''` when Kodi plays nothing instead of raising. Hansel & Gretel's Halloween (2026-12-14), stopped 1.6 s in during the runtime search: the embedded-track step called `getPlayingFile`, got `Kodi is not playing any file`, and the exception ended `service.start`; the next play logged nothing from a4k.
  * `service.start` catches errors around `attach_runtime_subtitle` and `translate_next_chunk`, logs `Subtitle pass failed for this video, service keeps running` with the traceback, and marks the video done.
  * Live on the MacBook: a stop 1.6 s in during the runtime search, then a replay that a4k handled normally.
  * New `tests/test_service_crash_guard.py` (both tests fail on 3.23.79). Tests: 200.

* v3.23.79:
  * `fallback_match_is_confirmed` also requires `matched_cues` of at least 1.5 times `chance_matches`, the median ordered-match count over every offset `_ordered_offset` scans. A torrent named Apt.Pupil.1998…-N0DS13 that held The Good Son (1993) gave its embedded English track to the AI source check: 166 pairs at -10.1 s against 137 by chance, and the Dutch translation ran 10 s early. A real alignment stands clear of chance (The Mist: 866 against 358).
  * Live on the MacBook: the same file then rejected -18.5 s (101 against chance 73) and kept the embedded translation; the Apt Pupil [Prof] Dutch SRT still applied -3.9 s (648 of 708 cues).
  * New fixture `tests/fixtures/apt_pupil_1998_wrong_video_timing.json` (timestamps only).

* v3.23.78:
  * OpenSubtitles movie results with CD1 and CD2 now retain both file IDs. The downloader joins and renumbers both SRTs before Kodi loads the file.
  * When CD2 resets its clock, a4k downloads one full-length timing reference for the same movie and language. Both halves must match independently. If the join fails, automatic search can try another release.
  * On the MacBook, The Magic of Belle Isle (2012) played with 1,355 Dutch cues across both discs. The embedded timing check matched 24 of 32 sampled starts at zero offset.
  * All 196 tests passed.

* v3.23.77:
  * All-caps English is sentence-cased before the AI reads it (`caption_case`): a full-file translation gets a sentence-cased copy in `embedded_work_dir` (`calmed_source_copy`; the downloaded file and the temp folder untouched), the embedded-track translation sentence-cases each chunk, continuing a sentence from the line before the chunk when that line was read. Only the AI can tell names apart, so it now gives them their capitals back; the 3.23.76 instruction alone was ignored on a 10-line chunk and the safety net then lowercased names. The safety net after the translation stays. Log: `English source in all caps: sentence-cased N lines before translating`.
  * `Calmed N all-caps subtitle lines` now logs the start of the first such line (`first=…`).
  * `viewer_choice`: an empty current subtitle (the player just closed) is no viewer choice; a chunk finishing right after playback stopped logged `Viewer chose another subtitle`.
  * Live on the MacBook: Dateline S35E09, every chunk reached the AI sentence-cased (216/1,595 lines); the safety net still fixed one line per refresh from the fourth chunk on.
  * Tests: 188.

* v3.23.76:
  * All-caps sources no longer give all-caps translations. The translator's `instructions.txt` asks for normal sentence case (capitals for sentence starts, names, titles and acronyms; `>>`/`>>>` as a leading `- `). New `caption_case.py` is the safety net on a4k's own AI translations (full-file live and final file, embedded-track live file): a cue with at least 4 letters, 80% of them capitals, is lowercased with a capital at each sentence start (carried over cues), Dutch `IJ` and a short acronym list kept, `>>`/`>>>` turned into `- `. Downloaded subtitles are untouched (names would lose their capitals). Log: `Calmed N all-caps subtitle lines | file=…`.
  * Why: Dateline S35E09 (US broadcast captions, 1,595 lines, all caps) was translated with the video's own English track on 2026-12-12 and the Dutch kept the capitals (`>> CHRISTIAN IS DOOD?`).
  * Live on the MacBook: S35E09 showed normal case. The first 10-line chunk still came back from the AI in capitals and the safety net fixed all 10 (`Calmed 10 all-caps subtitle lines`), so the instruction alone is not enough for small chunks; names that do not start a sentence then stay lowercase.
  * Tests: 183 (`CaptionCaseTest`, `AllCapsTranslationTest`).

* v3.23.75:
  * A subtitle the viewer picks during a running AI translation stays picked (`viewer_choice.py`). Every live refresh called `setSubtitles` and `showSubtitles(True)`, so choosing the video's English track lasted until the next batch or chunk: on 2026-12-12 Dateline S35E10 (embedded-track translation, MacBook) switched back to Dutch 4.5 s after the viewer picked English; the Shield showed the same on the downloaded-English path.
  * Rule: once Kodi has shown a4k's subtitle (external stream, subtitles on; one wait of at most 2 s after the first attach), a later look that finds an embedded stream or subtitles off sets `state.viewer_chose_subtitle`. Checked before every live refresh, the timing-fix attach, the final attach and each embedded-track chunk. The translation then stops (`the viewer chose another subtitle`), does not restart from a better source, and keeps its files and the temp folder so the partial Dutch translation stays selectable. Switching between a4k's own external files (live translation vs `.autosync.` copy) is not a choice; a Kodi that does not answer keeps the old behaviour.
  * Logs: `Live AI subtitle is on screen | enabled=… | index=… | language=… | name=…`, `Viewer chose another subtitle; the AI translation stops replacing it | …`.
  * Live on the MacBook: the embedded-track translation showed as `… translated live (extern)`; picking `Original | English (United States)` stuck and the translation ended at 50/616 lines.
  * `is_external_subtitle` moved from `subtitle_attach` to `viewer_choice` (still importable from `subtitle_attach`).
  * Tests: 174 (`ViewerSubtitleChoiceTest`, `ViewerChoiceRuleTest`).

* v3.23.74:
  * Pickier 150-399 ms autosync (`timing_rules.offset_to_apply`): a small shift now needs at least 50 matched cues (`SMALL_OFFSET_MIN_MATCHED_CUES`) and zero offset clearly worse: at most 60% as many ordered matches (`SMALL_OFFSET_ZERO_MATCH_RATIO`, was 75%), or a mean residual worse by at least 125 ms and at least half the shift (`SMALL_OFFSET_MIN_RESIDUAL_GAIN_MS`, was a flat 75 ms). Below 150 ms and from 400 ms nothing changed. Shared by background sync and the AI source check.
  * Why: uploaded logs from 2026-11-25 to 12-10 had 22 of 63 applied corrections in this band, nearly all +/-200 or 300 ms on new WEB-DL and MeGusta releases (MobLand, Dutton Ranch, Tulsa King, Tracker), where the Dutch subtitle was often timed better than the embedded English track; Ray Donovan S01E01 was moved -300 ms on 11-13 matched cues.
  * The sync log lines `applied` and `subtitle already aligned` now include `matched_cues`, `zero_offset_matches`, `residual_ms` and `zero_offset_residual_ms`, so small-shift decisions can be checked from uploaded logs.
  * Live on the MacBook: Chicago Med S10E02 (AMZN WEB-DL, Dutch SRT) was shifted -300 ms by 3.23.73 (505 vs 412 matches, residual 127 vs 224 ms); it now stays unshifted and looked in sync.
  * Tests: 166 (`test_small_offset_is_picky_about_sample_size_and_gain`).

* v3.23.73:
  * Centre subtitle position tags. Subtitles made from broadcast captions (the BTN/PBS English subtitle for Miss Scarlet S02E02 has `{\an1}`, bottom left, on 565 of its lines) showed in a corner, and AI translations copied the tags. `subtitle_positions.set_subtitles` now attaches every subtitle a4k shows (all ten former `setSubtitles` calls): in an SRT, an1-an3 lose the tag (bottom centre), an4-an6 become an5 and an7-an9 an8, other tags kept, non-UTF-8 bytes kept; ASS/SSA files untouched. Log: `Centred N subtitle position tags`.
  * Translate the video's own English text subtitle track when no downloaded subtitle fits: the English source check finds no matching English subtitle (`check_ai_source` returns `embedded_translate.EMBEDDED_SOURCE`, the running translation restarts into it); background sync finds no Dutch and no timing-confirmed English subtitle (`try_ai_english_fallback`, source `background_embedded_english_live`); or nothing was found at all (`subtitle_attach`). A downloaded subtitle that fits still wins.
  * `embedded_text.open_english_track` reads the header, Tracks and Cues and picks an English UTF-8, ASS/SSA or WebVTT track whose lines the Cue index lists with CueRelativePosition (at least 100; normal before SDH unless `prefer_sdh`; zlib and header stripping decoded). `EnglishTrack.read_lines` reads only the asked lines, one small range read each, over at most 2 kept-alive connections and 4 requests a second; a refused connection or 4 failed reads in a row block it for the rest of the playback.
  * `embedded_translate.translate_embedded_live` runs on its own thread: lines from 10 s behind to 4 min ahead of the playhead, first chunk 10 lines, then 40, each translated as a small SRT and merged into `embedded <video>.translated.live.<lang>.srt`, which is reattached after each chunk. It stops on playback stop or change, a blocked server, or Kodi shutdown, and marks the subtitle active from the start so the poll loop keeps the temp folder.
  * Why not all at once: the first version read the whole track before translating. On Miss Scarlet S02E01 (BTN, 2.6 GB, 1,079 SDH lines) it read 293 lines in 48 s with 8 connections; a following 32-connection speed test got the MacBook refused by every `tb-cdn.st` host.
  * The chunk files of the embedded translation live in `embedded_work/` in a4k's profile folder, not in `temp/`: a4k clears `temp/` the moment playback stops, and a chunk still being translated logged `Embedded English chunk failed: [Errno 2] No such file or directory`. A chunk cut short by a stop is now logged as `Embedded English chunk stopped`; the chunk files are removed when the run ends.
  * Live on the MacBook: a local 10-minute 3 Mbps test MKV (195 lines) over HTTP showed the first Dutch lines 6.8 s after the video opened. The Daily Show S31E141 (TorBox, English SDH UTF-8 track, 1,071 indexed lines, no subtitle on OpenSubtitles): first Dutch lines about 5 s after play, about 4 minutes read ahead, no failed reads. The Amazing Race S39E01/E02 (MeGusta) had a fitting English OpenSubtitles download, so the downloaded subtitle was translated and the embedded track was not used, as intended.
  * Tests: 165 (`tests/test_subtitle_positions.py`; `tests/test_embedded_text.py` with in-memory Matroska files, pacing and blocking; `EmbeddedLiveTranslationTest` for the playhead window, chunks, stops mid-chunk and the temp folder; flow tests for the three fallback points).

* v3.23.72:
  * Full-file AI translation starts at once and the English source is checked beside it (`subtitle_attach.download_and_attach_result` passes `source_check`; `ai_source_timing.start_source_verification` starts after the first partial attach). Dutch appeared about 2 s after play instead of about 20-25 s (and 67 s when the check ran first with the full probe on Tracker S04E05, only to find the source aligned). The check uses the full background-sync budget (`AI_SOURCE_TIMING_MAX_SECONDS = subtitle_sync.MAX_READ_SECONDS`) and returns a `SourceCheck` (`check_ai_source`): aligned, too little evidence or no fit keep the translation; a fixed offset or a per-section fit of the source retimes it without translating again (`ai_translate.apply_timing_fix`, `write_translation_copy`, `retimed_text`); an alternative English subtitle (or one fitted per section) stops the translation before its next batch (`SOURCE_REPLACED`) and restarts it, or, after the translator finished, translates it on the worker thread. The retimed copy is attached as its own file (`timing_fix_path`, e.g. `.translated.live.autosync.minus2000ms.nld.srt`); the uncorrected translation stays attached and up to date. A per-call `PlaybackState.ai_translation_token` keeps a late result of an older translation from touching a newer one; playback ending wins over a pending restart. New state: `ai_translation_token`, `ai_timing_fix`, `ai_source_replacement`.
  * Both paths: a confirmed single shift is checked against a per-section fit of the same subtitle, which wins under its own rules (65% of the cues, 10 points over one shift). Tracker S04E07 with a 0 / +1.4 / +3.0 s source had passed as -3000 ms (471 of 592 cues); now 590 of 592 at 0 / -1400 / -3000 ms. Background sync attaches the fitted copy next to the original.
  * Section fitter: a section whose path offset sat at the edge of the widened plateau (`SECTION_SAME_STEPS`), up to 600 ms from where its cues match, found no pairs and discarded a clean fit; it is now re-centred first (`subtitle_sync._centred_section_offset`), only when the path offset cannot confirm the section itself, so King of Queens S08E04 keeps -100 / +1400 / +3000 ms.
  * Among timing-confirmed alternatives a normal subtitle beats a hearing-impaired one (flag, or `.Hi`/`SDH` in the name) with at least 90% of its matched cues and at most 25 ms more mean residual (`timing_rules.pick_confirmed_candidate`, `is_hearing_impaired_result`, `normal_is_nearly_as_strong`, shared with `best_embedded_match`).
  * Live on the MacBook with test overrides of the English source: aligned (Tracker S04E05, S04E07, S04E08), no fit kept (King of Queens S08E04), -2000 ms offset (S04E05), per-section (S04E07) and restart from an alternative (S04E04, three times).
  * Tests: 131 (translate-first paths, late results, restart races, sections over one shift, hearing-impaired preference).

* v3.23.71:
  * Cluster sampling (files whose Cue index lists too few subtitle starts) may run for 60 seconds instead of 30 (`subtitle_sync.MAX_READ_SECONDS`); the byte cap is 300 MiB instead of 150 (`MAX_READ_BYTES`), just above the 72-read plan. It stops early once all 24 timeline windows were read and 30 distinct starts were found (`SAMPLE_WINDOWS`, `SAMPLE_ENOUGH_STARTS`; stats `limit: enough`). The AI source check keeps its 12-second budget, and files with indexed subtitle starts never sample.
  * Live: Ray Donovan S01E01 (4.7 GB 1080p, 12 indexed English starts). Under the old budget two plays found 12 starts and kept the Dutch SRT unchecked; with 60 seconds the play found 26 starts (153 MB) and applied -300 ms from 13 pairs.
  * Add 2 tests in `tests/test_subtitle_sync.py` for the early stop and for reading on while starts are scarce.

* v3.23.70:
  * Very last resort of background sync (`background_sync.try_ai_english_fallback`): when the selected subtitle, every downloaded alternative and the per-section step all fail, the selected language is not English and AI translation is on with a key, search English subtitles, keep the best timing-confirmed one (`ai_source_timing.best_timed_alternative_source`, retimed when needed) and translate it with `ai_translate.translate_and_attach_subfile(..., full_file=True)`. With no English match the original stays.
  * Live: Medium S07E08 (TrollHD AMZN WEBRip). Both Dutch SRTs were no better than chance against the English track, even per section. Two English DVDRip SRTs were rejected and the FGT WEBRip English SRT confirmed (792 pairs, zero offset); the first translated Dutch lines were on screen 18 s after playback start.
  * Add 3 tests in `tests/test_service_flow.py`: translation of a confirmed English source, nothing when AI is off, nothing when a subtitle fits per section.

* v3.23.69:
  * Per-section timing as the last resort of background sync (`background_sync.try_section_fallback`, `subtitle_sync.find_section_offsets`, `find_best_section_offsets`, `retime_srt_sections`; `timing_rules.section_autosync_path`, `describe_sections`). It runs only after the selected SRT and every downloaded alternative failed the fixed-offset check, on all of them, the selected one first. Sections start after pauses of at least 8 s; at most four offsets within +/-60 s; the sections must match 65% of the cues and 10% more than the best single shift, each section 8 pairs, 55% of its cues and at most 250 ms mean residual. The result is attached as `.autosync.Nsections.srt` with the notification `Subtitle timing corrected per section`.
  * Live: The King of Queens S08E04 (PCOK WEBRip). NORDiC and FoV HDTV Dutch SRTs both failed the fixed-offset check; FoV was fitted at -100 / +1,400 / +3,000 ms from 6 / 115 / 628 s (242 of 311 cues, against 200 for one shift) and kept; NORDiC was rejected.
  * Add `tests/fixtures/the_king_of_queens_s08e04_timing.json` (numbers only) and 6 tests in `tests/test_subtitle_sync.py` and `tests/test_service_flow.py`, including one that sections are not tried when an alternative fits with one shift.

* v3.23.68:
  * The background timing fallback notification reads just `Subtitle fallback matched timing`; the release name ran off the screen. The log lines `Background subtitle fallback confirmed candidate` and `Background subtitle fallback applied` still name the subtitle.

* v3.23.67:
  * Background timing fallback downloads (`download(..., preserve_existing=True)`) no longer write or delete the suspend-service marker. With AI translation on, the marker made the poll loop `state.reset()` the video while the worker downloaded candidates; the next pass then ran `update_sub_stream`, reselected the first Dutch stream (the rejected original) and cleared the temp folder, deleting the confirmed replacement. Downloads from Kodi's subtitle search still suspend the service.
  * A file whose only subtitle track has an undefined language (`und`, empty, `unk`; Kodi shows UNK) uses it as an English reference (`subtitle_sync._is_lone_undefined_track`), unless it is forced or commentary. Several undefined tracks stay in the other-language tier.
  * Live: Person of Interest S04E02 (KiNGS WEB-DL, one `und` text track). 3.23.66 confirmed "NL Subs SAM TBS" (283 pairs) over the NORDiC selector pick and switched back to NORDiC 0.4 s later; 3.23.67 logged `tier=english_text` and kept SAM TBS.
  * Add 3 tests in `tests/test_service_modules.py` and `tests/test_subtitle_sync.py`.

* v3.23.66:
  * The video's embedded subtitle tracks are the timing reference for every downloaded subtitle, now also when they are images. `subtitle_sync.embedded_cue_candidates` picks the reference by tier (`REFERENCE_TIERS`): English text tracks exactly as before; else English image tracks (`S_HDMV/PGS`, `S_VOBSUB`, `S_DVBSUB`); else up to three other-language text tracks; else up to three other-language image tracks. The first tier with a track of at least 16 starts wins. The image and other-language tiers skip commentary and forced tracks. Only Cue-index or block timestamps are read, never subtitle text or images; a PGS track's extra caption-clear events are skipped by the ordered one-to-one matcher.
  * New log lines `Background subtitle sync reference | tier=… | tracks=number:language:codec:starts` and `AI source timing reference | …` (`timing_rules.describe_reference`). Existing log lines are unchanged.
  * Live: The Mist (2007) CE Blu-ray x264-Grym has only PGS subtitles, so 3.23.65 logged `embedded_tracks=0` and kept a Dutch SRT made for the UHD remux; 3.23.66 used the English PGS track (3,794 starts, probe 1.7 s) and applied -10,500 ms with 866 of 1,037 cues matched. MobLand S01E04 (English text tracks) still took the English text tier and kept its aligned FLUX subtitle.
  * Add `tests/fixtures/the_mist_2007_pgs_timing.json` (numbers only) and 8 tests in `tests/test_subtitle_sync.py` and `tests/test_service_flow.py`.

* v3.23.65:
  * End the embedded-track wait (at most 5 seconds after the video starts) as soon as Kodi lists the video's own tracks: an embedded subtitle, or audio for a video without subtitles (`subtitle_attach.embedded_track_wait_active`). Kodi reads an MKV or MP4 track list from the header at once, so no Dutch track can appear later. A sidecar listed alone does not end the wait, and `.ts`/`.m2ts`/`.mts`/`.m2t` videos keep the full 5 seconds because they can list tracks late. Logged as `Embedded-track wait ended early … waited=…` or `Embedded-track wait kept`.
  * Both timing checks (background sync and the AI source check) read the video's timing no earlier than 5 seconds after playback start (`timing_rules.TIMING_READ_START_DELAY_SECONDS`, `wait_before_timing_reads`), so the reads do not compete with Kodi buffering the start of the video. If playback stops or changes during that delay before an AI translation, nothing is translated.
  * Live: on MobLand S02E05 and Dexter: Resurrection S02E05 the Dutch subtitle appeared 2.4 s and 1.7 s after start instead of 7 to 8 s; an embedded Dutch track was still picked first; the AI path (You Can See Everything) showed its first translated lines 12.2 s after start, as before.
  * Add `tests/test_embedded_wait.py` (13 tests); `tests/service_fakes.py` gains audio tracks and recorded monitor waits.

* v3.23.64:
  * Refactor the playback service with no behavior change; every log line keeps its wording. `service.py` (1,904 lines, one 1,550-line `start()` with 42 nested functions sharing `nonlocal` state) is now a 109-line poll loop, and the work moved to `service_state.py` (`PlaybackState`, `ServiceContext`), `subtitle_attach.py`, `selector_handoff.py`, `ai_translate.py`, `ai_source_timing.py`, `background_sync.py`, `timing_rules.py` and `runtime_languages.py`. Module map, shared state and the rules that must not change: `docs/service-structure.md`.
  * Remove the never-called ffmpeg/ffprobe embedded-subtitle extraction (`try_embedded_english_ai_translation` and 10 helpers) and an unreachable `'embedded_english'` range branch. a4k still never extracts embedded subtitle text; timing comes from the Matroska Cue index.
  * Module-level helpers lost their leading underscore when they moved (for example `_offset_to_apply` is now `timing_rules.offset_to_apply`).
  * Add `tests/service_fakes.py`, `tests/test_service_modules.py` and `tests/test_service_flow.py` (28 tests, including one run of the real poll loop on a fake Kodi). Live-tested on an embedded Dutch track, direct Dutch subtitles with and without a timing correction, and a full-file AI translation that stopped when playback stopped.

* v3.23.63:
  * Timing-check the English source before full-file AI translation (`timing_checked_ai_source` in `service.py`): compare it against the embedded English cue timings (12-second probe budget); translate it as is when aligned, translate a retimed copy for a confirmed fixed offset, or download up to three other English subtitles and translate the best confirmed match. Too little embedded evidence, or no match at all, translates the subtitle as downloaded. Follows the `general.auto_sync_subtitles` setting; logged as `AI source timing`.
  * `subtitle_sync.embedded_cue_candidates()` takes an optional `max_seconds` probe budget.
  * The runtime search during playback passes `keep_translated`, so it keeps AI/machine-translated results: that path never AI-translates, and 3.23.62 left it with no subtitle when only an AI upload existed.

* v3.23.62:
  * Drop AI- and machine-translated results (for example OpenSubtitles' `os-auto` uploads) in automatic (API-mode) searches when a4k's own AI translation is on and has a key; the target-language search then comes back empty and the English source is translated with `gpt-6-luna`. Manual searches and setups without AI translation keep them. Logged as `search.skip_translated`.
  * On Dexter: Resurrection S02E05 the OpenSubtitles AI translation had 43 flagged errors against 11 for `gpt-6-luna` from the same English source, mostly sentences broken across cues and idioms taken literally.

* v3.23.61:
  * Check before every AI batch whether playback stopped (after a 5-second grace for stream reopens), a different file is playing, or Kodi is exiting; stop, save what is done, skip attaching, and return to the service loop. Previously the full-file translation ran to the end with no viewer, spending API calls and blocking subtitle handling for the next video.
  * `gptsubtrans.translate()` takes `should_stop` and returns the stop reason (or `None` when complete), logging `Translation stopped (<reason>): attempted X/Y batches`.

* v3.23.60:
  * Pin OpenAI subtitle translation to `gpt-6-luna` in `service.py`, `gptsubtrans/__init__.py` and `Provider_OpenAI.py`; on the same full movie it translated all 3,387 cues, where `gpt-4.1-mini-2025-04-14` left one blank.
  * Route GPT-5 and later models through the reasoning client (`reasoning_effort=low`) and send `temperature` only when a caller passes one, since these models reject a custom temperature.
  * Build the translation notification from the model name (`GPT-6 Luna Translated` / `GPT-6 Luna live vertaald`) and update the settings label.

* v3.23.59:
  * Retry the AI provider after timeouts, dropped connections, HTTP 5xx/408/409/425 and rate limits (waits capped at 60 seconds); bad keys, bad requests and exhausted quota still stop at once.
  * Skip a batch the provider cannot be reached for and retry it once later in the run; stop only after five unreachable batches in a row.
  * Remove subtitle text from log output; unmatched-cue diagnostics log cue numbers, timing, word count, `duplicate_source` and nearby cue numbers.

* v3.23.58:
  * Repackage the tested playback-aware AI subtitle translation and cue-number recovery changes.

* v3.23.57:
  * Choose the next pending AI translation batch from the current play position so seeks and resumes get translated first, then continue across the complete subtitle file.
  * Refresh the live Dutch subtitle file after a seek, including when that area was translated since the last refresh.
  * Match misnumbered AI response cues to unique echoed source text before retrying; retry unresolved batches once, continue after persistent gaps, and log actual completion.

* v3.23.56:
  * Normalize Kodi's Dutch subtitle codes before comparing tracks, allowing the embedded-track wait to work when a sidecar is reported as `dut` and the preference as `nld`.

* v3.23.55:
  * Prefer an embedded Dutch subtitle over a Dutch sidecar. If only the sidecar appears, use it after the embedded-track wait instead of downloading another subtitle.

* v3.23.54:
  * Give Kodi five seconds to expose embedded subtitle tracks before downloading a fallback, so a Dutch track in a remote video can be selected first.

* v3.23.53:
  * Enable automatic subtitle timing validation once for existing profiles, including those previously saved as off. A later manual change to off remains off.

* v3.23.52:
  * Enable conservative automatic subtitle timing validation by default for new installations. Remove the old startup migration that forced the setting off; existing saved preferences remain intact.
  * Validate the selected SRT against embedded English timing and compare available alternatives when timing evidence is sufficient. Replace only after a strong confirmed match; otherwise retain the original subtitle.

* v3.23.51:
  * Preserve the full provider release name in the downloaded subtitle filename, allowing Kodi to display the complete codec and release group in its subtitle selector.

* v3.23.49:
  * Migrate existing profiles to the experimental subtitle-timing feature's explicit opt-in state. The migration turns it off once, then preserves the user's later choice.

* v3.23.48:
  * Restore background subtitle timing correction as an opt-in test feature. It retimes an external UTF-8 SRT only after a high-confidence fixed-offset match against the embedded English text-subtitle timeline, then displays the applied offset on screen.

* v3.23.47:
  * Return no subtitle results when the configured language list is empty instead of dividing by zero while enforcing the per-language result limit.

* v3.23.46:
  * Return no subtitle results when the configured language list is empty instead of dividing by zero while enforcing the per-language result limit.

* [v3.23.43](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.43):
  * Localize translated-subtitle notifications to Dutch when Fen Light Patched's menu language is set to Dutch.

* [v3.23.38](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.38):
  * Make OpenSubtitles TV episode searches exact in API mode: prefer `parent_tmdb_id + season_number + episode_number`, fall back to `parent_imdb_id + season_number + episode_number` only when TMDb is missing, and return no OpenSubtitles rows instead of using a broad title query when neither exact ID exists.
  * Validate returned OpenSubtitles TV rows against the expected parent ID, season, and episode before ranking so unrelated shows cannot enter the selector pool.
  * Keep OpenSubtitles AI/machine-translated Dutch rows available as fallback while normal non-translated Dutch rows remain preferred before any GPT-translated English fallback.

* [v3.23.37](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.37):
  * Keep AI subtitle translation off for fresh installs until an API key is entered, while leaving the API key field editable.
  * Disable stale saved AI translation toggles at runtime when no API key is configured.

* [v3.23.36](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.36):
  * Make the bundled GPT subtitle translator import on Kodi Windows builds that still run Python `3.8.15` by postponing modern `list[...]` and `str | None` annotation evaluation.
  * Log bundled translator import failures explicitly so future fallback failures point at the real cause instead of surfacing later as a missing `gptsubtrans` attribute.

* [v3.23.35](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.35):
  * Pin OpenAI subtitle translation to `gpt-4.1-mini-2025-04-14` even when older Kodi userdata still contains `gpt-4.1-2025-04-14`.
  * Persist the pinned mini model back into the a4k settings value at runtime so the settings screen no longer carries a stale full-model override.

* [v3.23.34](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.34):
  * Rename the local GPT fallback notification to `GPT4 Translated`.

* [v3.23.33](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.33):
  * Show the same `Selected subtitle is AI-translated` notification when a locally translated English fallback is actually attached.

* [v3.23.32](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.32):
  * Switch the default OpenAI subtitle translation model to `gpt-4.1-mini-2025-04-14` to reduce fallback translation cost while keeping a stable GPT-4.1-family snapshot.

* [v3.23.31](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.31):
  * Translate selector-matched English OpenSubtitles fallbacks into Dutch as a full-file, resume-aware live subtitle.
  * Prefer embedded Dutch subtitle streams before forcing the English AI fallback.
  * Refresh one stable `.translated.live.nld.srt` file during translation and overwrite it with the final full-file subtitle so Kodi labels the external track as Dutch.

* [v3.23.29](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.29):
  * Search OpenSubtitles TV episodes by parent show IMDb id plus season/episode before text fallbacks, so numeric show titles like `1923` return the full episode subtitle set and feed selector ranking with the correct release-specific candidates.

* [v3.23.28](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.28):
  * Rebrand the patched add-on metadata under `DutchTech` so Kodi listings no longer show the upstream or placeholder provider name for this repo build.

* [v3.23.26](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.26):
  * Bypass the persisted subtitle-results cache during API-mode searches so Fenlight pre-play subtitle gathers always use a fresh subtitle result set instead of stale runtime cache state.

* Session note (2026-04-11):
  * Consume Fenlight's selector-provided subtitle payload at runtime, keyed to the active playback source, so autoplay now tries the exact source/subtitle pairing chosen by the centralized selector before falling back to a fresh runtime search.
  * Keep built-in subtitle stream preference intact while making selector-forced external subtitle attempts source-specific, so retrying from source 1 to source 2 carries the second source's matched subtitle instead of reusing stale runtime ranking.
  * Speed up selector-backed startup attachment by fast-polling during the first few playback seconds and trying the forced selector subtitle before waiting on the IMDb metadata gate used by the fallback runtime search path.
  * Session validation on `Avatar: Fire and Ash` confirmed the live runtime path now logs `Using selector-matched runtime subtitle` and attaches the exact selector-backed LAMA subtitle for the played LAMA source.
  * Shift OpenSubtitles movie retrieval toward IMDb-first API searches, then use lighter title and year variants only as fallback, after manual API checks proved the simpler query shape returned valid results for titles the older constrained path missed.
  * Add filename-year correction for movie OpenSubtitles searches so bad metadata years no longer suppress valid subtitle hits in cases like `Good Luck, Have Fun, Don't Die`.
  * Session validation confirmed the new movie search path recovers automatic Dutch subtitle downloads for titles like `The Bride!` after Kodi reloads the long-running a4k service.
  * On OpenSubtitles download `401`, clear the cached auth state, re-login once, and retry the same download candidate so stale token failures recover instead of forcing an unnecessary provider fallback.
  * Session validation on `Glengarry Glen Ross` confirmed the new recovery path: `401 -> login 200 -> retry download 200 -> subtitle attached`.

* [v3.23.23](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.23):
  * Consume Fenlight's selector-provided subtitle payload at runtime, keyed to the active playback source, so autoplay tries the exact source/subtitle pairing chosen by the selector before falling back to a fresh runtime search.
  * Keep built-in subtitle stream preference intact while making selector-forced external subtitle attempts source-specific across autoplay retries.
  * Speed up selector-backed startup attachment by fast-polling during the first playback seconds and trying the forced selector subtitle before the IMDb-gated fallback runtime search.
  * Shift OpenSubtitles movie retrieval toward IMDb-first searches, then use lighter title and year variants plus filename-year correction fallback when metadata is wrong.
  * On OpenSubtitles download `401`, clear cached auth state, re-login once, and retry the same candidate so stale token failures recover automatically.

* [v3.23.22](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.22):
  * Refresh stale cached OpenSubtitles rows when translation markers are missing so shadow snapshots and downstream selectors do not silently lose `ai_translated` and `machine_translated` state.
  * Make API-mode Fenlight probing survive live Kodi builds where `xbmc.Player().getPlayingFile` is read-only by falling back to mocked a4k video metadata helpers instead of hard-failing the search.
  * Add a backward-compatible `logger.info(...)` alias in the Kodi logger shim so shadow subtitle snapshot logging no longer throws `module 'a4kSubtitles.lib.logger' has no attribute 'info'`.
  * Record the follow-up `Hoppers` investigation result: direct OpenSubtitles API reproduction returns the Dutch `SyncUP` subtitle with `ai_translated=true`, while the active live Kodi a4k runtime path still serializes the same subtitle as `false/false`, so more runtime-path tracing is still required before treating the live issue as fixed.

* [v3.23.21](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.21):
  * Prevent autoplay subtitle preparation from crashing when uploader comments contain Unicode digit separators such as `²`.
  * Rewrite matching-stem runtime subtitle temp filenames before attach so Kodi shows a readable external subtitle name instead of collapsing to generic `(External)`.

* [v3.23.20](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.20):
  * Migrate the Kodi settings dialog to the current schema so provider toggles and account fields no longer reset while switching categories.
  * Restore selector shadow snapshots for multi-provider runs, including paired Fenlight source snapshots plus history-only runtime/manual subtitle snapshots so shared latest shadow aliases stay rebuildable.
  * Make manual subtitle picks bypass Kodi's TempSubtitle handoff and attach the real downloaded file directly so Kodi shows the chosen release name without the old false failed-download notice.

* [v3.23.19](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.19):
  * Refresh packaged branding and artwork so repo installs stop reusing the old selector-test presentation from stale Kodi package caches.

* [v3.23.18](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.18):
  * Add universal [AI]/[MT] badges to manual search subtitle rows so translated results are clearly marked across skins.

* [v3.23.17](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.17):
  * Prefer full OpenSubtitles release names over truncated file names so downstream selector ranking can use the real release stem.
  * Keep API-mode settings overrides compatible with Kodi's read-only Addon object during pre-play subtitle gathers.
  * Refresh cached OpenSubtitles rows when translation markers are missing before selector ranking so `ai_translated` and `machine_translated` state stays accurate.

* [v3.23.13](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.13):
  * Fix comment-fallback ranking crashes in final subtitle selection.

* [v3.23.12](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.12):
  * Use OpenSubtitles uploader comments as a fallback-only compatibility signal after direct filename matching.

* [v3.23.11](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.11):
  * Demote AI and machine-translated subtitle results during final ranking so they only win as fallback.

* [v3.23.10](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.10):
  * Move full release history into CHANGELOG.md so repository metadata stays compact.

* [v3.23.9](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.9):
  * Fix OpenSubtitles download retries and cleanup after failed downloads.
  * Improve subtitle ranking for prerelease and release-family mismatches.
  * Add resilient OpenSubtitles movie fallback search when year metadata is wrong.
  * Show a notification when an AI or machine translated subtitle is selected.

* [v3.23.7](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.7):
  * Relax OpenSubtitles TV episode IMDb filtering in API-mode pre-play searches so valid episode subtitle results survive to Fenlight matching.

* [v3.23.6](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.6):
  * Add targeted search pipeline logging for API-mode pre-play debugging, including raw service results and each prepare/filter stage.

* [v3.23.5](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.5):
  * Mock the full video metadata entrypoint in API mode so subtitle probing can run before playback without Kodi player state.

* [v3.23.4](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.4):
  * Skip immutable xbmcvfs.File method overrides in live Kodi so API-mode subtitle probing can continue without mocked size/hash methods.

* [v3.23.3](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.3):
  * Fix API-mode filename mocking fallback for live Kodi by avoiding Python name-mangling on the internal video helper.

* [v3.23.2](https://github.com/newt-sc/a4kSubtitles%20Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.2):
  * Make API-mode video metadata mocking compatible with live Kodi Player objects.

* [v3.23.1](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.1):
  * Fix overwriting existing subtitles during auto-download.

* [v3.23.0](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.23.0):
  * Fix Podnadpisi download handling.
  * Reduce logs verbosity without debug enabled.

* [v3.22.0](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.22.0):
  * Fix Podnadpisi service returning incorrect language codes.

* [v3.21.5](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.21.5):
  * SubSource: Fix language handling so all regional variants are detected instead of only one.

* [v3.21.4](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.21.4):
  * SubSource: Fix foreign language handling in the new API.
  * Metainfo: Fix IMDb release year to correctly pull the first release date for TV shows.

* [v3.21.3](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.21.3):
  * SubSource: Fix and update API (now requires API key)

* [v3.21.2](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.21.2):
  * SubSource: Fix and update API

* [v3.21.1](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.21.1):
  * Dynamic AI subtitles translation from English to the selected Preferred Language in KODI's settings
    * Requires API Key
    * Currently only OpenAI and NexosAI backends are supported
    * For NexosAI model should be specified by ID, not name
    * Turning AI translation on - disables usage of embedded subtitles
    * Currently only supported when using auto-search or auto-download feature

* [v3.20.0](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.20.0):
  * Auto download/selection improvements (by bbviking)

* [v3.19.1](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.19.1):
  * Parse subtitles version

* [v3.19.0](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.19.0):
  * Lower OpenSubtitles token cache from 7 days to 1 day
  * Fix auto download stopping after first failed subtitle download
  * Fix wrong language set for results when multiple languages are configured (Thanks to @peno64)

* [v3.18.3](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.18.3):
  * Auto Download: Fix selecting incorrect episode in archive file

* [v3.18.2](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.18.2):
  * SubSource: Fix foreign languages

* [v3.18.1](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.18.1):
  * Fix IMDB ID not found

* [v3.18.0](https://github.com/newt-sc/a4kSubtitles Patched/releases/tag/service.subtitles.a4ksubtitles.patched%2Fservice.subtitles.a4ksubtitles.patched-3.18.0):
  * Use the newer InfoTagVideo KODI API (contributed by @kiamvdd)
