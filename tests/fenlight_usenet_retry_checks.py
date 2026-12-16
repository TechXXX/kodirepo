"""Checks for tests/test_fenlight_usenet_retry.py, run in a child process because they replace Kodi modules.

Usage: python3 tests/fenlight_usenet_retry_checks.py <plugin.video.fenlight.patched/resources/lib>
"""
import sys
from unittest.mock import MagicMock
for m in ('xbmc', 'xbmcgui', 'xbmcaddon', 'xbmcvfs', 'xbmcplugin'): sys.modules[m] = MagicMock()
sys.path.insert(0, sys.argv[1])
import usenet
from modules import settings, sources as S
from usenet import fen
from apis import newznab_api

SET = {}
def get_setting(k, f=None): return SET.get(k, f)
settings.get_setting = get_setting
newznab_api.get_setting = get_setting
fen._setting = lambda k, f='': SET.get('fenlight.%s' % k, f)
fen.credentials = lambda: ('user', 'pass')
settings.enabled_debrids_check = lambda d: d == 'tb'
ok = True
def check(label, got, want):
    global ok; good = got == want; ok &= good
    print('%-4s %-66s %s' % ('OK' if good else 'FAIL', label, got))
def base(**kw):
    SET.clear()
    SET.update({'fenlight.provider.easynews': 'true', 'fenlight.easynews_user': 'u', 'fenlight.easynews_password': 'p',
                'fenlight.easynews.usenet_only': 'true', 'fenlight.provider.external': 'true',
                'fenlight.nzb.newznab.enabled': 'false', 'fenlight.nzb.newznab.apikey': 'k', 'fenlight.tb.nntp.enabled': 'true'})
    SET.update(kw)

# 1. Released: NZBGeek through TorBox joins Scrape Usenet and the retry only when switched on with a key
NZB_ON = {'fenlight.nzb.newznab.enabled': 'true'}
base()
check('release flag is on', usenet.RELEASED, True)
check('NZBGeek off while its switch is off', newznab_api.NewznabAPI().enabled(), False)
check('NZBGeek switched off: Easynews only', settings.usenet_scrapers(), ['easynews'])
base(**NZB_ON)
check('NZBGeek on with a key', newznab_api.NewznabAPI().enabled(), True)
check('Scrape Usenet and the retry: Easynews and TorBox+NZBGeek', settings.usenet_scrapers(), ['easynews', 'tb_cloud'])
base(**dict(NZB_ON, **{'fenlight.nzb.newznab.apikey': ''}))
check('NZBGeek on without a key: not used', settings.newznab_usenet_available(), False)
base(**{'fenlight.provider.easynews': 'false'})
check('Easynews and NZBGeek off: no Usenet at all', settings.usenet_scrapers(), [])
check('Easynews and NZBGeek off: no Scrape Usenet item', settings.usenet_scrape_available(), False)
base(**dict(NZB_ON, **{'fenlight.provider.easynews': 'false'}))
check('Easynews off, NZBGeek on: TorBox+NZBGeek only', settings.usenet_scrapers(), ['tb_cloud'])
check('Easynews off, NZBGeek on: Scrape Usenet item shown', settings.usenet_scrape_available(), True)

# 2. The retry, for "no results" and for "nothing would play"
def make_src(**kw):
    src = S.Sources.__new__(S.Sources)
    src.auto_tb_usenet_search, src.rescrape_with_tb_usenet_search, src.usenet_only = 1, False, False
    src.meta, src.media_type, src.background, src.orig_results = {'rootname': 'X'}, 'movie', False, []
    src.rescrape_with_all = src.rescrape_with_episode_group = True
    src.disabled_ext_ignored, src.prescrape, src.cancel_all_playback, src.resolve_dialog_made = True, False, True, True
    src.auto_rescrape_with_all, src.active_external, src.auto_episode_group = 0, False, 0
    src.make_search_info = lambda: None
    src._kill_progress_dialog = lambda: None
    src.seen = {}
    src.get_sources = lambda: src.seen.setdefault('scrapers', list(src.active_internal_scrapers))
    src._no_results = lambda: src.seen.setdefault('scrapers', 'no retry')
    for k, v in kw.items(): setattr(src, k, v)
    return src
S.logger = lambda *a: None
base(); src = make_src(); src._process_post_results()
check('no results: retry searches Easynews', src.seen.get('scrapers'), ['easynews'])
base(**{'fenlight.easynews.usenet_only': 'false'}); src = make_src(); src._process_post_results()
check('no results, Easynews already in the scrape: no retry', src.seen.get('scrapers'), 'no retry')
base(**NZB_ON); src = make_src(); src._process_post_results()
check('no results, NZBGeek on: retry searches Easynews and TorBox+NZBGeek', src.seen.get('scrapers'), ['easynews', 'tb_cloud'])
base(**dict(NZB_ON, **{'fenlight.provider.easynews': 'false'})); src = make_src(); src._process_post_results()
check('no results, only NZBGeek: retry searches TorBox+NZBGeek', src.seen.get('scrapers'), ['tb_cloud'])
base(**dict(NZB_ON, **{'fenlight.easynews.usenet_only': 'false'})); src = make_src(); src._process_post_results()
check('no results, Easynews in the scrape: retry with TorBox+NZBGeek only', src.seen.get('scrapers'), ['tb_cloud'])
base(); src = make_src(auto_tb_usenet_search=0); src._process_post_results()
check('no results, retry set to Off: no retry', src.seen.get('scrapers'), 'no retry')
base(); src = make_src()
check('nothing played: Easynews searched', (src._retry_usenet_after_failed_playback(), src.seen.get('scrapers'), src.cancel_all_playback), (True, ['easynews'], False))
base(); src = make_src(); src._retry_usenet_after_failed_playback(); src2 = src
check('...only once per playback', src2._retry_usenet_after_failed_playback(), False)
base(); src = make_src(prescrape=True)
check('nothing played after a prescrape: full scrape first, no Usenet yet', (src._retry_usenet_after_failed_playback(), src.cancel_all_playback), (False, True))
base(); src = make_src(usenet_only=True)
check('nothing played from Scrape Usenet itself: no retry', src._retry_usenet_after_failed_playback(), False)
base(**{'fenlight.provider.easynews': 'false'}); src = make_src()
check('nothing played, no Easynews: old behaviour kept', (src._retry_usenet_after_failed_playback(), src.cancel_all_playback), (False, True))

# 3. play_file: every source failed vs. cancelled
class Dialog:
    def __init__(self, cancel): self.cancel = cancel
    def reset_is_cancelled(self): pass
    def update_resolver(self, **k): pass
    def busy_spinner(self, *a): pass
    def iscanceled(self): return self.cancel
    def close(self): pass
def run_play(cancel):
    base()
    src = make_src(cancel_all_playback=False)
    src.limit_resolve, src.background = True, False
    src.progress_dialog, src.resolve_dialog_made = Dialog(cancel), True
    src.continue_resolve_check = lambda: True
    src.get_playback_percent = lambda: 0.0
    src.resolve_sources = lambda item: None
    src.playback_failed_action = lambda: src.seen.setdefault('scrapers', 'failed action')
    S.hide_busy_dialog = lambda: None; S.sleep = lambda ms: None; S.source_display_name = lambda i: 'x'
    S.xbmc_monitor = lambda: MagicMock(abortRequested=lambda: False)
    S.FenLightPlayer = MagicMock
    src._sports_event_autoplay_choice = lambda r: None
    item = {'scrape_provider': 'external', 'debrid': 'TorBox', 'quality': '1080p', 'size_label': '1 GB', 'extraInfo': '', 'name': 'x', 'cache_provider': 'TorBox'}
    src.play_file([item])
    return src.seen.get('scrapers')
check('play_file: the only source would not resolve -> Easynews retry', run_play(cancel=False), ['easynews'])
check('play_file: cancelled by the viewer -> no Usenet', run_play(cancel=True), 'failed action')
print('ALL OK' if ok else 'SOME FAILED')
