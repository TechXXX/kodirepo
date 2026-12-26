# Fen Light Patched Agent Notes

Last reviewed: 2026-07-25 against `plugin.video.fenlight.patched` `2.0.95`.

This is the production-facing patched Fen Light addon in `kodirepo`. Future
agents should read this before changing scraping, playback, subtitle pairing,
TMDb Helper player handoff, or Trakt/resume behavior.

For cross-addon handover notes covering POV, Umbrella, FenLight AM, IntroDB,
TheIntroDB, TMDb Helper, Trakt boundaries, and known no-source edge cases, read
`../AGENT_HANDOVER.md`.

## What Fen Owns

Fen Light Patched is the owner of:

- source scraping and cached source result handling
- metadata lookup through Fen's TMDb/metacache layer
- autoplay/source-select ordering
- pre-play subtitle-aware retry-pool promotion
- resolver handoff to Kodi playback
- Fen's own watched/progress/bookmark updates
- Trakt watched/progress cache population and one-time cache repair migrations
- playback window properties consumed by skins, a4k, and other addons

Fen does not own:

- detailed subtitle scoring policy, which lives in `resources/lib/fenlightsubs`
- runtime subtitle download/attachment, which lives in
  `service.subtitles.a4ksubtitles.patched`
- TMDb Helper widget/list construction or Trakt list UI
- external player addon authorization

## Main Playback Flow

The foreground playback path is:

1. `resources/lib/fenlight.py`
2. `resources/lib/modules/router.py`
3. `Sources().playback_prep(params)` for `mode=playback.media`
4. `Sources.get_meta()`
5. `Sources.determine_scrapers_status()`
6. `Sources.get_sources()`
7. source collection from internal, folder, and external providers
8. `Sources.process_results(results)`
9. optional `Sources.sort_subtitle_ready_autoplay(results)`
10. `Sources.play_source(...)` / `Sources.play_file(...)`
11. `FenLightPlayer().run(url, sources_obj)`
12. Kodi playback and Fen watched/bookmark monitoring

Important files:

- `resources/lib/modules/sources.py`
  Scrape orchestration, filters, subtitle-aware autoplay promotion, source
  selection, resolve retry ordering.
- `resources/lib/modules/player.py`
  Kodi listitem creation, resume setup, playback properties, watch/bookmark
  updates, next-episode state.
- `resources/lib/modules/metadata.py`
  TMDb metadata fetches and `blank_entry` metacache behavior.
- `resources/lib/caches/meta_cache.py`
  Persistent and window-property metadata cache.
- `resources/lib/scrapers/external.py`
  Wrapper for external torrent provider modules such as CocoScrapers-style
  providers.
- `resources/lib/fenlightsubs/`
  Bundled source/subtitle selector policy and Fen/a4k adapter.

## Source Systems

Internal scrapers are enabled through Fen settings and include:

- `easynews`
- `rd_cloud`
- `pm_cloud`
- `ad_cloud`
- `oc_cloud`
- `tb_cloud`
- local `folders`

External scraper support is generic. `settings.external_scraper_info()` reads
`fenlight.external_scraper.module`; `sources.py` then appends
`special://home/addons/<module>/lib` to `sys.path` and imports
`<module-name>.sources_<module-name>`. Current-style providers come from
`total_providers['torrents']`; older modules can still fall back through
`legacy_external_sources()`.

Do not invent sources in Fen. If there are no provider results, keep the empty
result honest and debug metadata, provider settings, debrid auth, cache state,
or external module behavior.

### DutchTech Family (2.0.182)

2.0.184: the section and its dialogs are in Dutch and name Bas (Familie van Bas,
Apparaat koppelen, Nu instellingen ophalen).

2.0.185: the update notice is a plain "Instellingen bijgewerkt", with no name and nothing about
remote control (familyctl shows it by default, `--quiet` hides it).

2.0.186: widget rows (`skin_widget` actions, `apis/family_widgets.py`). Only
`skinvariables-shortcut-<menu>widgets.json` of the active Skin Variables skin is touched
(menu = home, search or a hub window 11xx); paths must be library or add-on listings; each
change keeps a backup in `addon_data/plugin.video.fenlight.patched/family_backups/` (30 per
menu, `undo` steps back); changes wait until nothing plays, then Skin Variables rebuilds.
Tests: `tests/test_fenlight_family_widgets.py`.

2.0.187: Scrape Usenet (2.0.180) was missing from `CATALOG` in `modules/context_menu_layout.py`, so the
editor never listed it and a saved order sorted it last. It now sits after Select Source. Menu items
missing from the catalog keep their spot after the item they followed instead of sinking to the bottom.
`tests/test_fenlight_context_menu_layout.py` fails if a movie, show, season or episode menu item is not
in the catalog: add new context menu items there.

2.0.188: the owner can approve or reject a pairing code without Claude: `familyctl pending|approve|reject CODE`
(see Approving a code below). A rejected code makes Link This Device say "Bas heeft dit koppelverzoek afgewezen".

2.0.193: `kodi:lookandfeel.skin=SKIN` waits until nothing plays, refuses a skin that is missing or
disabled (Kodi would load Estuary), and presses Yes on Kodi's "keep this change?" (window 10100,
button 11), which otherwise reverts after 10 s. Mum's Shield sat on Estuary from 2026-11-17 to -12-19
after a skin auto-update; `familyctl send NAME kodi:lookandfeel.skin=skin.dutchtech.fuse.3` fixes that.

2.0.196: when the subtitle retry pool finds no Dutch match and the English OpenSubtitles fallback matches no
source, `Sources._prefer_mkv_for_ai_translation` sorts MKV sources first, unknown containers next and
MP4/AVI/other last (stable), but only with a4k AI translation configured and a non-English target. AI
translation then needs English text from the video: a4kSubtitles reads embedded tracks only from Matroska, and
MKV rips tend to ship an English .srt. The Langoliers S01E02 had played a subtitle-less HDTV .mp4 over a
CKlicious .mkv. Test: `tests/test_fenlight_mkv_ai_preference.py`.

2.0.198: family `builtin` commands may also run `Skin.SetBool(NAME[,true|false])` and `Skin.Reset(NAME)`
(`BUILTINS` in `apis/family_api.py`): skin switches such as `Labels.Autoscroll` live in the skin's own
settings, which `addon:` cannot change. Names are `[A-Za-z0-9._-]` and the value only true/false, so no
Kodi condition or second command can ride along.

2.0.197: renamed to Bas Light for everything people read: `addon.xml` name, notifications, dialogs, settings
window (`settings_manager.xml`), `settings.xml`, tips (104 renamed to "Updating Bas Light"), news and changelog.
Kept on purpose: the addon ID `plugin.video.fenlight.patched` (updates, widgets, shortcuts, family devices),
`logger('Fen Light Patched', ...)` tags and `###Fen Light Patched###` (the log uploader's excerpt matches
"fen light"; `usenet/fen.py` `HEADING` is only a log tag), user agents sent to debrid, Newznab and IntroDB,
`fenlight.*` setting keys and code names. `sync_settings` rewrites a stored `watched_indicators_name` of
"Fen Light Patched" to "Bas Light". Helpers renamed with it: Quick Rescrape 0.0.7, widget importer 0.1.32,
TMDb Helper Patched 6.15.2.20 (player names), famYT 0.9.29. Test: `tests/test_fenlight_rename_bas_light.py`.

2.0.195: `Movies.worker()` read `self.build_started`, which only `fetch_list()` set (since 2.0.160's build timing
log). `build_trakt_list` and `random_lists` call `worker()` directly, so every Trakt list with films raised
AttributeError in its thread and came up empty. `__init__` now sets it. Test: `tests/test_fenlight_movies_worker.py`.

2.0.194: Binge Mode (`introdb.binge_mode`, default off). When on, `Player.introdb_maybe_show_skip` seeks past
TheIntroDB intro and recap segments itself instead of opening `intro_skip.xml`, also when the skip-button
settings are off, and shows "Intro overgeslagen" / "Samenvatting overgeslagen". Each segment is skipped once
per play, so seeking back into it plays it. The context menu toggle (`settings_manager.toggle_binge_mode`,
show, season and episode menus, after Options) has a fixed label because widget menus can be cached; the
toast says the new state. Tests: `tests/test_fenlight_binge_mode.py`.

2.0.183: the not-linked Link This Device row used `!( ... )`; Kodi groups conditions with
`[ ]` only and read it as false, so the row never showed. `SettingsWindowTest` in
`tests/test_fenlight_family.py` rejects round-bracket grouping in the settings window.

`apis/family_api.py`, Accounts > DutchTech Family. Server side: the NZB proxy on the
owner's VPS (`/family/...`); the owner's tools are outside this repo.

- **Pairing.** Link This Device makes a random token on the device and sends only its
  sha256 and the device name to `/family/pair/request`; the screen shows a 6-digit code
  (text only, no QR code). Fen then saves the proxy URL and token as its Newznab
  indexer (`nzb.newznab.*`) and as `family.token`. Nothing is sent before the user
  chooses Link This Device.
- **Approving a code (owner).** In a terminal on the owner's Mac, no Claude needed:
  `familyctl pending` (code, device, platform, IP, age), `familyctl approve 123 456 [NAME]`,
  or `familyctl reject 123 456` for a box that is not expected. familyctl runs
  `nzbp pending|approve|reject` on the VPS over the owner's SSH key, so there is no web
  endpoint to approve through and no secret in any URL; it passes on only six digits and a
  plain name. Codes expire after 10 minutes. `/family/pair/status` answers `rejected` for a
  rejected request: the dialog closes, nothing is saved, the request cannot be approved or
  asked again, and Fen says "Bas heeft dit koppelverzoek afgewezen" (older Fen closes the
  dialog without a message). `LinkDeviceTest` in `tests/test_fenlight_family.py`; the
  server and familyctl side are tested in the NZB proxy's own tests (outside this repo).
- **Remote settings.** `service.FamilyCheckIn` calls `check_in()` a minute after start
  and every three hours on a linked device, never while something plays (retry after ten
  minutes); unlinked devices never call out. `open_command()` accepts a command only with
  a valid Ed25519 signature (`modules/ed25519.py`, pure Python) against
  `FAMILY_PUBLIC_KEY`, whose private key is on the owner's Mac and never on the server;
  with `target` equal to sha256 of this device's token; unexpired; not run before
  (`family_done.json`). Actions: Fen, Kodi (JSON-RPC) and add-on settings, enabling add-ons,
  the builtins in `BUILTINS` (RestartApp and ReloadSkin wait for playback to stop), log
  upload, a message. Every result is reported back. `tests/test_fenlight_family.py`.

### Usenet (2.0.181)

Released in 2.0.181 (`usenet.RELEASED = True`): the Newznab indexer search
(`apis/newznab_api.py`, NZBGeek by default) and direct NNTP streaming from the
TorBox news server (the engine in `resources/lib/usenet/`, from luc_kodi 2.0.49 by
apoyotech, GPL-3.0, `LICENSE.txt` there). Still never part of a normal scrape:

- **Where the indexer runs.** Only in Scrape Usenet and in the Usenet retry
  (`settings.usenet_scrapers()` adds `tb_cloud` when `newznab_usenet_available()`).
- **Order per play.** `Sources._usenet_passes`: TorBox's cached copy of every indexer
  release first (`resolve_usenet_cached`, `add_only_if_cached`, the NZB uploaded as a
  file), then direct streaming of the same releases (`resolve_usenet_direct`). A
  release picked by hand gets the same two steps. At most three indexer releases per
  play (`_cap_newznab_attempts`); the NZBs are reused from disk for the second pass.
- **The key stays on the device.** `TorBoxAPI._carries_indexer_key` refuses any
  TorBox request with `apikey=` in it, whatever the route; source rows carry the
  indexer guid, never the keyed link; `kodi_utils.logger` masks `apikey=` values.
  Account errors (100-102, 106) pause every indexer request for a day.
- **Proxies.** An indexer URL with a path (`https://host/nzbgeek`) is labelled by the
  path (`NewznabAPI.indexer_name`), for a Newznab proxy that keeps one key on one IP.
- **Resolve window.** `Sources._source_kind` names each attempt: TORBOX CACHED,
  TORBOX USENET CACHED, TORBOX USENET DIRECT, EASYNEWS, TORBOX CLOUD.

`tests/test_newznab_safety.py` and `tests/test_fenlight_usenet_retry.py` cover the
guards, the order, the labels and the retry.

### Usenet (2.0.180)

Usenet is the last resort, never part of a normal scrape, and only Easynews plays
in this release:

- **Easynews kept for Usenet.** `easynews.usenet_only` ("Only For Scrape Usenet
  And Usenet Retry") removes Easynews from `settings.active_internal_scrapers()`;
  `settings.usenet_scrapers()` gives it to the two Usenet paths below.
- **Usenet retry.** `Sources._usenet_retry` runs once per playback, under
  `results.auto_tb_usenet_search` (Off/Auto/Prompt, label "Retry With Usenet When
  Nothing Plays"): from `_process_post_results` when a scrape found nothing, and
  from `play_file` when every source was tried and none played
  (`_retry_usenet_after_failed_playback`; not after a cancel, not from Scrape
  Usenet, and after a prescrape only once the full scrape failed too). Easynews
  that already took part in the scrape is not searched again. The 2.0.179 retry
  through TorBox Usenet Search (AIOStreams) is gone; TorBox no longer answers it.
- **Scrape Usenet.** Context menu and Playback Options, `usenet_only=true`:
  only `settings.usenet_scrapers()`, always a source list, never autoplay.

Built but unreleased, behind `usenet.RELEASED = False` (`resources/lib/usenet/__init__.py`):
direct NNTP streaming from the TorBox news server (the engine in
`resources/lib/usenet/`, from luc_kodi 2.0.49 by apoyotech, GPL-3.0,
`LICENSE.txt` there) and the Newznab indexer search (`apis/newznab_api.py`,
NZBGeek). Their settings rows are hidden, they stay off whatever was saved, and
the local stream server does not start. NZBGeek flagged the owner's account on
2026-12-15 while they were tested: Fen grabbed about 57 NZBs for one episode in
minutes, kept going after error 106, and handed TorBox the API-keyed NZB links,
so TorBox's servers used the key from seven more IPs. Fixed before release and
guarded by `tests/test_newznab_safety.py`: TorBox gets the NZB file, never the
keyed link; at most three indexer releases per play; account errors pause every
indexer request for a day, also across a restart. `tests/test_fenlight_usenet_retry.py`
covers the release gate and the retry.

## a4k Subtitle Contract

Fen uses patched a4k in two separate ways.

Pre-play autoplay ranking:

- `sources.py` imports `A4kSubtitlesApi` from
  `special://home/addons/service.subtitles.a4ksubtitles.patched`.
- Fen gathers configured-language subtitles once per title/run.
- `resources/lib/fenlightsubs/integration.py` ranks the full source list
  against the full subtitle result list.
- a4k subtitle rows can carry two different release-looking fields:
  `action_args.release_name` is the provider release identity, while
  `action_args.filename` can be a shorter display/stem. Fen's adapter must
  prefer `action_args.release_name` for selector scoring so exact release
  matches can score `100` before falling back to filename/name/comment text.
- The best subtitle-backed sources, up to
  `subtitle_fallback_candidate_limit = 10`, are promoted ahead of the raw
  source order.
- If no preferred-language subtitle matches and a4k AI translation is
  configured, Fen performs one final English OpenSubtitles-only fallback and
  marks those matched subtitles as requiring AI translation.

Runtime handoff:

- `player.py` sets `subs.player_filename`.
- `player.py` sets `subs.selector_source_key`.
- `player.py` sets `subs.selector_payload` when the selected source has a
  selector-matched subtitle.
- `player.py` sets `subs.sidecar_subtitles` (JSON: `playback_url` and a list of
  `path`, `language`, `name`, `origin`) when the played video came with Dutch or
  English subtitle files: those of its TorBox torrent (`torbox_api.resolve_magnet`
  asks for their links, picked by `modules/torrent_subtitles.py`, before the
  temporary transfer is deleted; `sources._prepare_torrent_subtitles` downloads
  them to `addon_data/.../torrent_subtitles`, with a regional tag such as `.pt-BR` cut to
  `.pt` by `torrent_subtitles.kodi_language_name` (Kodi reads only the last part of the
  name, so it listed `.pt-BR.srt` as Breton), and reads their language with
  `subtitle_language.detect_srt_language`) or of its TorBox Cloud folder. Kodi
  also gets them as listitem subtitles.
- a4k sets `subs.skip_source` (JSON with `playback_url`) when the only Dutch subtitle
  cannot fit a release whose own subtitle tracks are all Russian.
  `Player.check_subtitle_source_skip` reads it during the first 120 s of a source: when
  another source is left (`Sources.sources_left`, at most two skips per play) it reopens the
  resolve window, stops, and `Sources.play_file` goes on to the next source at the point
  playback had reached. Each source clears the property when it starts. The IntroDB
  skip intro/recap button (`windows/intro_skip.py`) holds up that loop while it is shown,
  so it closes itself as soon as the property is set.
- a4k's service loop reads those properties and may attach the exact matched
  subtitle, after first preferring an embedded preferred-language subtitle
  stream already present in Kodi. A Dutch sidecar is attached before the
  selector pick; an English one is AI-translated when the runtime Dutch search
  finds nothing.

Source list names: Torrentio names some torrents by the film alone (YTS:
`Hansel & Gretel's Halloween (2026) [1080p] [WEBRip] [5.1]`); the release group
is only in the file name it reports. `utils.source_display_name` adds
`  |  FILE: <file name>` to the shown name when that file name has words the
name lacks. Tracker tags (`[EZTVx.to]`, `[TGx]`, a bracketed site name) are left
out first: they say nothing about the release. Only the list and the resolve dialog use it; `display_name`, which
the subtitle matcher reads, is unchanged.

Selector policy belongs in `resources/lib/fenlightsubs/subtitle_selector.py`.
Fen should wire data into the selector; it should not grow ad hoc title or
subtitle scoring patches in `sources.py` unless the change is strictly about
Fen-specific orchestration.

## TMDb Helper Contract

TMDb Helper's bundled Fen player JSONs are launchers:

- `plugin.video.themoviedb.helper.patched/resources/players/fenlight.patched.auto.json`
- `plugin.video.themoviedb.helper.patched/resources/players/fenlight.patched.select.json`

Both use `is_resolvable=false` and call:

- `plugin://plugin.video.fenlight.patched/?mode=playback.media...&autoplay=true`
- `plugin://plugin.video.fenlight.patched/?mode=playback.media...&autoplay=false`

That means TMDb Helper passes `tmdb_id`, season/episode, title/year hints, and
the autoplay flag into Fen. Fen then owns scraping, resolving, playback,
watched/progress updates, and subtitle-aware retry ordering.

Do not assume TMDb Helper Trakt auth authorizes Fen, POV, Umbrella, Magneto, or
any other player addon. TMDb Helper's Trakt auth is useful for TMDb Helper
lists, indicators, progress metadata, player placeholders, and scrobbling when
its playback monitor has enough Kodi metadata, but each launched player still
owns its own source resolution and local resume behavior.

### Trakt TV Watched Endpoint Change

Trakt's 2026 watched endpoint change removed season/episode progress from the
default/full watched show response. Fen must request
`sync/watched/shows?extended=progress` when rebuilding TV watched indicators,
and must tolerate watched show items without `seasons`.

The 2026-07-05 repair also handles already-bad local caches. If
`trakt_sync_activities()` reports no new Trakt activity but the local watched
table has no `episode` rows, Fen runs `trakt_indicators_tv()` once and stores
the marker `trakt_tv_watched_progress_repair_20260704` in Fen's Trakt cache.
Keep this fix in Fen, not in the skin: movie checkmarks can work while episode
checkmarks and TV remaining-count widgets fail because the episode watched
cache is empty.

If a TMDb Helper player JSON changes in the repo, also check the installed
userdata copies. Kodi may use the user profile copy instead of the bundled
repo copy.

## Live Kodi Paths On This Mac

Useful local paths for debugging this machine:

- Kodi log:
  `/Users/kalter/Library/Logs/kodi.log`
- Previous Kodi log after restart:
  `/Users/kalter/Library/Logs/kodi.old.log`
- Installed Fen addon:
  `/Users/kalter/Library/Application Support/Kodi/addons/plugin.video.fenlight.patched`
- Fen userdata:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight.patched`
- Fen metadata cache:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight.patched/databases/metacache.db`
- Fen external/source cache:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight.patched/databases/external.db`
- Fen settings DB:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight.patched/databases/settings.db`
- Installed TMDb Helper players:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.themoviedb.helper.patched/players`

Selector shadow snapshots are intentionally odd:

- enable marker:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight.patched/enable_selector_shadow`
- snapshot directory:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight/subtitle_selector_shadow`

The snapshot directory still uses the unpatched `plugin.video.fenlight` profile
name. Do not "fix" that path casually; existing debug tooling may depend on it.
Look there for `sources_<timestamp>.json`, `subtitles_<timestamp>.json`,
`latest_sources*.json`, and `trace_*.json` when reconstructing a
subtitle-aware autoplay run.

The repo checkout and the installed Kodi addon are separate copies on this Mac.
When patching live Kodi for immediate testing, also apply the same change to the
repo or it will be lost on the next install/sync.

Patched a4k runtime subtitle output is separate:

- a4k downloaded subtitle temp files:
  `/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/service.subtitles.a4ksubtitles.patched/temp`

For a completed playback, the decisive lines are usually in `kodi.log` under:

- `Subtitle retry pool gathered subtitles once`
- `Subtitle retry pool promoted ... source(s)`
- `Using selector-matched runtime subtitle`
- `Setting subtitles:`

## Known Edge Cases

### Trakt Token Renewal

Trakt hands out a new refresh token with every renewal and retires the old one
at once. The 90-day login runs out while Kodi is busy (service Trakt sync,
widgets, prefetch, each plugin call in its own Python process), so several
callers want to renew at the same moment. Before 2.0.179 they all did: one won,
the rest sent the retired refresh token, got `400 Bad Request` from
`auth.trakt.tv/oauth/token`, and Fen showed the Authorize Trakt prompt although
a fresh login had just been saved (MacBook, 2026-12-15 14:57).

`apis/trakt_api.py` `trakt_refresh_token` now renews once: a thread lock inside
one process plus the `fenlight.trakt.refresh_lock` Window(10000) property across
processes (stale after 45 s). After the lock it re-reads token, refresh token
and expiry from the settings database, not the window-property copy, and skips
the renewal when another caller already renewed. A refused renewal still counts
when the stored refresh token changed meanwhile. A genuinely dead login still
prompts. Tests: `tests/test_trakt_token_refresh.py`.

### a4k Nested Release Names

Captured `Mean Girls` debugging on 2026-07-25 showed why Fen must rank on
a4k's nested `action_args.release_name`, not only the top-level/display
subtitle name.

Example source:

- `Mean.Girls.2004.1080p.BluRay.x265-RARBG`

The matching a4k subtitle row exposed:

- display/filename stem: `Mean.Girls.2004.1080p.BluRay`
- provider release identity:
  `action_args.release_name = Mean.Girls.2004.1080p.BluRay.x265-RARBG`

If Fen scores only the shorter display stem, the result is a weaker
title/source-quality overlap and can lose to a generic `Mean Girls (2004)`
containment match. With `action_args.release_name` as the direct release
identity, the source/subtitle pair is an `exact_normalized_match` and should
rank ahead of generic title/year subtitles.

### The Terror: Devil In Silver

TMDb has a standalone 2026 entry:

- TMDb `323903`
- title `The Terror: Devil in Silver`

Scene/source ecosystems may name this as the parent anthology instead:

- parent title `The Terror`
- parent TMDb `75191`
- IMDb `tt2708480`
- season `3`

For the standalone TMDb `323903` route, Fen may honestly find zero sources
because providers index the parent-anthology route. This is an unfortunate
metadata/source-ecosystem edge case, not a reason to add title-specific code.
Do not add special handling for this title.

### Dutton Ranch Blank Metacache

Live debugging found a generic transient metadata problem for TMDb `299167`
(`Dutton Ranch`). Fen had cached a `blank_entry` row with placeholder IDs even
though a direct TMDb API fetch returned valid data.

Relevant code:

- `modules/metadata.py` creates 24-hour `blank_entry` rows.
- `caches/meta_cache.py` stores and clears those rows in both SQLite and Kodi
  window properties.
- `indexers/seasons.py` and source prep can fail before providers are reached
  when show metadata is blank or incomplete.

Safe future fix direction: cache `blank_entry` only for explicit invalid TMDb
responses such as status codes in `invalid_error_codes`, not for transient
`None`/network/no-response conditions. Also guard callers that assume
`season_data` exists. This should be generic; do not add Dutton-specific code.

### No Sources Versus Bad Metadata

A real "no sources" case should remain a real no-sources result. Before trying
to change provider behavior, verify:

- Fen metadata is not a `blank_entry`.
- The requested TMDb/show/season/episode identity matches how providers name
  the media.
- External provider settings and debrid auth are enabled.
- `external.db` is not serving a stale empty result.
- Logs show providers actually ran.

## Useful Commands

From the repo root:

```sh
rg -n "playback.media|sort_subtitle_ready_autoplay|selector_payload" plugin.video.fenlight.patched
python3 -m py_compile plugin.video.fenlight.patched/resources/lib/modules/sources.py plugin.video.fenlight.patched/resources/lib/modules/player.py
tail -n 200 "/Users/kalter/Library/Logs/kodi.log"
sqlite3 "/Users/kalter/Library/Application Support/Kodi/userdata/addon_data/plugin.video.fenlight.patched/databases/metacache.db" "select db_type, tmdb_id, imdb_id, tvdb_id, meta, datetime(expires, 'unixepoch', 'localtime') from metadata where tmdb_id='299167';"
```

For source cache checks, inspect `external.db` rows by `db_type`, `tmdb_id`,
`title`, `season`, and `episode`. Empty cached result rows are evidence of what
Fen/provider search returned at that time; they are not permission to fabricate
sources.

## Guard Rails

- Do not add one-off title fixes for shows like `The Terror: Devil in Silver`.
- Do not fabricate sources or aliases to hide a real no-result provider state.
- Do not move subtitle ranking into `player.py`.
- Do not reintroduce per-source subtitle probing for autoplay.
- Do not assume TMDb Helper's Trakt auth applies to launched player addons.
- Do not edit generated `zips/` mirrors by hand.
- When debugging live Kodi behavior, confirm whether Kodi is running the repo
  copy or the installed addon copy.
