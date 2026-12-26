"""The addon is shown as Bas Light; the ID and log tags keep the old name, without Kodi.

The settings window shows the stored name of a choice (watched_indicators_name), so a
device that tracks watched status in the addon itself gets the new name at settings sync.
"""
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ADDON = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched'
for name in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'):
	sys.modules.setdefault(name, MagicMock())
sys.path.insert(0, str(ADDON / 'resources/lib'))

from caches import settings_cache  # noqa: E402


class SyncSettingsRenameTest(unittest.TestCase):
	def run_sync(self, current):
		saved = settings_cache.settings_cache
		fake = MagicMock()
		fake.get_all.return_value = current
		settings_cache.settings_cache = fake
		try: settings_cache.sync_settings()
		finally: settings_cache.settings_cache = saved
		return [row for call in fake.set_many.call_args_list for row in call.args[0]]

	def all_settings(self, **changes):
		current = {}
		for item in settings_cache.default_settings:
			current[item['setting_id']] = item['setting_default']
			if item['setting_type'] == 'action' and 'settings_options' in item:
				current['%s_name' % item['setting_id']] = item['settings_options'][item['setting_default']]
		current.update(changes)
		return current

	def test_old_name_is_replaced(self):
		rows = self.run_sync(self.all_settings(watched_indicators='0', watched_indicators_name='Fen Light Patched'))
		self.assertEqual(rows, [('watched_indicators_name', 'name', '', 'Bas Light')])

	def test_trakt_is_left_alone(self):
		self.assertEqual(self.run_sync(self.all_settings(watched_indicators='1', watched_indicators_name='Trakt')), [])

	def test_option_has_new_name(self):
		item = next(i for i in settings_cache.default_settings if i['setting_id'] == 'watched_indicators')
		self.assertEqual(item['settings_options']['0'], 'Bas Light')


class ManifestTest(unittest.TestCase):
	def test_name_changes_but_id_stays(self):
		first = (ADDON / 'addon.xml').read_text(encoding='utf-8').splitlines()[0]
		self.assertIn('id="plugin.video.fenlight.patched"', first)
		self.assertIn('name="Bas Light"', first)

	def test_no_old_name_in_window_text(self):
		# Visible text only: <label> and setting_label/setting_description, never Window.Property(fenlight.x).
		text = re.compile(r'<label>([^<]*)</label>|name="setting_(?:label|description)">([^<]*)<')
		for xml in (ADDON / 'resources/skins').rglob('*.xml'):
			for match in text.finditer(xml.read_text(encoding='utf-8')):
				shown = re.sub(r'\$INFO\[[^\]]*\]|\$VAR\[[^\]]*\]', '', match.group(1) or match.group(2))
				self.assertNotRegex(shown, r'(?i)\bfen\b|fen ?light', '%s: %s' % (xml.name, shown))

	def test_log_tags_keep_old_name(self):
		# The log uploader's Fen Light excerpt matches "fen light" in log lines.
		usenet = (ADDON / 'resources/lib/usenet/fen.py').read_text(encoding='utf-8')
		self.assertIn("HEADING = 'Fen Light Patched'", usenet)
		self.assertIn("logger('Fen Light Patched'", (ADDON / 'resources/lib/service.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
	unittest.main()
