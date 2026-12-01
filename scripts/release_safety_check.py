#!/usr/bin/env python3
"""Reject unsafe Kodi repository commits and pushes before they leave the machine."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
DELETION_LIMIT = 40
CONFLICT_MARKERS = ("[conflicted", "(conflicted", " conflicted copy")


def git_output(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True)


def changed_paths(args: list[str]) -> list[tuple[str, str]]:
    output = git_output("diff", "--name-status", "-z", *args)
    fields = output.split("\0")
    changes: list[tuple[str, str]] = []
    index = 0
    while index < len(fields) - 1:
        status = fields[index]
        index += 1
        if not status:
            continue
        path = fields[index]
        index += 1
        if status.startswith(("R", "C")):
            path = fields[index]
            index += 1
        changes.append((status, path))
    return changes


def fail(message: str) -> None:
    print(f"release safety check failed: {message}", file=sys.stderr)
    raise SystemExit(1)


def allow_large_deletion() -> bool:
    return os.environ.get("KODIREPO_ALLOW_LARGE_DELETION") == "1"


def check_conflict_artifacts() -> None:
    untracked = git_output("ls-files", "--others", "--exclude-standard").splitlines()
    conflict_files = [path for path in untracked if any(marker in path.lower() for marker in CONFLICT_MARKERS)]
    if conflict_files:
        fail("untracked sync-conflict files exist: " + ", ".join(conflict_files[:5]))

    refs_dir = ROOT / ".git" / "refs"
    if refs_dir.exists():
        bad_refs = [path for path in refs_dir.rglob("*") if path.is_file() and any(marker in path.name.lower() for marker in CONFLICT_MARKERS)]
        if bad_refs:
            fail("sync-conflict Git refs exist: " + ", ".join(str(path.relative_to(ROOT)) for path in bad_refs[:5]))


def check_deletions(changes: list[tuple[str, str]]) -> None:
    deleted = [path for status, path in changes if status == "D"]
    critical = [path for path in deleted if path in {"addons.xml", "addons.xml.md5"}]
    if (len(deleted) > DELETION_LIMIT or critical) and not allow_large_deletion():
        details = f"{len(deleted)} deleted paths"
        if critical:
            details += f" including {', '.join(critical)}"
        fail(details + ". Restore the files or deliberately override with KODIREPO_ALLOW_LARGE_DELETION=1.")


FROZEN_FILE = ROOT / "scripts" / "frozen_addons.json"


def frozen_addon_ids() -> list[str]:
    if not FROZEN_FILE.exists():
        return []
    return list(json.loads(FROZEN_FILE.read_text(encoding="utf-8")).get("addons") or [])


def addons_xml_entries(spec: str) -> dict[str, bytes]:
    """`<addon>` entries of addons.xml at a Git spec (`HEAD:addons.xml`, `:addons.xml`), by id."""
    try:
        text = subprocess.check_output(["git", "show", spec], cwd=ROOT, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return {}
    root = ET.fromstring(text)
    return {addon.get("id"): ET.tostring(addon) for addon in root.findall("addon")}


def check_frozen_addons(diff_args: list[str], old_spec: str, new_spec: str) -> None:
    """Owner decision: frozen addons are never changed or published (scripts/frozen_addons.json)."""
    frozen = frozen_addon_ids()
    if not frozen or os.environ.get("KODIREPO_ALLOW_FROZEN") == "1":
        return
    paths = git_output("diff", "--name-only", "--no-renames", "-z", *diff_args).split("\0")
    prefixes = []
    for addon_id in frozen:
        prefixes.extend([f"{addon_id}/", f"zips/{addon_id}/", f"piers/{addon_id}/", f"piers/zips/{addon_id}/"])
    touched = sorted(path for path in paths if path and path.startswith(tuple(prefixes)))
    old_entries, new_entries = addons_xml_entries(old_spec), addons_xml_entries(new_spec)
    changed_entries = [
        addon_id for addon_id in frozen
        if old_entries and addon_id in old_entries and old_entries.get(addon_id) != new_entries.get(addon_id)
    ]
    if touched or changed_entries:
        details = []
        if touched:
            details.append("files: " + ", ".join(touched[:8]) + (" ..." if len(touched) > 8 else ""))
        if changed_entries:
            details.append("addons.xml entries: " + ", ".join(changed_entries))
        fail(
            "frozen addons changed (" + "; ".join(details) + "). The owner froze these addons "
            "(scripts/frozen_addons.json, AGENTS.md): restore them, e.g. `git checkout HEAD -- <addon> zips/<addon>` "
            "and rebuild addons.xml. Only the owner can lift this, with KODIREPO_ALLOW_FROZEN=1."
        )


def check_repository_integrity() -> None:
    result = subprocess.run(["git", "fsck", "--full", "--no-reflogs"], cwd=ROOT, text=True, capture_output=True)
    if result.returncode:
        fail("Git object integrity check failed: " + (result.stderr or result.stdout).strip())


def check_package_feeds() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/validate_repo_packages.py"],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        fail("package feed validation failed: " + (result.stderr or result.stdout).strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="check the staged commit content")
    parser.add_argument("--range", nargs=2, metavar=("BASE", "HEAD"), help="check a proposed push range")
    args = parser.parse_args()
    if args.staged == bool(args.range):
        parser.error("provide exactly one of --staged or --range")

    diff_args = ["--cached"] if args.staged else [args.range[0], args.range[1]]
    check_conflict_artifacts()
    check_deletions(changed_paths(diff_args))
    if args.staged:
        check_frozen_addons(diff_args, "HEAD:addons.xml", ":addons.xml")
    else:
        check_frozen_addons(diff_args, f"{args.range[0]}:addons.xml", f"{args.range[1]}:addons.xml")
    check_repository_integrity()
    check_package_feeds()
    print("Release safety check passed")


if __name__ == "__main__":
    main()
