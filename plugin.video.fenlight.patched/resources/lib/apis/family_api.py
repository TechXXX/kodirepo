# -*- coding: utf-8 -*-
"""Link this device to the DutchTech family Usenet indexer proxy.

Fen makes a random token here and sends only its sha256 with the device name. The
server answers with a 6-digit code, shown on screen; the owner approves that code on the
server. After approval Fen saves the proxy address and the token as its Newznab indexer.
Nothing is sent until the user chooses Link This Device, and the token never leaves this
device except in its own requests to the family server.

Remote control: a linked device checks in now and then (FamilyCheckIn in service.py).
The server hands over commands queued for it; Fen runs one only when it is signed by the
owner's key (FAMILY_PUBLIC_KEY, Ed25519; the private key is on the owner's Mac, never on
the server), names this device's own token, has not expired and was not run before. Each
result goes back to the server. Playback is never interrupted: the automatic check-in
skips while something plays and tries again ten minutes later, and a command that would
restart Kodi or reload the skin waits until nothing plays even when asked for by hand.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import requests
import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs
from caches.settings_cache import get_setting, set_setting
from modules.kodi_utils import logger, sleep, progress_dialog, ok_dialog, confirm_dialog, notification

FAMILY_URL = 'https://basaio.duckdns.org/family'
FAMILY_PUBLIC_KEY = bytes.fromhex('230cd425e3bbf3c1120d063fad21f1ba4fd2fbf31268b38f338e81589bee17ab')
POLL_SECONDS = 4
CHECK_IN_SECONDS = 3 * 3600
PLAYING_RETRY_SECONDS = 600
timeout = 15
empty = ('', 'empty_setting', None)
# Skin switches (e.g. the skin's Autoscroll labels) can only be set with Skin.SetBool; plain
# names and true/false only, so no Kodi condition or second command can ride along.
BUILTINS = re.compile(r'^(UpdateAddonRepos|UpdateLocalAddons|ReloadSkin(\(\))?|RestartApp|InstallAddon\([a-z0-9._-]{1,80}\)'
	r'|Skin\.SetBool\([A-Za-z0-9._-]{1,80}(,(true|false))?\)|Skin\.Reset\([A-Za-z0-9._-]{1,80}\))$')
WAIT_FOR_IDLE = re.compile(r'^(ReloadSkin|RestartApp)')
SKIN_SETTING, SKIN_NAME = 'lookandfeel.skin', re.compile(r'^skin\.[a-z0-9._-]{1,80}$')
KEEP_DIALOG, KEEP_YES = 10100, 11
_REBUILD = []


def _platform():
	for name in ('Android', 'OSX', 'IOS', 'TVOS', 'Windows', 'Linux'):
		if xbmc.getCondVisibility('System.Platform.%s' % name): return name.lower()
	return 'kodi'


def _device():
	return xbmc.getInfoLabel('System.FriendlyName') or 'Kodi'


def link_device():
	if get_setting('fenlight.nzb.newznab.url', '').startswith(FAMILY_URL.rsplit('/', 1)[0]) and get_setting('fenlight.nzb.newznab.apikey', ''):
		if not confirm_dialog(heading='Apparaat koppelen', text='Dit apparaat is al gekoppeld. Opnieuw koppelen met een nieuwe sleutel?', ok_label='Opnieuw koppelen', cancel_label='Annuleren'):
			return
	elif not confirm_dialog(heading='Apparaat koppelen',
			text='Hiermee vraag je Bas om [B]%s[/B] te koppelen. Er verschijnt een code op het scherm: geef die door aan Bas. Na goedkeuring stelt dit apparaat zichzelf in. Doorgaan?' % _device(),
			ok_label='Doorgaan', cancel_label='Annuleren'):
		return
	token = secrets.token_urlsafe(24)
	key_hash = hashlib.sha256(token.encode()).hexdigest()
	try:
		response = requests.post('%s/pair/request' % FAMILY_URL, json={'key_hash': key_hash, 'device': _device(), 'platform': _platform()}, timeout=timeout)
		answer = response.json()
	except Exception as e:
		logger('Fen Light Patched', 'Family link request failed | error=%s' % type(e).__name__)
		return ok_dialog(heading='Apparaat koppelen', text='Kan de server van Bas niet bereiken (%s). Probeer het later opnieuw.' % type(e).__name__)
	code = answer.get('code') if response.status_code == 200 else None
	if not code:
		return ok_dialog(heading='Apparaat koppelen', text='De server van Bas weigert: %s' % answer.get('error', 'HTTP %s' % response.status_code))
	logger('Fen Light Patched', 'Family link requested | code=%s | device=%s' % (code, _device()))
	expires = time.time() + int(answer.get('expires_in', 600))
	content = '[CR]Geef deze code door aan Bas:[CR][CR][B][COLOR dodgerblue]%s %s[/COLOR][/B][CR][CR]Dit venster sluit vanzelf zodra Bas het apparaat heeft goedgekeurd.' % (code[:3], code[3:])
	dialog = progress_dialog('Apparaat koppelen')
	dialog.update(content, 0)
	state, result, cancelled = 'pending', {}, False
	try:
		while state == 'pending' and time.time() < expires:
			if dialog.iscanceled():
				cancelled = True
				break
			sleep(POLL_SECONDS * 1000)
			try:
				result = requests.get('%s/pair/status' % FAMILY_URL, params={'key_hash': key_hash}, timeout=timeout).json()
				state = result.get('state', 'pending')
			except Exception: pass
			dialog.update(content, int(100 * (1 - max(0, expires - time.time()) / 600)))
	finally:
		try: dialog.close()
		except: pass
	if state != 'approved':
		if state == 'pending': state = 'cancelled' if cancelled else 'expired'
		logger('Fen Light Patched', 'Family link not approved | state=%s' % state)
		if state == 'expired': ok_dialog(heading='Apparaat koppelen', text='De code is niet binnen 10 minuten goedgekeurd. Kies opnieuw Apparaat koppelen voor een nieuwe code.')
		elif state == 'rejected': ok_dialog(heading='Apparaat koppelen', text='Bas heeft dit koppelverzoek afgewezen.')
		return
	set_setting('nzb.newznab.url', result.get('url') or FAMILY_URL.rsplit('/', 1)[0] + '/nzbgeek')
	set_setting('nzb.newznab.apikey', token)
	set_setting('nzb.newznab.enabled', 'true')
	set_setting('family.token', token)
	set_setting('family.name', result.get('name', ''))
	logger('Fen Light Patched', 'Family link approved | name=%s' % result.get('name', ''))
	notification('Gekoppeld als %s: Usenet staat klaar' % result.get('name', 'dit apparaat'), 5000)


# ------------------------------------------------------------------ remote control
def family_token():
	"""This device's family token; a device linked before 2.0.182 kept it only as its indexer key."""
	token = get_setting('fenlight.family.token', '')
	if token not in empty: return token
	if get_setting('fenlight.nzb.newznab.url', '').startswith(FAMILY_URL.rsplit('/', 1)[0]):
		token = get_setting('fenlight.nzb.newznab.apikey', '')
		if token not in empty:
			set_setting('family.token', token)
			return token
	return ''


def _done_path():
	return xbmcvfs.translatePath('special://profile/addon_data/plugin.video.fenlight.patched/family_done.json')


def _load_done():
	try:
		with open(_done_path()) as fh: data = json.load(fh)
		now = time.time()
		return {k: v for k, v in data.items() if v > now - 86400}
	except Exception: return {}


def _save_done(done):
	try:
		path = _done_path()
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path + '.tmp', 'w') as fh: json.dump(done, fh)
		os.replace(path + '.tmp', path)
	except Exception as e: logger('Fen Light Patched', 'Family command list not saved | error=%s' % type(e).__name__)


def _rpc(method, params):
	result = json.loads(xbmc.executeJSONRPC(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})))
	if 'error' in result: raise ValueError(result['error'].get('message', 'refused'))
	return result.get('result')


def _playing():
	try: return xbmc.Player().isPlaying()
	except Exception: return False


def open_command(envelope, token):
	"""The command's payload when it may run here, else (None, reason)."""
	try:
		raw = base64.b64decode(envelope['payload'], validate=True)
		sig = base64.b64decode(envelope['sig'], validate=True)
	except Exception: return None, 'unreadable'
	from modules.ed25519 import verify
	if not verify(FAMILY_PUBLIC_KEY, raw, sig): return None, 'bad signature'
	try: payload = json.loads(raw)
	except Exception: return None, 'unreadable payload'
	now = time.time()
	if payload.get('v') != 1: return None, 'unknown version'
	if payload.get('id') != envelope.get('id'): return None, 'id mismatch'
	if not secrets.compare_digest(str(payload.get('target', '')), hashlib.sha256(token.encode()).hexdigest()): return None, 'meant for another device'
	if not isinstance(payload.get('expires'), int) or payload['expires'] < now: return None, 'expired'
	if not isinstance(payload.get('issued'), int) or payload['issued'] > now + 86400: return None, 'issued in the future'
	if not isinstance(payload.get('actions'), list) or not payload['actions']: return None, 'no actions'
	return payload, ''


def apply_action(action):
	kind = action.get('type')
	if kind == 'fen_setting':
		set_setting(str(action['id']), str(action['value']))
		return 'Fen setting %s changed' % action['id']
	if kind == 'kodi_setting':
		if str(action['id']) == SKIN_SETTING: return _set_skin(str(action['value']))
		_rpc('Settings.SetSettingValue', {'setting': str(action['id']), 'value': action['value']})
		return 'Kodi setting %s changed' % action['id']
	if kind == 'addon_setting':
		xbmcaddon.Addon(str(action['addon'])).setSetting(str(action['id']), str(action['value']))
		return '%s setting %s changed' % (action['addon'], action['id'])
	if kind == 'addon_enabled':
		_rpc('Addons.SetAddonEnabled', {'addonid': str(action['addon']), 'enabled': bool(action['enabled'])})
		return '%s %s' % (action['addon'], 'enabled' if action['enabled'] else 'disabled')
	if kind == 'builtin':
		command = str(action.get('command', ''))
		if not BUILTINS.match(command): raise ValueError('builtin not allowed: %s' % command[:60])
		xbmc.executebuiltin(command)
		return 'ran %s' % command
	if kind == 'upload_log':
		xbmc.executebuiltin('RunPlugin(plugin://service.kodilog.uploader/?action=upload_now)')
		return 'log upload started'
	if kind == 'notify':
		notification(str(action.get('text', ''))[:200], 8000)
		return 'message shown'
	if kind == 'skin_widget':
		from apis import family_widgets
		note, changed = family_widgets.apply(action)
		if changed: _REBUILD.append(True)
		return note
	raise ValueError('unknown action %s' % str(kind)[:40])


def _set_skin(skin):
	"""Switch skins and answer Kodi's "keep this change?" with Yes: nobody is at the TV, and left
	unanswered Kodi goes back to the old skin after 10 seconds. A skin that is missing or disabled is
	refused, because Kodi would load Estuary instead."""
	if not SKIN_NAME.match(skin): raise ValueError('not a skin: %s' % skin[:60])
	try: enabled = _rpc('Addons.GetAddonDetails', {'addonid': skin, 'properties': ['enabled']})['addon'].get('enabled')
	except Exception: raise ValueError('%s is not installed' % skin)
	if not enabled: raise ValueError('%s is disabled' % skin)
	if (_rpc('Settings.GetSettingValue', {'setting': SKIN_SETTING}) or {}).get('value') == skin: return 'skin already %s' % skin
	_rpc('Settings.SetSettingValue', {'setting': SKIN_SETTING, 'value': skin})
	for _ in range(60):
		sleep(250)
		if xbmcgui.getCurrentWindowDialogId() == KEEP_DIALOG:
			xbmc.executebuiltin('SendClick(%d,%d)' % (KEEP_DIALOG, KEEP_YES))
			break
	for _ in range(20):
		sleep(250)
		if xbmcgui.getCurrentWindowDialogId() != KEEP_DIALOG: break
	now = (_rpc('Settings.GetSettingValue', {'setting': SKIN_SETTING}) or {}).get('value')
	if now != skin: raise ValueError('Kodi kept %s' % now)
	return 'skin changed to %s' % skin


def _needs_idle(payload):
	"""Restarts, skin reloads, skin changes and widget changes (which rebuild the skin) wait until nothing plays."""
	return any((a.get('type') == 'builtin' and WAIT_FOR_IDLE.match(str(a.get('command', ''))))
		or (a.get('type') == 'kodi_setting' and str(a.get('id')) == SKIN_SETTING)
		or (a.get('type') == 'skin_widget' and a.get('op') != 'list') for a in payload['actions'] if isinstance(a, dict))


def check_in(manual=False):
	"""Fetch, check and run this device's commands; report each result. Returns (ran, waiting)."""
	token = family_token()
	if not token:
		if manual: ok_dialog(heading='Familie van Bas', text='Dit apparaat is nog niet gekoppeld: kies eerst Apparaat koppelen.')
		return 0, 0
	if not manual and _playing(): return 0, 0
	headers = {'X-Family-Token': token, 'X-Fen-Version': xbmcaddon.Addon('plugin.video.fenlight.patched').getAddonInfo('version')}
	try:
		answer = requests.get('%s/inbox' % FAMILY_URL, headers=headers, timeout=timeout).json()
	except Exception as e:
		logger('Fen Light Patched', 'Family check-in failed | error=%s' % type(e).__name__)
		if manual: ok_dialog(heading='Familie van Bas', text='Kan de server van Bas niet bereiken (%s).' % type(e).__name__)
		return 0, 0
	if answer.get('error'):
		logger('Fen Light Patched', 'Family check-in refused | error=%s' % answer['error'])
		if manual: ok_dialog(heading='Familie van Bas', text='De server van Bas weigert: %s' % answer['error'])
		return 0, 0
	if answer.get('name') and answer['name'] != get_setting('fenlight.family.name', ''): set_setting('family.name', answer['name'])
	done, ran, waiting, changed = _load_done(), 0, 0, []
	for envelope in answer.get('commands') or []:
		if not isinstance(envelope, dict) or not envelope.get('id'): continue
		cid = str(envelope['id'])[:64]
		if cid in done:
			results = [{'ok': True, 'note': 'already done'}]
		else:
			payload, reason = open_command(envelope, token)
			if not payload:
				logger('Fen Light Patched', 'Family command refused | id=%s | reason=%s' % (cid, reason))
				results = [{'ok': False, 'note': 'refused: %s' % reason}]
			elif _needs_idle(payload) and _playing():
				waiting += 1
				continue
			else:
				results = []
				del _REBUILD[:]
				for action in payload['actions']:
					try: results.append({'ok': True, 'note': apply_action(action)})
					except Exception as e: results.append({'ok': False, 'note': '%s: %s' % (type(e).__name__, str(e)[:120])})
				if _REBUILD:
					from apis import family_widgets
					family_widgets.rebuild()
				done[cid] = time.time()
				_save_done(done)
				ran += 1
				if not payload.get('quiet'): changed.append(cid)
				logger('Fen Light Patched', 'Family command ran | id=%s | ok=%d/%d' % (cid, sum(r['ok'] for r in results), len(results)))
		try: requests.post('%s/report' % FAMILY_URL, headers=headers, json={'id': cid, 'results': results}, timeout=timeout)
		except Exception as e: logger('Fen Light Patched', 'Family report failed | id=%s | error=%s' % (cid, type(e).__name__))
	if changed: notification('Instellingen bijgewerkt', 5000)
	if manual and not ran: notification('Geen nieuwe instellingen%s' % (' (%d wacht tot het afspelen stopt)' % waiting if waiting else ''), 4000)
	return ran, waiting
