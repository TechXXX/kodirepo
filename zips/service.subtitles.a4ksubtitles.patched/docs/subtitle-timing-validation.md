# External subtitle timing validation

This note records the implementation and the local evidence gathered on
2026-11-10. Read it with `README.md` before changing automatic subtitle
selection. The goal is to use embedded English subtitle **start times** to
confirm a better external candidate while playback continues. A weak probe
must leave Kodi's current subtitle in place.

## Runtime path and decision rules

1. `a4kSubtitles/subtitle_attach.py` attaches the selector's chosen external UTF-8
   SRT first, then `a4kSubtitles/background_sync.py` starts a daemon timing
   worker; the thresholds are in `a4kSubtitles/timing_rules.py`. Every attachment is guarded
   against a changed playback URL and selector source.
2. `a4kSubtitles/subtitle_sync.py` reads Matroska `LanguageIETF` when present
   and picks the timing reference by tier (`REFERENCE_TIERS`): every English
   text track; else English image tracks (`S_HDMV/PGS`, `S_VOBSUB`,
   `S_DVBSUB`); else up to three other-language text tracks; else up to three
   other-language image tracks. The first tier with a track of at least 16
   starts wins; if none has that many, the first tier's short samples are
   returned and the caller retains the subtitle as before. The image and
   other-language tiers skip commentary and forced tracks; the English text
   tier is unchanged. A PGS track also indexes the moment each caption is
   cleared; the ordered one-to-one matcher skips those extra starts like any
   other unmatched embedded cue. The log line `Background subtitle sync
   reference` (and `AI source timing reference`) names the tier and tracks as
   `number:language:codec:starts`. The service prefers a normal
   English track when it independently confirms a match with at least 90% of
   the strongest track's ordered pairs and no more than 25 ms extra mean
   residual. SDH can still serve as the reference when normal English is
   inconclusive or materially weaker. SDH caption text is never copied into
   the external SRT; only cue start times are compared.
   It reads the Cue index first. When that index has fewer than 16 subtitle
   starts, it samples 4 MiB ranges at Cue-indexed Cluster positions across
   24 timeline windows. Each range is parsed for **all** Clusters it contains,
   including unindexed Clusters. The remote budget is 300 MiB (just above the
   72-read plan of about 290 MiB), 80 requests, and a 60-second deadline
   (3.23.71; it was 150 MiB and 30 seconds). Sampling stops early once every
   one of the 24 windows was read and at least 30 distinct starts were found
   (`SAMPLE_ENOUGH_STARTS`; logged as `limit: enough`). Sampling starts with
   the timing read, 5 seconds after playback start, so it shares the
   bandwidth with Kodi's initial buffering. The AI source check now uses the same
   budget: it had its own 12-second budget while the translation waited for
   it, and since 3.23.72 it runs beside the translation instead. An in-flight request can finish just after the
   deadline. The parser reads timestamps and block headers, never embedded
   subtitle text, audio, or cue end times.

   Matroska's omitted legacy `Language` element defaults to `eng`, as specified
   in the [Matroska element table](https://www.matroska.org/technical/elements.html).
   The parser applies that default, preserves an explicit non-English value,
   and gives `LanguageIETF` priority regardless of element order. When the
   language is explicitly `und`, a track name beginning `English` or `ENG`
   supplies narrow fallback evidence; a specified non-English language still
   wins over the free-form name. A file whose **only** subtitle track has an
   undefined language (`und`, empty or `unk`; Kodi shows UNK) counts that
   track as English, unless it is forced or commentary.
3. Validation needs at least 16 starts from **one** embedded track and 30
   starts from the external SRT. The ordered matcher pairs starts one to one
   within 400 ms, searches fixed offsets within 30 seconds in 100 ms steps,
   and rejects an ambiguous offset peak. A subtitle change also requires at
   least eight ordered pairs and at most 250 ms mean absolute residual, and
   at least 1.5 times the pairs a random shift gets (the median over every
   offset scanned, logged as `chance_matches`): a subtitle for another video
   still pairs 15-20% of its starts by coincidence on a dense timeline. The
   legacy histogram result is diagnostic only; it cannot change Kodi's
   subtitle.
4. A detected shift below 0.8 seconds is ignored (3.23.84; 1 second in 3.23.82,
   150 ms before that, with extra evidence required up to 399 ms). A small shift is the
   English reference's timing style (CC that lags the dialogue, loosely timed
   web subtitles), not a desync, and a good Dutch subtitle is often timed
   better than the reference. In a week of logs (2026-12-07 to 12-14) 13 of 18
   corrections were 0.2-0.6 s (Elf -0.5 s on an exact-release subtitle,
   Violent Night -0.5 s, Chicago Med and Miss Scarlet episodes); the real
   desyncs were whole seconds (Devs +4.8 s, Friday After Next +8.1 s, The Wire
   -1.3 s, Miss Scarlet -1.5 s). Shifts of a second or more still require the
   strong match in step 3. The 400 ms **pairing window** is separate from this
   retiming decision. The minimum of 16 embedded starts stays: a sampled file
   stops at about 30 starts (`SAMPLE_ENOUGH_STARTS`), so a higher minimum
   would switch off timing checks for every file without a subtitle Cue index.
   Generated filenames use `autosync.minus600ms` for a negative offset (cues
   moved earlier) and `autosync.plus600ms` for a positive offset (cues moved
   later). Kodi's subtitle stream list strips punctuation signs from filenames,
   so the spelled-out direction remains visible after the notification fades.
5. If the initially selected SRT has no strong match, the worker searches
   again and downloads up to three other ranked results with
   `preserve_existing=True`. It compares **all** downloaded alternatives
   before choosing the strongest confirmed result by match count, mean
   residual, then absolute correction. An equal fit needing less correction
   wins. Unconfirmed alternatives are logged as rejected. If none confirms,
   the original remains active. Only the winner is attached and notified.
   These `preserve_existing` downloads do not write the service's suspend
   marker: in 3.23.66 the marker made the poll loop reset the video, and its
   next pass reselected the first Dutch stream (the rejected original) and
   cleared the temp folder, undoing the replacement.
6. **Last resort, per-section timing.** Only when the selected SRT and every
   compared alternative failed step 5, `subtitle_sync.find_section_offsets`
   tries each of them (the selected one first) against each eligible track.
   The subtitle is cut into blocks at pauses of at least 8 s (an ad break or
   scene cut; blocks longer than 150 s are split, blocks under 6 cues join
   their neighbour). A dynamic programme finds the most ordered 400 ms
   matches with at most 1-4 fixed offsets in time order, offsets within
   +/-60 s in 100 ms steps, tolerating 200 ms of wobble inside a section.
   The fewest sections that match at least 65% of the cues and at least 10%
   more cues than the best single shift are taken; one more section is added
   only when it matches at least 8 more cues. Every section must then have at
   least 8 ordered pairs, 55% of its own cues and at most 250 ms mean
   absolute residual. The best candidate by matched share is retimed per
   section into `.autosync.Nsections.srt` and attached, with the notification
   `Subtitle timing corrected per section`. Logs: `Background subtitle
   section fallback confirmed candidate`, `rejected candidate`, `applied`,
   or `found no fit`.
7. **Very last resort, AI translation of a timing-confirmed English
   subtitle.** Only when step 6 found no fit either, the selected language
   is not English, and AI translation is on with an API key
   (`ai_translate.ai_settings`): `ai_source_timing.best_timed_alternative_source`
   searches English, downloads up to three results and keeps the best that
   passes the fixed-offset check of step 3 (retimed when needed); then
   `ai_translate.translate_and_attach_subfile(..., full_file=True)`
   translates it into the selected language with live partial attach and
   stops when playback stops. With no English match the original stays.
   Logs: `Background subtitle AI fallback: no <language> subtitle fits`,
   `AI source timing: confirmed alternative`, `Background subtitle AI
   fallback translating`, `found no English subtitle that fits`, or `skipped:
   AI translation is off or has no API key`.

The original SRT must remain available while alternatives are downloaded.
Fallback files have distinct names so provider releases cannot overwrite the
subtitle Kodi is rendering. A worker that outlives its playback must not
attach its result to the next episode. Changes to the long-running service
module require a Kodi restart; do not restart during active playback.

## What the MKV survey showed

The Cue index is the important distinction in the files measured here. Show
release year alone does not predict whether subtitle cues are indexed.

| Source | Matroska encoder | English subtitle starts in Cue index | Full English starts from local ffprobe |
| --- | --- | ---: | ---: |
| Three Californication season 4 files | `mkv2rls v1.4 (date: 2011 mar 29)` | 0 in each | 432, 456, 461 |
| Storm of the Century S01E01, normal / SDH tracks | `libebml v1.4.2 + libmatroska v1.6.4` | 934 / 1,038 | 934 / 1,038 |
| MobLand S01E01 | `Lavf61.5.101` | 1,122 | Not measured over the remote stream |

The Californication files' CuePoints reference video track 1 only. They
contain complete embedded English subtitles, but the probe has to discover
their starts by bounded Cluster sampling. Storm's CuePoints include every
subtitle packet on tracks 3 and 4, and MobLand's include 1,122 starts on
track 3. Those runs can validate timing from the index in roughly one second.
This small sample supports a **muxing/indexing** explanation for why the
newer files reveal more cues; it does not establish that every newer MKV does.
The local Carrie file was excluded because ffprobe reports repeated EBML
parse errors and only a partial subtitle scan.

## Reproducible playback findings

- **Californication S04E02:** The fully downloaded file
  `b7a3493c-2b16-4992-9e88-fa946a85291e.mp4` has 432 embedded English
  starts. Against all four Dutch SRTs at zero offset, ordered 400 ms matches
  were NoGRP 216, generic 88, IMMERSE 72, and FQM 57. IMMERSE has essentially
  the same start timeline as NoGRP shifted 8.3 seconds early, so retiming it
  also produces 216 matches. NoGRP is best **as downloaded**. The older
  one-Cluster probe found 16 starts in about 30 seconds and could not safely
  distinguish the candidates. Reading every Cluster in each 4 MiB range
  found 49 starts in the live run (88.8 MiB, 31 seconds); the worker rejected
  FQM and generic, confirmed NoGRP and shifted IMMERSE with 21 pairs each,
  and attached NoGRP without retiming. A separate remote diagnostic obtained
  52 starts in 30.3 seconds using 116.8 MiB and reached the same decision.
- **Californication S04E03:** The remote probe found 18 embedded starts with
  51% sampled timeline coverage. The selected SRT, IMMERSE, and generic
  release had no strong match. DVDRip XviD-CLUE had 15 exact ordered matches
  at +1,000 ms and was attached with that correction. This is evidence from
  the sampled portion, not a full-file comparison.
- **Californication S04E04:** Two runs each found 33 embedded starts with 64%
  sampled timeline coverage and applied +1,400 ms to the initially selected
  SRT based on 17 ordered matches. No alternatives were downloaded because
  the selected SRT matched strongly.
- **Storm of the Century S01E01:** Both embedded English tracks were indexed
  (934 normal, 1,038 SDH). The selected Dutch SRT had 556 starts. The best
  result used the SDH track with 260 ordered pairs and detected +300 ms, but
  zero offset still had 249 pairs and a slightly *lower* mean residual
  (193 ms versus 197 ms). The small-shift rule kept the original timing.
  S01E03 likewise had 1,247 indexed starts on its richest English track and
  kept the initially selected SRT.
- **MobLand S01E01:** The index exposed 1,122 English starts in 0.8 seconds.
  The selected Dutch SRT had 805 starts and 625 ordered matches at a detected
  +200 ms. Zero offset still had 544 matches; its mean residual was only
  26 ms worse (188 versus 162 ms). The worker kept the SRT unchanged and did
  not download alternatives.
- **SEAL Team S07E08:** The index exposed 702 normal English starts and 800
  SDH starts. The selected Dutch SRT had 407 starts. The earlier track
  ranking chose SDH with 313 ordered matches at -400 ms, versus 312 matches
  and only 1 ms more mean residual on normal English. Both tracks independently
  confirm the same offset. This prompted the comparable-normal preference
  above; rerunning the matcher selects normal English with 312 matches and
  still applies -400 ms. Four preceding SEAL Team probes found no usable
  embedded English text track and therefore retained their original SRTs.
- **Mad Men S01E05 and three other sampled episodes:** The first S01E05 run
  reported zero embedded tracks because its English SubRip track omitted the
  Matroska `Language` element. ffprobe correctly reported `eng`, but the old
  parser incorrectly used `und`. After the default-language fix, a read-only
  remote re-probe found 18 English starts in 30.9 seconds using 80.8 MiB and
  covering 80% of the indexed timeline. This reaches the minimum evidence
  count, but no subtitle was changed during the diagnostic. S02E11, S04E10,
  and S06E12 exposed no subtitle streams in ffprobe and correctly retained
  their originally selected SRTs.
- **Modern Family S09E06:** The old probe returned no English text track,
  although ffprobe found a SubRip track titled `English [CC]`. Its Matroska
  language is explicitly `und`, and the Cue index contains 602 starts for
  that track. The narrow track-name fallback above now exposes those 602
  starts in about 0.4 seconds. The earlier playback kept its selected SRT;
  no live timing decision with the corrected parser has yet been observed.

- **Ray Donovan S01E01, 2026-11-29:** SHORTBREHD 1080p BluRay season pack
  (4.7 GB). Its Cue index lists 799 video Clusters but only 12 English
  subtitle starts, so the probe samples. Each 4 MiB read of this 1080p video
  holds about 2.5 s and yields about one start. TorBox delivered about
  4-5.6 MB/s to this Mac with 1 to 8 parallel reads, but only 1.8-2.5 MB/s
  while Kodi was buffering the same file. Two live plays under the old
  30-second budget read 14 Clusters (57 MB) and found 12 starts, so the
  REWARD Dutch SRT stayed unchecked. With the 60-second budget the live play
  read 38 Clusters (153 MB, 98% coverage), found 26 starts and applied
  -300 ms from 13 ordered pairs; an offline run without playback stopped
  early at 52 s with 31 starts (17 pairs, same offset).
- **Medium S07E08, 2026-11-29:** TrollHD AMZN WEBRip, one English text track
  (793 starts). Neither Dutch SRT ("Smoke Damage", 600 cues; LOL HDTV, 794)
  beat chance against it: 25% of their starts within 400 ms of an English
  start at zero shift, against 24% at random shifts, with no better single
  shift within +/-5 minutes, no section fit, and no frame-rate factor (all
  about 29%). Short stretches lined up at zero shift, but the fan
  translations split and time lines too differently to confirm. Step 7
  rejected two English DVDRip subtitles and confirmed the FGT WEBRip English
  SRT with 792 ordered pairs at zero offset; the first translated lines were
  attached 18 s after playback start.
- **The King of Queens S08E04, 2026-11-29:** QxR PCOK WEBRip (EDGE2020), one
  English text track with 523 indexed starts. The selector's NORDiC WEB-DL
  Dutch SRT (295 cues) and the only alternative, FoV HDTV (311 cues), both
  failed the fixed-offset check. Per 3-minute window FoV was off by 0 s in
  the cold open, about +1.5 s after the first break and +3.0 s after the
  second; NORDiC jumped between -29 and +25 s with weak matches. The section
  fallback fitted FoV with -100 ms from 6 s (21/23), +1,400 ms from 115 s
  (99/124) and +3,000 ms from 628 s (122/164): 242 of 311 cues against 200
  for the best single shift, in about 0.1 s. It rejected NORDiC, The Mist's
  Dutch SRT laid on this episode, and a random timeline (best paths 50-57%).
  Live, the fitted FoV copy was attached 6.3 s after playback start and kept.
  The numbers are in `tests/fixtures/the_king_of_queens_s08e04_timing.json`.
- **Person of Interest S04E02, 2026-11-29:** The KiNGS 720p WEB-DL has one
  text subtitle track with language `und` (832 starts). The selector's NORDiC
  Dutch SRT had no strong match; of three alternatives "NL Subs SAM TBS"
  confirmed with 283 ordered pairs at -200 ms (below the retime threshold,
  attached as is) and Pahe confirmed more weakly at +2,500 ms. 3.23.66 attached
  SAM TBS and switched back to NORDiC 0.4 s later (see step 5); 3.23.67 kept
  SAM TBS and logged the lone track as `tier=english_text`.
- **The Mist (2007), 2026-11-29:** The CE Blu-ray x264-Grym release has only
  two PGS subtitle tracks (English, Spanish), so the text-only probe reported
  `embedded_tracks=0` and kept a Dutch SRT made for the UHD FraMeSToR remux.
  Its English PGS index held 3,794 starts (show and clear events). Against
  the 1,037 Dutch starts the matcher found -10,500 ms with 866 ordered pairs,
  143 ms mean residual and 346 pairs at zero offset. The FraMeSToR 1080p
  remux carries 22 subtitle tracks: its ten text tracks (Danish, Russian,
  Arabic and others) gave -10,300 to -10,900 ms, nearly all -10,600 ms with
  about 105 ms residual; its English PGS gave -10,500 ms and English SDH PGS
  -10,600 ms, all confirmed. Its Italian PGS tracks gave -9,300 and -9,500 ms
  and its two commentary tracks no unambiguous offset, which is why other
  languages are a last resort and commentary is skipped. Probing either file
  took under 2 seconds from the Cue index. The timing pair is stored as
  numbers only in `tests/fixtures/the_mist_2007_pgs_timing.json`.

The local diagnostic video files are under Fen Light's Kodi userdata
`TV Show Downloads` directory, despite several Matroska files having `.mp4`
names. ffprobe identifies the actual container. The live log is
`~/Library/Logs/kodi.log`. Avoid copying signed playback or subtitle download
URLs from that log into issues or documentation.

## Verification for future changes

Run from this addon directory:

```sh
python3 -m py_compile a4kSubtitles/*.py
python3 -m unittest discover -s tests -v
```

The timing tests include multi-Cluster range parsing, one-to-one matching,
SDH track selection, conservative replacement, and the small-offset cases
above. For a live run, inspect `Background subtitle sync probe complete`,
`Background subtitle sync sampling`, `Background subtitle fallback comparing
candidate`, each confirmed or rejected result, and the final `applied` or
`already aligned` line. Logs distinguish `detected_offset_ms` from
`applied_offset_ms` for fallback replacements. A time-limited probe that finds
few cues or covers only part of the timeline is a limited sample, not proof
that an external subtitle is wrong.

When updating the addon, keep the source, the unpacked copy at
`../zips/service.subtitles.a4ksubtitles.patched`, and the installed copy at
`~/Library/Application Support/Kodi/addons/service.subtitles.a4ksubtitles.patched`
in sync. Do not overwrite unrelated conflicted package files.
- **Tracker S04E07, 2026-12-01:** FLUX AMZN WEB-DL REPACK, two English text
  tracks (607 and 671 indexed starts; probe 1.8 s). A test override gave the
  English source steps of 0 / +1.4 s from 216 s / +3.0 s from 669 s. One
  shift of -3,000 ms matched 471 of 592 cues and passed the fixed-offset
  check, so the per-section step never ran and the first eleven minutes were
  shifted wrongly. Since then a confirmed shift is checked against a
  per-section fit of the same subtitle. The same steps on Tracker S04E06's
  own timing (610 cues): one shift 456, sections 609 at 0 / -1,400 /
  -3,000 ms. That clean pattern also exposed a section-fitter bug: the
  widened plateau (`SECTION_SAME_STEPS`) let the path pick an offset 600 ms
  off, where the final check found no pairs; such a section is now re-centred
  (`_centred_section_offset`) before it is judged. Fits that already worked,
  such as King of Queens S08E04, keep their offsets.
- **Tracker S04E04, 2026-12-01:** with the wrong episode as English source
  (test override), the AI source check rejected it, confirmed CAKES.Hi (30
  pairs) and PSA (28 pairs) and restarted the translation from CAKES.Hi 13
  batches in; the new Dutch was on screen 3.5 s later. A normal subtitle now
  beats a hearing-impaired one when its evidence is nearly as strong.
