#!/usr/bin/env python3
"""Import The Red Wizard's YouTube build, apply DutchTech patches, rebuild the repo feed.

The Red Wizard hosts its own plugin.video.youtube (7.4.4rw+unofficial.N) in
https://repo.redwizard.xyz/redwizardrepo/main/. Their build already avoids the
android_vr 403 stop (trailers dying after ~10 s). On macOS it still fails to
play anything through MPEG-DASH: the proxy address check does a UDP connect to
port 0, which macOS refuses, so the manifest URL points at the LAN IP while the
proxy listens on 127.0.0.1. PATCHES below fixes that.

Our version is derived from theirs so it sorts above every 7.4.4 variant
(official, a, +beta, and all their rw+unofficial.N revisions) but below a real
7.4.5 or 8.0.0. Example: 7.4.4rw+unofficial.4 -> 7.4.4rw.4.1.

Usage (from kodirepo):
  python3 scripts/sync_youtube_redwizard.py --check            # exit 10 when Red Wizard has a newer build
  python3 scripts/sync_youtube_redwizard.py                    # import + patch + rebuild this repo
  python3 scripts/sync_youtube_redwizard.py --root ../KodiEnglish

The script never commits or pushes. Test on the MacBook first, then commit.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ADDON_ID = "plugin.video.youtube"
RW_BASE = "https://repo.redwizard.xyz/redwizardrepo/main/"
USER_AGENT = "Kodi/21.3 (repo sync)"
# Bump when PATCHES change while Red Wizard's version stays the same.
PATCH_REV = 1
EXIT_UPDATE_AVAILABLE = 10

PATCHES = (
    {
        "name": "macOS proxy address",
        "path": "resources/lib/youtube_plugin/kodion/network/http_server.py",
        "old": "            sock.connect((broadcast_address, 0))\n",
        "new": (
            "            # DutchTech: macOS refuses a UDP connect to port 0 (EADDRNOTAVAIL),\n"
            "            # which made the manifest URL point at the LAN IP while the proxy\n"
            "            # listens on 127.0.0.1. Any non-zero port works; nothing is sent.\n"
            "            sock.connect((broadcast_address, int(listen_port) or 9))\n"
        ),
        "required": True,
    },
    {
        "name": "drop android_vr client",
        "path": "resources/lib/youtube_plugin/youtube/client/player_client.py",
        "old": "                'android_vr',\n            )),\n",
        "new": (
            "                # 'android_vr',  # DutchTech: 403 after ~60s of stream (upstream #1481)\n"
            "            )),\n"
        ),
        # Red Wizard already excludes android_vr streams elsewhere; this is belt and braces.
        "required": False,
    },
)


# Kodi's CAddonVersion ordering (xbmc/addons/AddonVersion.cpp).
def _compare_component(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) and j < len(b):
        while i < len(a) and j < len(b) and not a[i].isdigit() and not b[j].isdigit():
            if a[i] != b[j]:
                if a[i] == "~":
                    return -1
                if b[j] == "~":
                    return 1
                return -1 if a[i] < b[j] else 1
            i += 1
            j += 1
        if i < len(a) and j < len(b) and (not a[i].isdigit() or not b[j].isdigit()):
            if a[i] == "~":
                return -1
            if b[j] == "~":
                return 1
            return -1 if a[i].isdigit() else 1
        da = re.match(r"\d*", a[i:]).group()
        db = re.match(r"\d*", b[j:]).group()
        na, nb = int(da or 0), int(db or 0)
        if na != nb:
            return -1 if na < nb else 1
        i += len(da)
        j += len(db)
    if i >= len(a) and j >= len(b):
        return 0
    if i < len(a):
        return -1 if a[i] == "~" else 1
    return 1 if b[j] == "~" else -1


def _split_version(version: str) -> tuple[int, str, str]:
    version = version.lower()
    epoch = 0
    if ":" in version:
        head, version = version.split(":", 1)
        epoch = int(head or 0)
    revision = ""
    if "-" in version:
        version, revision = version.split("-", 1)
    return epoch, version, revision


def compare_versions(left: str, right: str) -> int:
    a, b = _split_version(left), _split_version(right)
    if a[0] != b[0]:
        return -1 if a[0] < b[0] else 1
    return _compare_component(a[1], b[1]) or _compare_component(a[2], b[2])


def our_version(rw_version: str, patch_rev: int = PATCH_REV) -> str:
    base = rw_version.replace("+unofficial.", ".")
    base = re.sub(r"[+\-~:]+", ".", base).strip(".")
    version = f"{base}.{patch_rev}"
    if compare_versions(version, rw_version) <= 0:
        raise SystemExit(f"Derived version {version} does not sort above {rw_version}")
    return version


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def redwizard_version() -> str:
    root = ET.fromstring(fetch(RW_BASE + "addons.xml"))
    for addon in root.iter("addon"):
        if addon.get("id") == ADDON_ID:
            return addon.get("version")
    raise SystemExit(f"{ADDON_ID} not found in {RW_BASE}addons.xml")


def current_version(root_dir: Path) -> str | None:
    addon_xml = root_dir / ADDON_ID / "addon.xml"
    if not addon_xml.exists():
        return None
    return ET.parse(addon_xml).getroot().get("version")


def download_and_extract(rw_version: str, workdir: Path) -> Path:
    name = f"{ADDON_ID}-{rw_version}.zip"
    url = RW_BASE + f"{ADDON_ID}/" + urllib.parse.quote(name)
    payload = fetch(url)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for member in archive.namelist():
            target = (workdir / member).resolve()
            if not str(target).startswith(str(workdir.resolve()) + "/") and target != workdir.resolve():
                raise SystemExit(f"Unsafe path in archive: {member}")
        archive.extractall(workdir)
    addon_dir = workdir / ADDON_ID
    found = ET.parse(addon_dir / "addon.xml").getroot().get("version")
    if found != rw_version:
        raise SystemExit(f"Archive {name} contains version {found}")
    print(f"Downloaded {url} ({len(payload)} bytes)")
    return addon_dir


def apply_patches(addon_dir: Path) -> None:
    for patch in PATCHES:
        path = addon_dir / patch["path"]
        text = path.read_text(encoding="utf-8")
        count = text.count(patch["old"])
        if count == 1:
            path.write_text(text.replace(patch["old"], patch["new"]), encoding="utf-8")
            print(f"Patched: {patch['name']}")
        elif patch["required"]:
            raise SystemExit(f"Patch '{patch['name']}' anchor found {count} times in {patch['path']}")
        else:
            print(f"Skipped optional patch '{patch['name']}' (anchor found {count} times)")


def set_version(addon_dir: Path, rw_version: str, version: str) -> None:
    addon_xml = addon_dir / "addon.xml"
    text = addon_xml.read_text(encoding="utf-8")
    new_text, count = re.subn(
        r'(<addon\b[^>]*?\bversion=")' + re.escape(rw_version) + '"',
        lambda m: m.group(1) + version + '"',
        text,
        count=1,
    )
    if count != 1:
        raise SystemExit("Could not set version in addon.xml")
    note = (
        f"## v{version} (DutchTech)\n"
        f"- The Red Wizard's build {rw_version}, unchanged except for:\n"
        "- macOS: trailers and videos play again (the stream proxy no longer hands Kodi the LAN address)\n"
        "- android_vr client left out of the client list\n\n"
    )
    new_text, count = re.subn(r"(<news>)", lambda m: m.group(1) + note, new_text, count=1)
    if count != 1:
        print("No <news> element; version notes not added")
    addon_xml.write_text(new_text, encoding="utf-8")
    ET.parse(addon_xml)  # still valid XML


def load_build_module(root_dir: Path):
    scripts_dir = root_dir / "scripts"
    sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location("target_build_repo", scripts_dir / "build_repo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rebuild_repo(root_dir: Path) -> None:
    build = load_build_module(root_dir)
    source_dirs = build.get_source_dirs(root_dir)
    addon_dir = next(d for d in source_dirs if d.name == ADDON_ID)
    output_dir = root_dir / "zips" / ADDON_ID
    if hasattr(build, "reset_addon_output_dir"):
        build.reset_addon_output_dir(output_dir)
    else:
        if output_dir.exists():
            shutil.rmtree(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
    build.mirror_addon_source(addon_dir, output_dir)
    build.package_addon(addon_dir, output_dir)
    build.build_addons_xml(source_dirs, root_dir / "addons.xml")
    build.write_md5(root_dir / "addons.xml")
    if (root_dir / "addons.xml.md5.txt").exists():
        shutil.copy2(root_dir / "addons.xml.md5", root_dir / "addons.xml.md5.txt")
    if hasattr(build, "validate_addon_packages"):
        build.validate_addon_packages(root_dir, source_dirs)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Repository root to update (default: this repo).")
    parser.add_argument("--check", action="store_true",
                        help="Only report whether Red Wizard has a build we have not imported.")
    parser.add_argument("--force", action="store_true",
                        help="Re-import even when the target already has this version.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root_dir = args.root.resolve()
    rw_version = redwizard_version()
    version = our_version(rw_version)
    current = current_version(root_dir)
    print(f"Red Wizard: {rw_version} -> ours: {version}; {root_dir.name} has: {current or 'none'}")
    up_to_date = current is not None and compare_versions(current, version) >= 0

    if args.check:
        if up_to_date:
            print("Up to date")
            return 0
        print("Update available")
        return EXIT_UPDATE_AVAILABLE
    if up_to_date and not args.force:
        print("Already up to date; nothing to do (use --force to rebuild)")
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        addon_dir = download_and_extract(rw_version, Path(tmp))
        apply_patches(addon_dir)
        set_version(addon_dir, rw_version, version)
        target = root_dir / ADDON_ID
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(addon_dir, target)

    rebuild_repo(root_dir)
    print(f"Imported {ADDON_ID} {version} into {root_dir}. Review, test, then commit and push.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
