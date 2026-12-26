"""DutchTech Family remote control in Fen, without Kodi or the network.

A linked box runs a command only when it is signed by the owner's key (Ed25519, checked by
modules/ed25519.py against FAMILY_PUBLIC_KEY), names the box's own token, has not expired
and was not run before. These tests sign with a throwaway key.
"""
import base64
import hashlib
import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

LIB = Path(__file__).resolve().parents[1] / 'plugin.video.fenlight.patched/resources/lib'
for name in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'):
	sys.modules.setdefault(name, MagicMock())
sys.path.insert(0, str(LIB))

from modules import ed25519  # noqa: E402
from apis import family_api as fa  # noqa: E402

SECRET = bytes(range(32))
TOKEN = 'this-box-token-0123456789abcdefghij'


def envelope(target_token=TOKEN, expires_in=3600, actions=None, cid='0123456789abcdef01234567', secret=SECRET):
	now = int(time.time())
	payload = {'v': 1, 'id': cid, 'target': hashlib.sha256(target_token.encode()).hexdigest(), 'name': 'box', 'issued': now,
			   'expires': now + expires_in, 'quiet': False, 'actions': actions or [{'type': 'notify', 'text': 'hi'}]}
	raw = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
	return {'id': cid, 'expires': payload['expires'], 'payload': base64.b64encode(raw).decode(),
			'sig': base64.b64encode(ed25519.sign(secret, raw)).decode()}


class Ed25519Test(unittest.TestCase):
	def test_rfc8032_vector_1(self):
		sk = bytes.fromhex('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60')
		pk = bytes.fromhex('d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a')
		sig = bytes.fromhex('e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b')
		self.assertEqual(ed25519.public_key(sk), pk)
		self.assertEqual(ed25519.sign(sk, b''), sig)
		self.assertTrue(ed25519.verify(pk, b'', sig))
		self.assertFalse(ed25519.verify(pk, b'x', sig))

	def test_garbage_never_raises(self):
		self.assertFalse(ed25519.verify(b'', b'', b''))
		self.assertFalse(ed25519.verify(b'\xff' * 32, b'm', b'\xff' * 64))

	def test_built_in_public_key_is_a_valid_point(self):
		self.assertEqual(len(fa.FAMILY_PUBLIC_KEY), 32)
		self.assertIsNotNone(ed25519._decompress(fa.FAMILY_PUBLIC_KEY))


class OpenCommandTest(unittest.TestCase):
	def setUp(self):
		self.real_key = fa.FAMILY_PUBLIC_KEY
		fa.FAMILY_PUBLIC_KEY = ed25519.public_key(SECRET)

	def tearDown(self):
		fa.FAMILY_PUBLIC_KEY = self.real_key

	def test_good_command_opens(self):
		payload, reason = fa.open_command(envelope(), TOKEN)
		self.assertEqual(reason, '')
		self.assertEqual(payload['actions'][0]['type'], 'notify')

	def test_changed_payload_is_refused(self):
		env = envelope()
		payload = json.loads(base64.b64decode(env['payload']))
		payload['actions'] = [{'type': 'fen_setting', 'id': 'x', 'value': 'evil'}]
		env['payload'] = base64.b64encode(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).decode()
		self.assertEqual(fa.open_command(env, TOKEN), (None, 'bad signature'))

	def test_other_signing_key_is_refused(self):
		self.assertEqual(fa.open_command(envelope(secret=bytes(32)), TOKEN), (None, 'bad signature'))

	def test_command_for_another_box_is_refused(self):
		self.assertEqual(fa.open_command(envelope(target_token='another-box-token-0123456789abcdef'), TOKEN), (None, 'meant for another device'))

	def test_expired_command_is_refused(self):
		self.assertEqual(fa.open_command(envelope(expires_in=-5), TOKEN), (None, 'expired'))

	def test_outer_id_must_match_the_signed_id(self):
		env = envelope()
		env['id'] = 'ffffffffffffffffffffffff'
		self.assertEqual(fa.open_command(env, TOKEN), (None, 'id mismatch'))


class ActionsTest(unittest.TestCase):
	def test_only_listed_builtins_run(self):
		for ok in ('UpdateAddonRepos', 'UpdateLocalAddons', 'ReloadSkin', 'ReloadSkin()', 'RestartApp', 'InstallAddon(plugin.video.fenlight.patched)',
				'Skin.SetBool(Labels.Autoscroll)', 'Skin.SetBool(Labels.Autoscroll,true)', 'Skin.SetBool(Textboxes.DisableAutoscroll,false)',
				'Skin.Reset(Labels.Autoscroll)'):
			self.assertTrue(fa.BUILTINS.match(ok), ok)
		for bad in ('RunScript(evil.py)', 'System.Exec(sh)', 'InstallAddon(x);RunScript(y)', 'UpdateAddonRepos;Quit', 'ActivateWindow(10000)',
				'Skin.SetBool(A,Player.HasVideo)', 'Skin.SetBool(A),RunScript(x)', 'Skin.SetString(A,b)', 'Skin.SetBool(A B)',
				'Skin.SetBool()', 'Skin.Reset(A,true)', 'Skin.ToggleSetting(A)'):
			self.assertFalse(fa.BUILTINS.match(bad), bad)

	def test_unknown_action_is_an_error(self):
		with self.assertRaises(ValueError):
			fa.apply_action({'type': 'shell', 'command': 'rm -rf /'})


class SkinChangeTest(unittest.TestCase):
	"""kodi:lookandfeel.skin: Kodi asks "keep this change?" and reverts after 10 s unless someone says Yes."""
	def setUp(self):
		self.saved = (fa._rpc, fa.sleep, fa.xbmcgui, fa.xbmc)
		self.skin, self.enabled, self.dialog_after, self.ticks, self.clicks = 'skin.estuary', True, 3, 0, []
		fa.sleep = self.tick
		fa.xbmcgui, fa.xbmc = MagicMock(), MagicMock()
		fa.xbmcgui.getCurrentWindowDialogId.side_effect = self.dialog
		fa.xbmc.executebuiltin.side_effect = self.clicks.append
		fa._rpc = self.rpc

	def tearDown(self):
		fa._rpc, fa.sleep, fa.xbmcgui, fa.xbmc = self.saved

	def tick(self, ms): self.ticks += 1

	def dialog(self):
		return fa.KEEP_DIALOG if self.ticks >= self.dialog_after and not self.clicks else 9999

	def rpc(self, method, params):
		if method == 'Addons.GetAddonDetails':
			if params['addonid'] == 'skin.missing': raise ValueError('Invalid params.')
			return {'addon': {'addonid': params['addonid'], 'enabled': self.enabled}}
		if method == 'Settings.GetSettingValue': return {'value': self.skin}
		if method == 'Settings.SetSettingValue': self.skin = params['value']; return True
		raise AssertionError(method)

	def test_keep_dialog_is_answered_yes(self):
		self.assertEqual(fa.apply_action({'type': 'kodi_setting', 'id': 'lookandfeel.skin', 'value': 'skin.dutchtech.fuse.3'}),
			'skin changed to skin.dutchtech.fuse.3')
		self.assertEqual(self.clicks, ['SendClick(10100,11)'])

	def test_unanswered_revert_is_reported(self):
		self.dialog_after = 10 ** 6
		real = self.rpc
		self.rpc = lambda m, p: {'value': 'skin.estuary'} if m == 'Settings.GetSettingValue' and self.ticks > 60 else real(m, p)
		fa._rpc = self.rpc
		with self.assertRaisesRegex(ValueError, 'Kodi kept skin.estuary'):
			fa.apply_action({'type': 'kodi_setting', 'id': 'lookandfeel.skin', 'value': 'skin.dutchtech.fuse.3'})

	def test_disabled_or_missing_skin_is_refused_untouched(self):
		self.enabled = False
		for skin, why in (('skin.arctic.fuse.3', 'disabled'), ('skin.missing', 'not installed'), ('script.evil', 'not a skin')):
			with self.assertRaisesRegex(ValueError, why):
				fa.apply_action({'type': 'kodi_setting', 'id': 'lookandfeel.skin', 'value': skin})
		self.assertEqual(self.skin, 'skin.estuary')

	def test_current_skin_is_left_alone(self):
		self.assertEqual(fa.apply_action({'type': 'kodi_setting', 'id': 'lookandfeel.skin', 'value': 'skin.estuary'}), 'skin already skin.estuary')
		self.assertEqual(self.ticks, 0)

	def test_skin_change_waits_until_nothing_plays(self):
		self.assertTrue(fa._needs_idle({'actions': [{'type': 'kodi_setting', 'id': 'lookandfeel.skin', 'value': 'skin.estuary'}]}))
		self.assertFalse(fa._needs_idle({'actions': [{'type': 'kodi_setting', 'id': 'subtitles.languages', 'value': ['Dutch']}]}))


class CheckInTest(unittest.TestCase):
	def setUp(self):
		self.saved = (fa.family_token, fa._playing, fa.requests)
		self.calls = []
		fa.requests = MagicMock()
		fa.requests.get.side_effect = lambda *a, **k: self.calls.append(a)

	def tearDown(self):
		fa.family_token, fa._playing, fa.requests = self.saved

	def test_unlinked_box_never_calls_out(self):
		fa.family_token = lambda: ''
		self.assertEqual(fa.check_in(), (0, 0))
		self.assertEqual(self.calls, [])

	def test_no_check_in_while_something_plays(self):
		fa.family_token, fa._playing = (lambda: TOKEN), (lambda: True)
		self.assertEqual(fa.check_in(), (0, 0))
		self.assertEqual(self.calls, [])


class LinkDeviceTest(unittest.TestCase):
	"""Link This Device: the owner approves or rejects the code with familyctl on the Mac."""
	NAMES = ('requests', 'get_setting', 'set_setting', 'confirm_dialog', 'ok_dialog', 'notification', 'progress_dialog', 'sleep', 'logger', 'POLL_SECONDS')

	def setUp(self):
		self.saved = {n: getattr(fa, n) for n in self.NAMES}
		self.settings, self.shown, self.posts, self.logs = {}, [], [], []
		self.states = []
		fa.requests = MagicMock()
		def post(url, json=None, timeout=0):
			self.posts.append((url, json))
			return MagicMock(status_code=200, json=lambda: {'code': '123456', 'expires_in': 600})
		def get(url, params=None, timeout=0):
			return MagicMock(json=lambda: self.states.pop(0) if self.states else {'state': 'pending'})
		fa.requests.post.side_effect, fa.requests.get.side_effect = post, get
		fa.get_setting = lambda k, f='': self.settings.get(k.replace('fenlight.', ''), f)
		fa.set_setting = lambda k, v: self.settings.__setitem__(k, v)
		fa.confirm_dialog = lambda **kw: True
		fa.ok_dialog = lambda **kw: self.shown.append(kw.get('text', ''))
		fa.notification = lambda text, time=0: self.shown.append(text)
		dialog = MagicMock()
		dialog.iscanceled.return_value = False
		fa.progress_dialog = lambda heading='': dialog
		fa.sleep, fa.POLL_SECONDS = (lambda ms: None), 0
		fa.logger = lambda h, line: self.logs.append(line)

	def tearDown(self):
		for n, v in self.saved.items(): setattr(fa, n, v)

	def test_only_the_token_hash_is_sent(self):
		self.states = [{'state': 'rejected'}]
		fa.link_device()
		url, body = self.posts[0]
		self.assertTrue(url.endswith('/pair/request'))
		self.assertRegex(body['key_hash'], r'^[0-9a-f]{64}$')
		self.assertEqual(set(body), {'key_hash', 'device', 'platform'})

	def test_rejected_code_says_so_and_saves_nothing(self):
		self.states = [{'state': 'pending'}, {'state': 'rejected'}]
		fa.link_device()
		self.assertEqual(self.settings, {})
		self.assertEqual(self.shown, ['Bas heeft dit koppelverzoek afgewezen.'])
		self.assertIn('Family link not approved | state=rejected', self.logs)

	def test_approved_code_links_the_box(self):
		self.states = [{'state': 'approved', 'name': 'dad_shield', 'url': 'https://example.test/nzbgeek'}]
		fa.link_device()
		token = self.settings['family.token']
		self.assertEqual(self.settings['nzb.newznab.apikey'], token)
		self.assertEqual(self.settings['nzb.newznab.url'], 'https://example.test/nzbgeek')
		self.assertEqual(self.settings['family.name'], 'dad_shield')
		self.assertFalse(any(token in line for line in self.logs), 'the token never reaches the log')
		self.assertEqual(self.posts[0][1]['key_hash'], hashlib.sha256(token.encode()).hexdigest())


class SettingsWindowTest(unittest.TestCase):
	XML = LIB.parent / 'skins/Default/1080i/settings_manager.xml'

	def test_conditions_group_with_square_brackets(self):
		"""Kodi groups conditions with [ ]; '!(' is read as false and hid Link This Device (2.0.182)."""
		import re
		bad = [m.group(0)[:80] for m in re.finditer(r'<visible>[^<]*(?<![A-Za-z.])\((?!\))[^<]*</visible>', self.XML.read_text()) if re.search(r'(^|[!+|\[]\s*)\(', m.group(0)[9:])]
		self.assertEqual(bad, [])

	def test_family_rows_are_there(self):
		text = self.XML.read_text()
		self.assertIn('mode=family.link', text)
		self.assertIn('mode=family.check_in', text)
		self.assertIn('<property name="setting_value">Niet gekoppeld</property>', text)

if __name__ == '__main__':
	unittest.main()
