"""Checks for tests/test_newznab_safety.py, run in a child process because they replace Kodi modules.

Usage: python3 tests/newznab_safety_checks.py <plugin.video.fenlight.patched/resources/lib>
"""
import sys, os, time, threading, tempfile, gzip
from unittest.mock import MagicMock
from http.server import BaseHTTPRequestHandler, HTTPServer
for m in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'): sys.modules[m] = MagicMock()
sys.path.insert(0, sys.argv[1])
REQUESTS = []
NZB = b'<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><file subject="x"><segments><segment bytes="1" number="1">a@b</segment></segments></file></nzb>'
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        REQUESTS.append(self.path)
        if 'flagged' in self.path or 't=movie' in self.path:
            body = b'<?xml version="1.0"?><error code="106" description="Account flagged"/>'
        else: body = NZB
        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
srv = HTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d' % srv.server_port
SETTINGS = {'fenlight.nzb.newznab.enabled': 'true', 'fenlight.nzb.newznab.url': BASE, 'fenlight.nzb.newznab.apikey': 'SECRETKEY'}
PROPS, CACHE, LOGS = {}, {}, []
import usenet
usenet.RELEASED = True   # the indexer is unreleased (hidden, off); its safety code is still checked here
from apis import newznab_api
newznab_api.get_setting = lambda k, f='': SETTINGS.get(k, f)
newznab_api.get_property = lambda k: PROPS.get(k, '')
newznab_api.set_property = lambda k, v: PROPS.__setitem__(k, v)
newznab_api.logger = lambda h, l: LOGS.append(l)
import caches.main_cache as mc
class FakeCache:
    def get(self, k): return CACHE.get(k)
    def set(self, k, v, expiration=24): CACHE[k] = v
mc.main_cache = FakeCache()
from usenet import fen
tmp = tempfile.mkdtemp(); fen.nzb_dir = lambda: tmp; fen._log = lambda l: LOGS.append(l)
ok = True
def check(label, cond, extra=''):
    global ok; ok &= bool(cond); print('%-4s %s %s' % ('OK' if cond else 'FAIL', label, extra))

api = newznab_api.NewznabAPI()
check('indexer owns its own NZB links', api.owns(BASE + '/api?t=get&id=1&apikey=SECRETKEY'))
# 1. a search answered with 106 pauses everything for a day, also after a restart (window property gone)
REQUESTS.clear()
res = api.search('movie', 'X', 2026, 'tt1234567')
check('search answered 106 returns nothing', res == [])
check('106 pauses the indexer', api.resting())
until = float(CACHE.get('newznab_rest_%s' % api.label) or 0)
check('pause lasts about a day and is stored to survive a restart', 86000 < until - time.time() < 86500, '(%.0f s)' % (until - time.time()))
PROPS.clear()
check('still paused after a restart', newznab_api.NewznabAPI().resting())
n = len(REQUESTS)
newznab_api.NewznabAPI().search('movie', 'Y', 2026, 'tt7654321')
check('no search request while paused', len(REQUESTS) == n, '(%d request(s) total)' % len(REQUESTS))
p = fen.fetch_nzb(BASE + '/api?t=get&id=good1&apikey=SECRETKEY')
check('no NZB download while paused', p is None and len(REQUESTS) == n)
# 2. an NZB download answered with 106 also pauses
CACHE.clear(); PROPS.clear(); REQUESTS.clear()
p = fen.fetch_nzb(BASE + '/api?t=get&id=flagged&apikey=SECRETKEY')
check('NZB download answered 106 returns nothing', p is None)
check('...and pauses the indexer for a day', newznab_api.NewznabAPI().resting() and float(CACHE.get('newznab_rest_%s' % api.label, 0)) - time.time() > 86000)
CACHE.clear(); PROPS.clear(); REQUESTS.clear()
p1 = fen.fetch_nzb(BASE + '/api?t=get&id=good2&apikey=SECRETKEY'); p2 = fen.fetch_nzb(BASE + '/api?t=get&id=good2&apikey=SECRETKEY')
check('same NZB twice = one download', p1 and p1 == p2 and len(REQUESTS) == 1)
check('read_nzb returns the NZB bytes from disk', fen.read_nzb(BASE + '/api?t=get&id=good2&apikey=SECRETKEY') == NZB and len(REQUESTS) == 1)
# 3. TorBox gets the file, never the keyed link
from apis import torbox_api
posts = []
tb = torbox_api.TorBoxAPI.__new__(torbox_api.TorBoxAPI); tb.token = 't'
tb._post = lambda url, params=None, json=None, data=None, files=None: posts.append((url, dict(data or {}), files)) or {'success': True, 'data': {'usenetdownload_id': 5}}
tb.add_usenet(BASE + '/api?t=get&id=good2&apikey=SECRETKEY', 'Some.Release', NZB)
url, data, files = posts[-1]
check('upload sends the NZB as a file', files and files['file'][1] == NZB)
check('upload sends no link and no API key', 'link' not in data and 'SECRETKEY' not in repr(data))
tb.add_usenet('https://torbox.example/nzb/abc', 'Other.Release')
check('a TorBox-own link (AIOStreams) still goes as a link', posts[-1][1].get('link') == 'https://torbox.example/nzb/abc' and not posts[-1][2])
# 4. resolve_internal: keyed link -> upload; no NZB -> no TorBox call at all
from modules import sources as S
src = S.Sources.__new__(S.Sources)
src.resolve_usenet_direct = lambda *a: None
calls = []
class FakeTB:
    def resolve_usenet_search(self, link, name, title, season, episode, premiered=None, nzb_bytes=None):
        calls.append((link, nzb_bytes)); return 'https://cdn/x'
src.debrid_importer = lambda p: FakeTB
S.logger = lambda h, l: LOGS.append(l)
CACHE.clear(); PROPS.clear()
u = src.resolve_internal('tb_cloud', 'Some.Release', BASE + '/api?t=get&id=good2&apikey=SECRETKEY', 'usenet_search', 'T')
check('fallback uploads the NZB to TorBox', u and calls[-1][1] == NZB)
CACHE.clear(); PROPS.clear(); calls.clear()
u = src.resolve_internal('tb_cloud', 'Bad.Release', BASE + '/api?t=get&id=flagged&apikey=SECRETKEY', 'usenet_search', 'T')
check('NZB refused -> TorBox not asked, link not passed on', u is None and calls == [])
# 5. cap
items = [{'newznab': True, 'n': i} for i in range(20)] + [{'newznab': False, 'n': 'torrent'}]
kept = src._cap_newznab_attempts(items)
check('one play tries at most 3 NZBGeek releases', sum(1 for i in kept if i.get('newznab')) == 3 and kept[-1]['n'] == 'torrent')
check('API key never in the log', not any('SECRETKEY' in l for l in LOGS))
print('ALL OK' if ok else 'SOME FAILED')
