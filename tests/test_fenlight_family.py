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
		for ok in ('UpdateAddonRepos', 'UpdateLocalAddons', 'ReloadSkin', 'ReloadSkin()', 'RestartApp', 'InstallAddon(plugin.video.fenlight.patched)'):
			self.assertTrue(fa.BUILTINS.match(ok), ok)
		for bad in ('RunScript(evil.py)', 'System.Exec(sh)', 'InstallAddon(x);RunScript(y)', 'UpdateAddonRepos;Quit', 'ActivateWindow(10000)'):
			self.assertFalse(fa.BUILTINS.match(bad), bad)

	def test_unknown_action_is_an_error(self):
		with self.assertRaises(ValueError):
			fa.apply_action({'type': 'shell', 'command': 'rm -rf /'})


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
