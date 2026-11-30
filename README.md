# DutchTech Kodi Repository

This repository is the main DutchTech Kodi package source. GitHub Pages is kept
as a tiny bootstrap install page only.

Active workflow rule:

- `DutchTechTestRepo` is retired from the normal workflow and should be treated
  as historical context only
- `kodirepo` is the active packaging and publishing repo
- when the user says `push to main`, publish directly from this repo with fresh
  addon version bumps, regenerated package output, `addons.xml`, and checksum
- every Kodi-visible addon update must bump the affected addon's `addon.xml`
  version to a number strictly higher than the version already advertised in
  `addons.xml`; never replace a same-version zip and call it an update
- before every release, run `python3 scripts/validate_repo_packages.py`; it
  verifies every advertised addon version has its exact matching ZIP package

For subtitle-selector and AI-search promotion work, this repo matters because
it is the production-facing package source for the patched Fenlight, the
standalone Fen Light AIsearch fork, and the patched a4k addon.

## Addons In This Repo

Current source-tree versions when this document was updated:

- `plugin.video.fenlight` `2.0.16`
  Baseline Fenlight package. It now supports TorBox Web Download cloud items
  so hoster uploads can be found, browsed, resolved, and deleted from the
  TorBox cloud path.
- `plugin.video.fenlight.aisearch` `1.0.10`
  Standalone AI-search fork with its own addon id, profile, artwork, and repo
  package. The production build keeps its built-in updater pointed at
  `kodirepo`, and it now supports up to three Gemini API keys with automatic
  fallback on rate-limit or quota-exhaustion responses. It now also offers an
  optional strict original-language filter so prompts like Korean, German, or
  Dutch can become TMDb original-language constraints instead of loose
  keywords. It now also supports TorBox Web Download cloud items through the
  same WebDL path as the other Fen variants.
- `plugin.video.fenlight.patched` `2.0.95`
  Main patched Fenlight build that bundles the selector locally and uses the
  centralized subtitle-aware retry-pool architecture. It now also includes the
  Gemini-backed AI Search entrypoint from the tested repo channel, multi-key
  Gemini fallback, a top-10 subtitle-backed retry pool, and selector comment
  alias promotion for stronger same-item release matches. The current
  production build also adds TMDb metadata language and fallback-language
  controls for movie, TV, collection, season, episode, and people details, now
  shows an explicit Trakt authorization status row in settings, strips tracker
  suffix noise like `.rartv.` and `.eztv` before subtitle release-group
  matching, and only skips blocked pirate-language sources when every detected
  audio stream is Russian, Ukrainian, or Chinese. It now also keeps the safer
  next-episode chapter timing fallback, makes source shadow snapshots opt-in
  behind a profile marker file, trims noisy playback and bookmark debug
  logging, and keeps the newer local resume bookmark cleanup on newer Kodi
  video databases. It now also refreshes stale Trakt access tokens before
  asking for re-auth, guards the Trakt monitor against invalid activity
  payloads, restores a direct OSD next-episode jump during episode playback,
  and ships updated bundled default Trakt client credentials with matching
  restore-default settings actions. It now also uses OpenSubtitles English
  matching only as the final AI-translation fallback after preferred-language
  subtitle matching fails, while tightening episodic subtitle identity checks
  so unrelated same-episode Dutch results cannot win on generic release tags.
  It now seeds first-run defaults from the live patched profile for non-secret
  Fen preferences, supports TorBox Web Download cloud items for scraping,
  browsing, resolving, and deleting hoster uploads, and prefers TorBox file
  `short_name` values so random webhoster folder prefixes do not block title
  matching.
  It now also prefers playable YouTube trailer keys in the extras window,
  falls back to the best sorted YouTube trailer when raw trailer metadata is
  missing or non-plugin, shows a clearer no-trailer notice instead of failing
  playback, fetches TMDb's standalone videos list when localized metadata has
  no trailers, forces trailer playback into fullscreen video, and now guards
  duplicate Trakt re-authorization prompts while skipping watched-indicator
  refresh when Trakt returns invalid payloads. It now also surfaces clearer
  Real-Debrid resolve failures, including `Infringing File`, when the provider
  rejects an unrestrict request. It now also passes exact parent TMDb/IMDb show
  IDs into patched a4k retry-pool searches, includes the TMDb id in retry-pool
  subtitle cache keys, and adds TorBox Usenet Search controls for movies, TV
  episodes, and automatic no-results retry. It now also trusts ID-matched
  AIOStreams TorBox Usenet rows and uses a dummy resolved playback cleanup to
  suppress Kodi's generic playback-failed dialog when cancelling the manual
  source list while restoring local watched/progress state afterward. It now
  also migrates the old ElfHosted AIOStreams manifest URL to the Midnight
  endpoint, falls back from TMDb ids to IMDb ids for AIOStreams lookups, and
  logs non-JSON AIOStreams responses without crashing the source scrape.
  It now also adds optional TheIntroDB lookups for episode intro/recap skip
  buttons and credits/outro/preview timing for Fen's existing next-episode
  flow, ships a default TheIntroDB API key for repo installs, and enables
  IntroDB support, intro skip, recap skip, and IntroDB next-episode timing by
  default. It now also publishes a selector playback URL during playback so
  a4k can reject stale selector subtitle payloads after unrelated add-ons start
  new videos. It now also tracks Trakt's 2026 watched endpoint change by
  requesting TV watched data with `extended=progress`, guarding missing
  `seasons` payloads, and running a one-time empty episode-watched cache repair
  after update.
- `plugin.video.themoviedb.helper.patched` `6.15.2.19`
  Patched TMDb Helper production build used by the patched Arctic Horizon 2
  flow. The current production build includes the recommendations-window fixes
  and debug logging previously validated in the test repo. It now also switches
  OMDb lookups to the JSON endpoint while backfilling missing cached IMDb and
  OMDb ratings more reliably. It now ships a bundled default OMDb API key for
  repo installs, includes bundled Fen Light / Fen Light Patched TMDb player
  definitions for default installs, and adds the refreshed Trakt QR auth dialog
  support promoted from the test repo. It now follows Trakt pagination headers
  for sync responses, removes the hidden-list hard limit, and requests watched
  show progress metadata. The daily log-file cleanup now skips missing
  `log_tagger`, `log_library`, and `timer_report` folders instead of logging
  `GetDirectory` errors in the Kodi log.
- `service.subtitles.a4ksubtitles.patched` `3.23.40`
  Main patched a4k build used with selector-aware Fenlight. The current
  production build keeps AI subtitle translation off until an API key is
  configured, leaves the API key field editable while AI is off, and disables
  stale saved AI toggles at runtime when no API key is present. It also
  searches OpenSubtitles TV episodes by parent show IMDb id plus season/episode
  before text fallbacks, so numeric show titles like
  `1923` return the full episode subtitle set for selector ranking. It also
  keeps repeated in-play manual subtitle search working after a manual pick by
  returning the chosen subtitle through Kodi's normal subtitle-service result
  path, while manual subtitle rows now show `[AI]`, `[MT]`, and
  OpenSubtitles-backed `[HD]` badges. It now translates selector-matched
  English OpenSubtitles fallbacks into Dutch as a full-file, resume-aware live
  subtitle, prefers embedded Dutch streams before forcing that fallback, pins
  OpenAI translation to `gpt-4.1-mini-2025-04-14` even when stale Kodi userdata
  contains the full GPT-4.1 model, and labels the attached result with the
  `GPT4 Translated` notification. It also keeps the bundled GPT subtitle
  translator import-compatible with Kodi Windows builds that still run Python
  `3.8.15`. It now accepts Fen Light's exact retry metadata with parent show
  TMDb/IMDb ids, validates cached subtitle rows against the requested media
  identity, and keeps AI or machine-translated OpenSubtitles rows as a ranked
  Dutch fallback before GPT translates an English subtitle. It now also rejects
  stale Fen selector subtitle payloads when the current playback no longer
  matches the Fen source that created them, preventing old runtime subtitles
  from attaching to videos launched by other add-ons.
- `service.kodi.favourites.sync` `0.2.36`
  Separate Google Drive favourites sync addon.
- `plugin.program.famyt` `0.9.20`
  Kodi Setup Kit, the private family bootstrap helper. It contains no
  credentials; the matching Vercel bridge supplies YouTube, TorBox,
  a4kSubtitles, and Kodi webserver secrets after the shared password is
  provided. It now also merges bundled default favourites into the live Kodi
  profile with a backup-first restore path and includes that step in Install
  everything. Read `KODI_SETUP_KIT_HANDOVER.md` before changing its install flow.
- `plugin.program.autocompletion` `2.1.4`
  Bundled virtual keyboard autocomplete helper so Arctic Fuse 3 can install it
  from this repo instead of the broken upstream `2.1.3` package URL.
- `resource.images.studios.coloured` `0.0.27`
  Coloured studio-logo resource used by the DutchTech Fuse skin. This build is
  based on the official `0.0.24` texture bundle and adds a plain Apple TV
  studio icon entry (`Apple TV.png`) generated from Fen Light's provider
  artwork, so Kodi no longer falls through on Apple TV studio metadata. It
  also adds Amazon MGM Studios, To Be Formed, Topic Studios, Paper Kite
  Productions, and Rabbits Black logos taken from TMDb company artwork
  (161x109; the black To Be Formed, Topic Studios, and Rabbits Black logos are
  recoloured white to stay visible on dark skins). Version `0.0.27` adds 55
  more TMDb company and network logos for studios Fen Light names that the
  pack lacked, among them Prime Video, MGM+, Paramount+ with Showtime,
  20th Century Studios, Searchlight Pictures, Hallmark Media, BBC Film and
  DC Studios. All-black logos are recoloured white and dark text in mixed
  logos is lightened. It also adds 12 alias entries that reuse an existing
  logo for a renamed studio (for example Lucasfilm Ltd., Illumination,
  Amazon Freevee, Nippon TV and ABC TV); aliases point at the same texture
  data and add no image bytes. The new entries are stored uncompressed in
  `Textures.xbt`.
- `script.module.beautifulsoup4` `4.9.3+matrix.1`
  HTML parsing dependency required by MicroJen Scrapers.
- `script.module.autocompletion` `2.1.1`
  Library dependency for the virtual keyboard autocomplete helper.
- `script.module.inputstreamhelper` `0.8.5`
  InputStream Helper dependency for add-ons that need InputStream Adaptive
  setup.
- `script.module.kodi-six` `0.1.3.1`
  Python 2/3 Kodi wrapper dependency required by ResolveURL and MicroJen
  Scrapers.
- `script.module.microjenscrapers` `1.8`
  Scraper module for MicroJen-style hosted-source add-ons.
- `script.module.magneto` `6.07.04`
  Magnet-provider aggregation module packaged in this repo so DutchTech forks
  can serve it directly through the normal repo feed and bundled zip output.
- `script.module.pyqrcode` `1.2.1+matrix.4`
  QR code helper dependency required by ResolveURL.
- `script.module.resolveurl` `5.1.206`
  Resolver module used for hosted-link playback.
- `script.module.routing` `0.2.3+matrix.1`
  Plugin URL routing helper module for Python video add-ons.
- `script.module.simplejson` `3.19.1+matrix.1`
  JSON helper dependency required by MicroJen Scrapers.
- `script.module.soupsieve` `2.4.1`
  Selector-engine dependency required by BeautifulSoup4.
- `script.module.unidecode` `1.3.7`
  Unicode transliteration helper used by add-on labeling.
- `script.fenlight.quickrescrape` `0.0.4`
  Android helper script that installs a Shield-friendly shortcut and runs Fen
  Light Patched source-select/rescrape for the focused AH2 movie or episode
  item. It ships custom icon and fanart assets for Kodi's add-on browser.
- `skin.dutchtech.fuse.3` `3.2.9.19`
  DutchTech-owned fork of the latest Arctic Fuse 3 `v3.2.9` release with a
  separate addon id, DutchTech name/provider metadata, custom icon/fanart, and
  patched TMDb Helper routing. Its non-core dependencies are all carried by
  this repo: Skin Variables, Texture Maker, the patched TMDb Helper, weather
  icons, studio icons, and the Roboto CJK font resource. It now also gives
  the KodiEnglish sibling skin its lockstep source baseline, with only
  KodiEnglish-specific addon identity and plugin target ids expected to diverge.

- `skin.dutchtech.fuse.3.nexus` `3.2.9.20`
  Separate Kodi 20 Nexus edition of DutchTech Fuse 3. It uses its own add-on
  and Skin Variables identity so it can coexist with the Kodi 21 Omega build.

  It now also gives
  Next Page widget rows a dedicated fallback background and suppresses ordinary
  artwork/foreground layers while those pagination items are focused. It also
  restores a direct Check for updates action inside the skin's add-on browser.
  It now also adds a configurable subtitle settings title scroll speed for the
  OSD, restores a direct Add-ons shortcut target, and routes favourites through
  Kodi's native favourites browser with the skin's dialog-style list layout. It
  now also runs a small notification recovery script that returns Kodi to Home
  only when the active window and dialog ids are invalid. It now also keeps
  category selector labels static when unfocused and scrolls only the focused
  row. It now also restores fallback icons for built-in home slots and stops
  hub category labels from being resolved through the studio-icon resource pack.
- `skin.arctic.horizon.2.patched` `0.8.30.13`
  Patched Arctic Horizon 2 production build intended to target
  `plugin.video.themoviedb.helper.patched` from this repo. The current
  production build now also pairs with patched Fenlight playback state so
  episode playback can show a dedicated next-episode OSD action while
  preserving stop behavior, and now hides that action when Fenlight reports
  there is no next aired episode. It now also rewires the default skin search
  menu to Fen Light movie, show, Gemini AI Search, and collection lookups
  instead of the broader mixed-media shortcut set. It now also adds a
  Kodi/Android voice-search button to the virtual keyboard, uses Kodi's
  `VoiceRecognizer`, and auto-submits once Android voice input fills the
  keyboard text.
- `skin.arctic.horizon.2.1` `0.0.1`
  Forked skin package shipped by this repo.
- `repository.dutchtech` `1.0.45`
  The repository addon Kodi installs first.

## Layout

- `plugin.video.fenlight.aisearch/`
  Standalone Fen Light AIsearch source.
- `plugin.video.fenlight.patched/`
  Unpacked patched Fenlight source.
- `plugin.video.themoviedb.helper.patched/`
  Unpacked patched TMDb Helper source.
- `service.subtitles.a4ksubtitles.patched/`
  Unpacked patched a4k source.
- `plugin.video.fenlight/`
  Baseline Fenlight source kept for comparison or non-patched shipping.
- `service.kodi.favourites.sync/`
  Favourites sync service source.
- `plugin.program.famyt/`
  Kodi Setup Kit source. Credentials are not stored in this repository; the
  matching Vercel bridge is documented in `KODI_SETUP_KIT_HANDOVER.md`.
- `plugin.program.autocompletion/`
  Bundled virtual keyboard autocomplete helper source.
- `resource.images.studios.coloured/`
  Coloured studio-logo image resource, including the source PNGs for the
  added studio icons (Apple TV, Amazon MGM Studios, To Be Formed, Topic
  Studios, Paper Kite Productions, Rabbits Black, and the 55 logos added in
  `0.0.27`) and the patched texture bundle.
- `script.module.autocompletion/`
  Bundled virtual keyboard autocomplete library source.
- `script.module.beautifulsoup4/`
  BeautifulSoup4 dependency source.
- `script.module.inputstreamhelper/`
  InputStream Helper dependency source.
- `script.module.kodi-six/`
  Kodi Six dependency source.
- `script.module.microjenscrapers/`
  MicroJen Scrapers dependency source.
- `script.module.magneto/`
  Magneto module source.
- `script.module.pyqrcode/`
  pyQRcode dependency source.
- `script.module.resolveurl/`
  ResolveURL dependency source.
- `script.module.routing/`
  Routing dependency source.
- `script.module.simplejson/`
  simplejson dependency source.
- `script.module.soupsieve/`
  soupsieve dependency source.
- `script.module.unidecode/`
  Unidecode dependency source.
- `skin.arctic.horizon.2.patched/`
  Patched Arctic Horizon 2 source that targets the patched TMDb Helper addon
  id from this repo.
- `skin.dutchtech.fuse.3/`
  DutchTech Fuse 3 source forked from Arctic Fuse 3. This tree is also the
  lockstep source baseline for `KodiEnglish/skin.dutchtech.fuse.3.kodienglish`.
- `skin.arctic.horizon.2.1/`
  Forked skin source.
- `scripts/`
  Repo build and publish helpers.
- `zips/`
  Generated installable addon packages. Do not hand-edit these.
- `piers/releases.json`
  Kodi 22-only release versions and dependency gates. The initial Piers release
  is DutchTech Fuse 3; shared helpers continue to come from the main feed.
- `piers/skin.dutchtech.fuse.3/`
  Independent Kodi 22 skin source. Edit this tree for Piers changes; edits to
  the shared skin source do not alter the Piers package.
- `piers/zips/`
  Generated Kodi 22-only packages, `addons.xml`, and checksum. Kodi 21 never
  requests this feed. Each Piers package also requires a Kodi 22 API version.
- `docs/`
  Tiny GitHub Pages install site. GitHub Pages should serve `main` `/docs`, not
  the repo root. Kodi update data still comes from the raw GitHub URLs declared
  in `repository.dutchtech/addon.xml`.
- `addons.xml`
  Kodi metadata for every addon in the repo.
- `addons.xml.md5`
  Checksum for `addons.xml`.

## Docs To Read First

For selector, AI-search, or packaging work in this repo, read:

1. `README.md`
2. `AGENT_HANDOVER.md`
3. `scripts/README.md`
4. `KODI_SETUP_KIT_HANDOVER.md`
5. `KODI_22_HANDOVER.md` for Omega/Piers releases and Kodi 22 test findings
6. `plugin.video.fenlight.patched/README.md`
7. `plugin.video.fenlight.patched/resources/lib/modules/ai_search.md`
8. `plugin.video.fenlight.patched/resources/lib/modules/sources.md`
9. `plugin.video.fenlight.patched/resources/lib/modules/player.md`
10. `plugin.video.fenlight.patched/resources/lib/fenlightsubs/README.md`
11. `service.subtitles.a4ksubtitles.patched/README.md`
12. `plugin.video.themoviedb.helper.patched/Readme.md`
13. `skin.arctic.horizon.2.patched/Readme.md`
14. `skin.arctic.horizon.2.1/Readme.md`

## Fen / a4k / TMDb Helper Handoff

The production playback triangle is:

- TMDb Helper Patched builds list/widget/player routes and launches Fen Light
  Patched through bundled player JSON files.
- Fen Light Patched owns metadata lookup, source scraping, source ordering,
  resolving, playback, watched/progress updates, and pre-play subtitle-aware
  retry-pool promotion.
  Its Trakt Trending Movies view can also show the TMDb worldwide digital or
  physical release state: available, not yet released, or unknown when the
  release data is incomplete.
- a4kSubtitles Patched owns subtitle provider searches, manual subtitle UI,
  runtime subtitle attachment, built-in subtitle preference, and full-file AI
  subtitle translation fallback.

TMDb Helper's Fen player JSONs use `is_resolvable=false`. They pass
`mode=playback.media`, `tmdb_id`, season/episode, title/year hints, and an
`autoplay` flag to Fen. From that point Fen owns the scrape and playback. TMDb
Helper Trakt authorization is useful inside TMDb Helper, but it is not a
universal Trakt token for Fen, Magneto, POV, Umbrella, or other launched
players.

Patched Fen talks to patched a4k twice:

- before playback, through `A4kSubtitlesApi.search(...)`, so Fen can rank the
  full source list against the full subtitle result list
- during playback, through Kodi window properties such as
  `subs.player_filename`, `subs.selector_source_key`, and
  `subs.selector_payload`

Current guard rail: do not add individual-title code paths to paper over bad
provider metadata. The 2026 `The Terror: Devil in Silver` standalone TMDb entry
is a known anthology/source-naming edge case; source providers may index it as
parent show `The Terror` season 3. Treat that as an honest no-source result for
the standalone route unless a generic metadata/cache fix is justified.

## Selector-Relevant Addon Responsibilities

### `plugin.video.fenlight.patched`

This addon now owns:

- source scraping and filtering
- one-shot subtitle gather orchestration
- selector-backed retry-pool promotion
- TMDb-backed AI Search result building from Gemini prompt interpretation
- playback resolution and player handoff

It should not own the detailed subtitle policy rules. Those belong in the
selector package and its vendored copy. AI prompt interpretation and result
building also belong in `modules/ai_search.py`, not in `sources.py` or
`player.py`.

The current production Fen Light Patched build also skips autoplay sources
whose detected audio streams are Russian-only, Ukrainian-only, or Chinese-only
unless the selected title metadata already expects that spoken language.

It now also uses the show's original or English title plus the actual episode
name when building TV subtitle-search metadata and filenames.

It also owns the local Trakt watched/progress cache repair for Trakt's 2026
watched endpoint response change. Do not move this into the skin: missing
episode checkmarks and TV remaining-count regressions should be diagnosed first
in Fen's `traktcache.db` watched/progress tables and
`resources/lib/apis/trakt_api.py`.

### `plugin.video.fenlight.aisearch`

This addon now owns:

- standalone Gemini-backed AI Search flows
- TMDb-backed result rendering from structured intent
- its own updater path and settings surface

It should stay aligned with the Fen Light Patched behavior in this repo while
keeping production updater defaults pointed at `kodirepo`.

That production-specific updater default matters because the shipped main build
should not pull users back onto the test channel.

### `service.subtitles.a4ksubtitles.patched`

This addon now owns:

- subtitle provider queries
- OpenSubtitles translation-flag capture
- addon-side subtitle ordering and download handling
- manual-search UI badges like `[AI]`, `[MT]`, and `[HD]`
- built-in subtitle preference before external download

It should not own Fenlight playback logic.

### `plugin.video.themoviedb.helper.patched`

This addon owns the patched recommendations-window flow used by the patched
skin.

That distinction matters because:

- recommendation list item normalization lives here
- keyword/info navigation fixes belong here
- helper-side debug logging for recommendation routing belongs here

### `skin.arctic.horizon.2.patched`

This skin owns the patched Kodi-side rendering that targets
`plugin.video.themoviedb.helper.patched`.

That distinction matters because:

- helper integration ids must match the patched helper addon
- stale recommendation-window properties must be cleared from the skin side

The current production patched skin also ships the Inter font family with
matching info-panel, rating, and hub-layout refinements. It now also gives
Next Page placeholder items dedicated fallback artwork/background handling so
they stop reusing stray media and plot text.
- visual recommendation-dialog behavior depends on skin XML, not helper Python

### `skin.arctic.horizon.2.1`

This addon owns Kodi-side rendering, not subtitle policy.

That distinction matters because:

- addon-only text changes show everywhere
- extra badge or icon slots in dialogs require skin layout support

## Script Workflows

The scripts are documented in `scripts/README.md`.

Short version:

- use `scripts/build_repo.py` when the repository addon itself or the repo-wide
  metadata needs a full rebuild
- use `scripts/publish_addon_update.py` when publishing an addon update without
  bumping the repository addon version
- when editing Piers source, bump both its `addon.xml` version and the matching
  version in `piers/releases.json`, then run `python3 scripts/build_piers.py`
  and `python3 scripts/validate_repo_packages.py`; released ZIPs are immutable
- Kodi 22 sees both the shared and Piers feeds and selects the higher compatible
  version. For an addon present in both feeds, the Piers version must stay above
  the shared version. The package validator and Git release hook enforce this.

Important future-agent nuance:

- the `publish_addon_update.py` command-line flow is built around the "drop a
  new addon zip in the repo root" workflow
- if you already edited the unpacked source tree in place, you may need to call
  that script's helper functions or regenerate `zips/<addon-id>/` manually
  instead of relying on the CLI import step

## Generated Output Rules

- treat `zips/` as generated output
- if addon-local docs change, regenerate the matching package mirror under
  `zips/`
- keep addon `addon.xml` files focused on Kodi metadata, not release-history
  storage
- do not turn addon `addon.xml` `<news>` blocks into multi-version changelogs;
  use dedicated changelog files such as `CHANGELOG.md` or addon-owned changelog
  text files instead
- if `addon.xml` changes, also regenerate `addons.xml`
- after regenerating `addons.xml`, run `python3 scripts/validate_repo_packages.py`
  before committing; do not advertise a source version whose package ZIP was not
  rebuilt in the same release
- do not edit `addons.xml.md5` by hand
- keep GitHub Pages pointed at `main` `/docs`; do not serve the whole repo root
  because the package archive tree is too large for reliable Pages deploys

## Scope Guard Rails

- subtitle-selector migration work belongs primarily in:
  - `plugin.video.fenlight.patched`
  - `service.subtitles.a4ksubtitles.patched`
- standalone AI-search promotion work belongs primarily in:
  - `plugin.video.fenlight.aisearch`
  - `plugin.video.fenlight.patched/resources/lib/modules/ai_search.py`
- baseline Fenlight is a reference point, not the main landing zone for new
  selector behavior
- unrelated addons and the skin should only be touched when the user-facing
  behavior truly depends on them
