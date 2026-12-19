# a4kSubtitles Patched

This directory is the unpacked main-repo source for the patched a4k subtitle
addon shipped to users alongside `plugin.video.fenlight.patched`.

Future agents should read this file before changing subtitle gathering, manual
subtitle UI, or OpenSubtitles translation handling.

## Why This Addon Exists

This patched build keeps subtitle retrieval inside a4k while making it usable
from Fenlight before playback starts.

Current important behavior:

- supports normal Kodi subtitle search and download flows, including repeated
  in-play manual subtitle searches after a manual pick
- exposes API mode so patched Fenlight can gather subtitles once per title/run
- preserves OpenSubtitles translation flags for ranking and notifications
- prefers built-in subtitle streams before downloading an external file
- background timing alignment for a selector-downloaded external SRT when an
  embedded Matroska text-subtitle timeline establishes a high-confidence match
- shows universal `[AI]`, `[MT]`, and OpenSubtitles-backed `[HD]` badges in
  manual subtitle search rows

## Execution Model

There are three main entry patterns:

1. `main.py`
   Standard Kodi subtitle-addon entrypoint. Clears API mode and calls
   `a4kSubtitles.core.main(...)`.
2. `main_service.py`
   Starts the long-running subtitle service loop through
   `a4kSubtitles.service.start(...)`.
3. `a4kSubtitles/api.py`
   Lets other code, especially patched Fenlight, instantiate
   `A4kSubtitlesApi()` and call `search(...)`, `download(...)`, or
   `auto_load_enabled(...)` without driving the normal Kodi UI flow.

## File Map

- `addon.xml`
  Kodi metadata and addon version.
- `main.py`
  Regular plugin entrypoint for search/download actions.
- `main_service.py`
  Service entrypoint for auto-search/auto-download behavior.
- `a4kSubtitles/api.py`
  API-mode bridge used by patched Fenlight. It mocks Kodi/video metadata for
  pre-play subtitle gathering.
- `a4kSubtitles/core.py`
  Central router for plugin actions like `search` and `download`.
- `a4kSubtitles/search.py`
  Provider orchestration, result normalization, caching, filtering, and addon
  side ordering.
- `a4kSubtitles/download.py`
  Subtitle download, archive extraction, and final subtitle-file placement.
- `a4kSubtitles/service.py`
  The background poll loop that reacts to playback. It only decides when to
  act; the work is in the service modules below. `docs/service-structure.md`
  maps them, the state they share and the rules that must not change.
- `a4kSubtitles/service_state.py`
  `PlaybackState` (per-playback state, `reset()`) and `ServiceContext`.
- `a4kSubtitles/subtitle_attach.py`
  One pass per video: switch to an existing preferred-language stream (an
  embedded track wins), then the Fen selector's pick, then a runtime search.
- `a4kSubtitles/selector_handoff.py`
  Reads and validates the Fen Light selector window properties.
- `a4kSubtitles/ai_translate.py`
  AI settings, the `gpt-6-luna` pin, full-file and chunked AI translation,
  and the stop-on-playback-end check.
- `a4kSubtitles/ai_source_timing.py`
  Timing check of the English source before a full-file AI translation.
- `a4kSubtitles/background_sync.py`
  Background timing check and retime/replace of a directly attached subtitle.
- `a4kSubtitles/source_skip.py`
  Asks Fen Light for the next source (`subs.skip_source`) when the only subtitle
  cannot fit a release whose own subtitle tracks are all Russian.
- `a4kSubtitles/manual_sync.py`
  The OSD sync button: the same timing check, at once, for the subtitle on screen.
- `a4kSubtitles/timing_rules.py`
  Thresholds that decide when a timing match is strong enough to act on.
- `a4kSubtitles/runtime_languages.py`
  Language-code helpers for the service.
- `a4kSubtitles/subtitle_sync.py`
  Bounded Matroska cue-start reader and ordered external-SRT timing matcher.
- `a4kSubtitles/services/opensubtitles.py`
  OpenSubtitles auth/search/download request builder and parser. This is where
  translation flags are preserved in result payloads.
- `a4kSubtitles/lib/kodi.py`
  Kodi wrappers, settings access, listitem creation, notifications, and the
  manual-search `[AI]` / `[MT]` / `[HD]` badges.
- `resources/settings.xml`
  User-facing addon settings.
- `CHANGELOG.md`
  Release history only. Read this README first for architecture.
- `docs/subtitle-timing-validation.md`
  Timing validation design, measured MKV evidence, live Kodi results, limits,
  and repeatable verification steps.
- `AGENTS.md`
  Short entry point and safety notes for agents working in this addon.

## Current Patched Behaviors That Matter

### API Mode For Fenlight

`A4kSubtitlesApi` is the reason this addon can support the current autoplay
architecture:

- Fenlight connects once
- subtitle search happens once per title/run
- results are returned as data instead of immediate UI output
- the selector ranks the full source list against the full subtitle list

This is the replacement for the older per-source probing experiment.

### Cross-Addon Contract With Fen Light Patched

Patched Fen uses this addon in two phases.

Before playback, Fen imports `A4kSubtitlesApi` from the installed patched a4k
addon path and calls `search(...)` in API mode. a4k returns subtitle result
dictionaries; Fen's bundled selector ranks those against Fen source
dictionaries. a4k should not know or care which source Fen will eventually
resolve.

During playback, Fen publishes Kodi window properties:

- `subs.player_filename`
- `subs.selector_source_key`
- `subs.selector_payload`
- `subs.selector_playback_url`
- `subs.sidecar_subtitles` (subtitle files that came with the video, downloaded
  by Fen from its torrent or TorBox Cloud folder; see `docs/service-structure.md`)
- `script.trakt.ids`

`a4kSubtitles/selector_handoff.py` reads the selector properties. If the payload still
matches the current patched-Fen playback URL, player filename, or selector
source key, the service can force the exact selector matched subtitle instead
of doing a fresh broad runtime search. If playback has moved to another addon
or a different source, a4k clears the stale selector props and temp subtitle
files instead of attaching the old Fen subtitle. It still checks for an already
available preferred-language Kodi subtitle stream first.

### Two-disc OpenSubtitles movies

For a movie result containing exactly CD1 and CD2, a4k keeps the first file
ID as the selector identity and carries the second in `action_args.cd2_id`.
The downloader joins and renumbers both SRTs before returning a single file
to Kodi. If CD2 starts its clock over, the last cue on CD1 cannot tell us
the length of the disc. In that case the downloader fetches one additional
single-file result for the same movie and language from the original search.
`multicd.py` matches the cue starts of both parts against it and applies the
difference of the two offsets to CD2, keeping CD1 and both parts' text.
Each part needs a unique ordered fit within the two-minute search window,
at least 30 pairs covering 55% of its cues, and mean error at most 200 ms.
An unsuccessful join returns no file so automatic search can try another
release. Logs show `OpenSubtitles joined CD1 and CD2` or `two-CD join skipped`.

### Background subtitle timing alignment

After the service has attached a selector-downloaded external UTF-8 SRT, it
starts a background probe. The subtitle tracks embedded in the video are the
timing reference. `subtitle_sync.py` reads cue starts from every English text
track in a Matroska source; when there is no English text track with enough
starts, it uses English image tracks (Blu-ray PGS, DVD VobSub, DVB), and as
a last resort up to three other-language tracks. The image and other-language
tiers skip commentary and forced tracks. Only timestamps are read, never the
subtitle text or images. The service prefers a normal English
track when its timing evidence is comparably strong; SDH remains usable when
normal English is inconclusive. It honors Matroska's default English language
when a track omits the language element, and can use an explicit "English"
track name when the language is marked unknown; a file's only subtitle track
with an unknown language (Kodi shows UNK) counts as English. It first checks the Cue index; if
that index contains fewer than 16 subtitle starts, it samples Cluster block
headers across the timeline. Remote reads are bounded to 300 MiB, 80
requests, and a roughly 60-second deadline; sampling stops earlier once all 24
timeline windows were read and 30 subtitle starts were found. The probe uses start times only:
it never examines embedded subtitle text, audio, or cue end times.

The service requires at least 16 starts from one embedded track and 30 from
the external SRT. It matches starts in order, one to one, and only changes
Kodi's subtitle after a coherent, strong timing match. A small detected
offset is applied only when it materially improves the fit over zero offset.
If the selected SRT does not match, the service downloads up to three other
ranked candidates without deleting the active SRT, compares all of them,
and applies the strongest confirmed match. Equal timing fits favor the SRT
that needs less correction. Only when none of them fits with one shift, the
last resort is per-section timing: a subtitle made for a TV broadcast whose ad
breaks differ from this video can be off by a different amount after each
break. Sections may only start after a pause of at least 8 seconds, at most
four are used, and they must explain far more lines than any single shift.
If nothing fits that way either and AI translation is set up with a key, the
service searches English subtitles, keeps one whose timing is confirmed
against the embedded track, and translates it with AI (the same full-file
translation as the normal AI path). Otherwise the original stays active.
Playback changes cancel the background worker before it attaches a result.

The detailed thresholds, measured releases, and log interpretation are in
[`docs/subtitle-timing-validation.md`](docs/subtitle-timing-validation.md).

The General setting **Auto-sync external subtitles** is enabled by default for
new installations. Version 3.23.53 also enables it once for existing profiles,
including those that saved the former opt-in default. Users can turn it off
again at any time; later service starts preserve that choice.
When it applies a timing correction or a confirmed alternative, a five-second
on-screen notification shows what changed.
Generated SRT names spell out `autosync.minus600ms` or
`autosync.plus600ms` so Kodi's subtitle list preserves the direction.
### Manual sync (OSD button)

The DutchTech Fuse 3 skins show a SYNC button in the video OSD, left of the
info button, while this addon is enabled. It sets the Home-window property
`a4k.manual_sync`; the service takes it at its next poll (within a second) and
runs the background sync above at once on the subtitle a4k attached last
(including a pick from Kodi's subtitle search, which is never synced
automatically), regardless of the auto-sync setting and of earlier checks.
When the screen shows an earlier `.autosync.` copy, the check starts again from
its original, and puts the original back if that fits as it is. A subtitle a4k
picked itself may still be replaced by a confirmed alternative in its language;
a subtitle picked by hand is only shifted (fixed offset or per section).
The button makes any confirmed shift from 200 ms up
(`timing_rules.MANUAL_MIN_RETIME_MS`); automatic sync keeps its 0.8-second
minimum (`timing_rules.MIN_RETIME_MS`), because a smaller offset is usually the English reference's timing
style. A wrong small shift is easy to undo: the original stays in Kodi's
subtitle list. The video's timing is read once per video
(`background_sync.embedded_timing`): a press after automatic sync reuses that
read and answers within a second or so, and a press while it is still running
waits for it instead of reading the video a second time.
Every outcome gets a notification: `Subtitle timing corrected: +N ms`,
`Subtitle is already in sync`, `No reliable timing match found; subtitle
unchanged`, or why it cannot sync (subtitles off, the video's own track on
screen, a running AI translation, no embedded timing). Logs start with
`Manual subtitle sync` (or `Manual subtitle fallback`). Every a4k attach writes the file and video to the
`a4k.active_subtitle` property for this.

`tests/fixtures/californication_s04e05_timing.json` is a derived numeric
regression fixture for the observed `+1000 ms` case; the media and subtitle
text remain local manual-test assets.

Keep this property contract stable. If the payload shape changes, update Fen's
`resources/lib/fenlightsubs/integration.py`, Fen's `modules/player.py`, and
this service loop together.

### Translation-Aware Results

OpenSubtitles rows can carry:

- `ai_translated`
- `machine_translated`

Those flags matter in three places:

- selector policy demotion
- translated-subtitle notifications on actual use
- manual-search row badges

### Manual Search UI

Manual search rows are created in `a4kSubtitles/lib/kodi.py`.

Important current behavior:

- translated rows prepend colored `[AI]` or `[MT]`
- OpenSubtitles `hd` rows also prepend `[HD]`
- the badges live in `label2`, so they work on any Kodi skin
- a4k also sets row properties, but skins only render extra visuals if they
  already have slots for them

### Manual Download Return Path

Manual download still attaches the persisted subtitle file directly so Kodi
shows the chosen release name, but it now also returns the selected file
through Kodi's normal subtitle-service result path.

That extra handoff matters for repeated in-play manual subtitle searches:

- the first manual pick should not poison the next subtitle-search open
- later subtitle-search opens should still reach `action=search` and rebuild
  the subtitle list instead of silently refusing to show it

### Built-In Subtitle Preference

`a4kSubtitles/subtitle_attach.py` first tries to switch to an already available
preferred-language subtitle stream in the player.

Only if no suitable built-in subtitle stream is found does the service continue
into external subtitle download or subtitle search UI. It waits at most 5
seconds after the video starts for an embedded preferred-language track, and
stops waiting as soon as Kodi lists the video's own tracks (embedded subtitles
or audio), except for TS/M2TS files. The embedded timing reads for subtitle
sync still start 5 seconds after playback start, so they do not slow the
start of the video.

AI subtitle translation is intentionally later than all preferred-language
paths. Enabling `general.use_ai` must not switch pre-play or runtime subtitle
searches to English. The service may only use AI translation when patched
Fenlight has already failed to pair a preferred-language subtitle, found a
source-matched English OpenSubtitles result during its final pre-play fallback,
and handed that exact external subtitle to a4k. a4k downloads the complete SRT,
translates the complete file, and then attaches the translated file.

For a full-file AI fallback, translation starts near the current play position.
After each batch, it chooses the next untranslated batch near Kodi's current
position, so seeking or resuming elsewhere moves that area to the front. The
live Dutch subtitle file refreshes after a seek while the remaining batches
continue in the background. When a response has wrong cue numbers, a4k uses
unique echoed source text to restore numbers and timing. Unresolved batches
are retried once; remaining gaps are logged while translation continues, and
the completion log reports how many batches fully translated. Timeouts,
dropped connections, server errors and rate limits are retried with backoff; a
batch that still cannot reach the provider is skipped and retried once later,
and translation stops only after five unreachable batches in a row. Logs carry
cue numbers and match facts only, never subtitle text.
Before every batch a4k checks whether playback stopped (with a 5-second grace
for stream reopens), a different video started, or Kodi is exiting; if so the
translation stops, keeps what is done, and the service loop moves on, so no API
calls are spent on a movie nobody is watching. Pausing does not stop it.
When AI translation is on and has a key, automatic (API-mode) searches drop
results flagged `ai_translated` or `machine_translated`, such as OpenSubtitles'
`os-auto` uploads, so they cannot win the preferred-language search and block
the English source and a4k's own translation (`search.skip_translated` in the
log). Manual searches, and a4k's runtime search during playback (which never
AI-translates), still keep them; the runtime search passes `keep_translated`.

A full-file AI translation starts at once, and a4k checks the English source against the
embedded English cue timings of the playing video (the full probe of the
Matroska Cue index, up to 60 seconds of sampling for a thin index, the same
reader and budget as background subtitle sync). An aligned
source is kept; a confirmed fixed offset, or a per-section fit of the source itself
(broadcast ad breaks), retimes the translated cues without translating again; a source
that does not match is replaced by the best-timed of up to three other English
subtitles (fitted per section when nothing fits with one shift), and the translation
restarts from it. When the video gives too little timing
evidence, or nothing matches, the translation is left as it is. The check runs in
the background after the first translated cues are on screen: a fixed offset shifts the
translated cues, and a better-timed source restarts the translation from it.
Translated cues keep the source timing, so this is where the Dutch timing is
decided. Log lines start with `AI source timing`.

When no downloaded subtitle fits the video, a4k translates the video's own
English text subtitle track (`a4kSubtitles/embedded_text.py`). That happens in
three places: the English source check finds no matching English subtitle (the
running translation stops and the own track takes over); background sync finds
no Dutch subtitle and no timing-confirmed English subtitle that fits; or no
Dutch and no selector English subtitle was found at all. The Matroska Cue index
must list every line of that track with its position in the Cluster (mkvmerge
and FFmpeg write such an index); each line is then one small range read.

A remote line read is a seek in the video file (about 0.5 s on the TorBox CDN),
and reading a whole track in a burst got the MacBook refused by the CDN. So
`a4kSubtitles/embedded_translate.py` reads only the lines from just behind to
four minutes ahead of the playhead, over at most two connections and four
requests a second, translates each new run of lines (10 at first, then 40) and
refreshes one live file, `embedded <video>.translated.live.nld.srt`. Its chunk
files are kept in `embedded_work/` in the profile folder, because a4k clears
`temp/` the moment playback stops. Lines are
timed to this exact file, so there is no source check. Image tracks (PGS,
VobSub) and files whose index leaves the subtitle lines out (for example the
mkv2rls Californication releases) keep the downloaded subtitle. No binary such
as ffmpeg is used, because Android devices have none. Log lines start with
`Embedded English`. `EMBEDDED_ENGLISH_SOURCE` in `embedded_translate.py` turns
it off.

Fresh installs ship with AI subtitle translation off. The API key field remains
editable while AI is off, and the service disables any stale saved
`general.use_ai=true` value when no API key is configured.

The OpenAI translation model is pinned to `gpt-6-luna` in three places that
must agree: `OPENAI_TRANSLATION_MODEL` in `a4kSubtitles/ai_translate.py`,
`FORCED_OPENAI_MODEL` in `gptsubtrans/__init__.py`, and `FORCED_OPENAI_MODEL` in
`PySubtitle/Providers/Provider_OpenAI.py`. A saved `general.ai_model` value is
rewritten to the pin before translating. In a full-movie comparison on the same
English file, `gpt-6-luna` translated all 3,387 cues with no gaps and more
natural Dutch, where `gpt-4.1-mini-2025-04-14` left one cue blank. GPT-5 and
later models run through the reasoning client with `reasoning_effort=low`; they
reject a custom temperature, so `MinimalOpenAIClient` only sends `temperature`
when a caller passes one. Their wording varies between runs.

The bundled GPT subtitle translator is kept compatible with Kodi Windows
builds that still run Python `3.8.15`; modern translator annotations are
postponed so the import succeeds before the fallback calls OpenAI.

Before applying that English AI fallback, a4k force-checks Kodi one more time
for an existing preferred-language stream. If Kodi reports embedded Dutch, that
stream wins and the English AI fallback is skipped.

Full-file AI fallback is resume-aware. The translator starts at Kodi's current
playback timestamp, refreshes one stable live SRT every roughly five minutes of
translated coverage, then overwrites that same live file with the complete
translation when finished. Translated filenames use the target language suffix,
for example `.translated.live.nld.srt`, so Kodi labels the external stream as
Dutch rather than English. When the translated fallback is attached, a4k shows
a notification naming the model, for example `GPT-6 Luna Translated`
(`GPT-6 Luna live vertaald` in Dutch).

The old slow extraction of a whole remote embedded subtitle track is
intentionally not a runtime fallback anymore; the video's own English track is
only read line by line around the playhead (`embedded_translate.py`, above),
and only when no downloaded subtitle fits.

That behavior must stay aligned with patched Fenlight's goal:

- built-in subtitles should beat external download when the stream already has
  the preferred language
- English subtitles should only be searched after the preferred-language
  selector pass fails, and only as an OpenSubtitles-backed AI translation
  fallback

## Future-Agent Guard Rails

- Do not move playback logic into this addon.
- Do not reintroduce per-source subtitle probing for Fenlight autoplay.
- Keep translation flags intact all the way from provider parsing to UI and
  selector consumers.
- Prefer skin-agnostic text markers for universal subtitle-row UI changes.
- If ranking behavior changes, fix selector policy in the selector package
  first, not by adding ad hoc sort rules here unless addon-side ordering truly
  needs it.
- Keep timing-based replacement conservative: retain the active subtitle when
  the embedded sample or fixed-offset evidence is inconclusive, and compare
  every downloaded fallback before choosing one.
