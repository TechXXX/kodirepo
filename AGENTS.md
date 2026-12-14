# Kodi testing workflow

For Kodi behavior changes and experiments in this repository, follow these steps in order.

1. **Edit live on the MacBook first.** Make the code changes directly in the installed addon in the MacBook's Kodi (`~/Library/Application Support/Kodi/addons/<addon-id>/`). Do not change the installed `addon.xml` version: it must stay at the version currently published in the repo. Restart Kodi when needed (for example, for service addons) so the edited code is loaded.
2. **The owner tests it.** The owner exercises the change in Kodi. Iterate on the live files until the owner says they are happy with the result. Static checks and package validation do not replace this test.
3. **Publish to the repo.** Only after the owner approves, copy the same changes into the repo source, bump the addon version there, regenerate the package and `addons.xml`, then commit and push.
4. **Do not update the MacBook in place.** After publishing, do not bump the installed `addon.xml`, copy the new files into Kodi's addons folder, or install the new zip by hand. The MacBook must get the new version from the repo, so the repository update path is tested.
5. **The owner checks the repo update and tests again.** The owner does this step personally: they check that Kodi on the MacBook updates to the new version from the repo, then test the change again. The agent's work ends after the push. Do not restart Kodi, trigger a repo refresh, or check the update unless the owner asks.

If a step cannot be completed, report that and hold the release.

# Frozen addons

The owner has frozen these addons (2026-12-01). They are listed in `scripts/frozen_addons.json`:

- `skin.arctic.fuse.2.patched`
- `skin.arctic.horizon.2.patched`
- `skin.arctic.horizon.2.1`
- `plugin.video.fenlight.aisearch`

Do not edit their source, bump their version, rebuild their packages under `zips/`, change their `addons.xml` entry, or publish them. This includes repo-wide changes that would otherwise reach every skin or every Fen Light variant (for example an icon or translation sweep): leave the frozen addons out and say so in your report. A full rebuild (`scripts/build_repo.py`) repackages every addon; restore the frozen ones (`git checkout HEAD -- <addon-id> zips/<addon-id>`, then rebuild `addons.xml`) before committing.

`scripts/release_safety_check.py` (the pre-commit and pre-push hooks) rejects any commit or push that changes their files or their `addons.xml` entry. Only the owner can unfreeze an addon, by removing it from `scripts/frozen_addons.json`, or allow one change by explicitly asking for it; the override is `KODIREPO_ALLOW_FROZEN=1`. Never set that override on your own initiative, and never work around the check.

# Kodi log server access

Read uploaded Kodi logs from the command line, not the browser. See `~/Documents/CODEX/AGENTS.md` (shared by every project in the CODEX folder).
