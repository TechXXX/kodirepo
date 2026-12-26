"""The log uploader collects settings from the Fen Light variant that is actually installed."""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "service.kodilog.uploader", "resources", "lib"))

import uploader  # noqa: E402

PATCHED = "plugin.video.fenlight.patched"
ENGLISH = "plugin.video.fenlight.kodienglish"


def target(configured, enabled):
    with mock.patch.object(uploader, "get_setting", lambda addon, key, default="": configured), \
            mock.patch.object(uploader, "enabled_addon_ids", lambda: enabled):
        return uploader.target_addon_id(None)


def route(query):
    """Run plugin.py's router for a plugin:// query; return the (reason, interactive) uploads."""
    import importlib
    calls = []
    with mock.patch.object(uploader, "run_upload", lambda reason="manual", interactive=False: calls.append((reason, interactive))):
        sys.modules.setdefault("resources", type(sys)("resources"))
        lib = type(sys)("resources.lib")
        lib.uploader = uploader
        sys.modules["resources.lib"] = lib
        sys.modules["resources.lib.uploader"] = uploader
        sys.path.insert(0, os.path.join(ROOT, "service.kodilog.uploader"))
        try:
            plugin = importlib.import_module("plugin")
            importlib.reload(plugin)
            with mock.patch.object(sys, "argv", ["plugin://service.kodilog.uploader/", "1", query]):
                plugin.run()
        finally:
            sys.path.pop(0)
    return calls


class SilentRemoteUploadTest(unittest.TestCase):
    def test_remote_log_command_is_silent(self):
        # Bas Light's family "log" command calls the plain URL.
        self.assertEqual(route("?action=upload_now"), [("remote", False)])

    def test_settings_button_shows_result(self):
        self.assertEqual(route("?action=upload_now&show=1"), [("manual", True)])

    def test_settings_button_asks_for_result(self):
        path = os.path.join(ROOT, "service.kodilog.uploader", "resources", "settings.xml")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("?action=upload_now&amp;show=1)", text)

    def test_bas_light_calls_plain_url(self):
        path = os.path.join(ROOT, "plugin.video.fenlight.patched", "resources", "lib", "apis", "family_api.py")
        with open(path, encoding="utf-8") as handle:
            self.assertIn("RunPlugin(plugin://service.kodilog.uploader/?action=upload_now)", handle.read())


class TargetAddonTest(unittest.TestCase):
    def test_old_english_default_on_bas_light_box_finds_bas_light(self):
        # Jeroen's box: the stored setting is still the KodiEnglish default.
        self.assertEqual(target(ENGLISH, {PATCHED, "script.module.cocoscrapers"}), PATCHED)

    def test_empty_setting_finds_bas_light(self):
        self.assertEqual(target("", {PATCHED}), PATCHED)

    def test_kodienglish_box_keeps_kodienglish(self):
        self.assertEqual(target(ENGLISH, {ENGLISH}), ENGLISH)
        self.assertEqual(target("", {ENGLISH}), ENGLISH)

    def test_installed_configured_id_wins(self):
        self.assertEqual(target(ENGLISH, {ENGLISH, PATCHED}), ENGLISH)
        self.assertEqual(target(PATCHED, {ENGLISH, PATCHED}), PATCHED)

    def test_bas_light_preferred_when_nothing_configured(self):
        self.assertEqual(target("", {ENGLISH, PATCHED}), PATCHED)

    def test_nothing_installed_falls_back(self):
        self.assertEqual(target("", set()), ENGLISH)
        self.assertEqual(target("custom.addon", set()), "custom.addon")

    def test_unknown_enabled_list_uses_addon_lookup(self):
        with mock.patch.object(uploader, "get_addon", lambda addon_id=None: object() if addon_id == PATCHED else None):
            self.assertEqual(target(ENGLISH, None), PATCHED)

    def test_settings_default_is_automatic(self):
        path = os.path.join(ROOT, "service.kodilog.uploader", "resources", "settings.xml")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('id="target_addon_id" type="text" label="Fen Light add-on ID (empty: find it automatically)" default=""', text)


if __name__ == "__main__":
    unittest.main()
