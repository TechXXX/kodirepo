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
usenet.RELEASED = True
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
# 5b. order: TorBox's cached copy of every indexer release first, then direct streaming for the same releases
from usenet import fen as fen_mod
fen_mod.enabled = lambda: True
items = [{'newznab': True, 'n': 1}, {'n': 'easynews'}, {'newznab': True, 'n': 2}, {'newznab': True, 'n': 3}]
order = [(i.get('n'), i.get('usenet_pass')) for i in src._usenet_passes(items)]
check('cached pass for all 3, Easynews in place, then the direct pass', order == [(1, 'cached'), ('easynews', None), (2, 'cached'), (3, 'cached'), (1, 'direct'), (2, 'direct'), (3, 'direct')], str(order))
fen_mod.enabled = lambda: False
check('direct streaming off: no direct pass, list unchanged', src._usenet_passes(items) == items)
steps = []
src.resolve_usenet_cached = lambda *a: steps.append('cached') or None
src.resolve_usenet_direct = lambda *a: steps.append('direct') or 'http://127.0.0.1:47361/stream/x'
u = src.resolve_internal('tb_cloud', 'R', BASE + '/api?t=get&id=good2&apikey=SECRETKEY', 'usenet_search', 'T')
check('a release picked by hand: cached first, then direct', steps == ['cached', 'direct'] and u, str(steps))
steps.clear(); src.resolve_internal('tb_cloud', 'R', 'x', 'usenet_search', 'T', usenet_pass='cached')
check('cached pass: only the cached step', steps == ['cached'], str(steps))
steps.clear(); src.resolve_internal('tb_cloud', 'R', 'x', 'usenet_search', 'T', usenet_pass='direct')
check('direct pass: only the direct step', steps == ['direct'], str(steps))
src.resolve_usenet_cached = lambda *a: steps.append('cached') or 'https://cdn/x'
steps.clear(); src.resolve_internal('tb_cloud', 'R', 'x', 'usenet_search', 'T')
check('cached copy found: no direct attempt', steps == ['cached'], str(steps))
del src.resolve_usenet_cached, src.resolve_usenet_direct
fen_mod.enabled = lambda: True
one = src._usenet_passes([{'newznab': True, 'n': 1}])
check('a release picked by hand becomes two steps: cached, then direct', [i.get('usenet_pass') for i in one] == ['cached', 'direct'])
fen_mod.enabled = lambda: False
kinds = {
    'torrent': {'scrape_provider': 'external', 'debrid': 'TorBox', 'cache_provider': 'TorBox'},
    'usenet cached': {'scrape_provider': 'tb_cloud', 'direct_debrid_link': 'usenet_search', 'usenet_pass': 'cached'},
    'usenet direct': {'scrape_provider': 'tb_cloud', 'direct_debrid_link': 'usenet_search', 'usenet_pass': 'direct'},
    'usenet cached (direct off)': {'scrape_provider': 'tb_cloud', 'direct_debrid_link': 'usenet_search'},
    'easynews': {'scrape_provider': 'easynews'},
    'own cloud': {'scrape_provider': 'tb_cloud', 'direct_debrid_link': 'usenet'},
}
got = {k: src._source_kind(v, 'TorBox' if k == 'torrent' else '') for k, v in kinds.items()}
check('resolve window labels', got == {'torrent': 'TORBOX CACHED', 'usenet cached': 'TORBOX USENET CACHED', 'usenet direct': 'TORBOX USENET DIRECT',
      'usenet cached (direct off)': 'TORBOX USENET CACHED', 'easynews': 'EASYNEWS', 'own cloud': 'TORBOX CLOUD'}, str(got))
check('every label line has balanced bold tags', all('[/B]' not in l for l in got.values()))

# 6. TorBox refuses any request that carries an indexer key, whatever route it came from
sent = []
class FakeSession:
    def get(self, url, params=None, headers=None, timeout=None): sent.append(('get', url, params)); return MagicMock(json=lambda: {'success': True})
    def post(self, url, params=None, json=None, data=None, files=None, headers=None, timeout=None):
        sent.append(('post', url, params, json, data)); return MagicMock(json=lambda: {'success': True, 'data': {'usenetdownload_id': 7}})
torbox_api.session = FakeSession()
torbox_api.TorBoxAPI.__init__ = lambda self: setattr(self, 'token', 't')
import modules.kodi_utils as ku
real_tb = torbox_api.TorBoxAPI()
keyed = BASE + '/api?t=get&id=good2&apikey=SECRETKEY'
check('add_usenet with a keyed link and no file: refused, nothing sent', real_tb.add_usenet(keyed, 'R') is None and not sent)
check('create_usenet_transfer with a keyed link: refused', real_tb.create_usenet_transfer(keyed, 'R') == '' and not sent)
check('add_magnet with a keyed link: refused', real_tb.add_magnet(keyed) is None and not sent)
check('cache check with a keyed link: refused', real_tb.check_cache([keyed]) is None and not sent)
check('any GET with a keyed link: refused', real_tb._get('usenet/requestdl', data={'link': keyed.upper()}) is None and not sent)
real_tb.add_usenet(keyed, 'R', NZB)
check('the NZB file upload still goes through, without the link', len(sent) == 1 and 'SECRETKEY' not in repr(sent[-1]))
# 7. a row's hash is never the keyed link
from scrapers import tb_cloud
row_src = tb_cloud.source(); row_src.scrape_results = []; row_src.usenet_only, row_src.force_usenet_search = True, False
row_src.media_type, row_src.title, row_src.year, row_src.imdb_id, row_src.tvdb_id, row_src.season, row_src.episode = 'movie', 'X', 2026, 'tt1', '', None, None
newznab_api.NewznabAPI.search = lambda self, *a: [{'title': 'X.2026.1080p.WEB-DL-GRP', 'nzb': keyed, 'size': 1}]
CACHE.clear(); PROPS.clear()
row_src._scrape_newznab_usenet_search()
row = row_src.scrape_results[0] if row_src.scrape_results else {}
check('NZBGeek row without a guid: hash is a digest, not the link', row and 'apikey' not in row['hash'] and row['hash'].startswith('nzb:'))
# 8. Fen's logger masks any API key before it reaches kodi.log
logged = []
ku.log = lambda text, level=1: logged.append(text)
ku.logger('Fen Light Patched', 'requests error ... url: /api?t=get&id=1&apikey=SECRETKEY&o=xml')
check('logger masks apikey= values', logged and 'SECRETKEY' not in logged[-1] and 'apikey=***' in logged[-1])
check('API key never in the log', not any('SECRETKEY' in l for l in LOGS))
print('ALL OK' if ok else 'SOME FAILED')
