"""P1 C4-C9 回归：跨季、待转存重试、首次设置、编辑保设置、
立即追更、最新集超限改选。全部模拟，断言请求次数/请求体。
运行：python3 -m unittest discover -s tests -v
"""
import importlib.util
import json
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('ttd_chase_desk_plugin_p1',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
DISK_LABEL = {'115': '115 网盘', 'guangya': '光鸭云盘', '123': '123 云盘'}


class FakeResp:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def sub(sid=1, **kw):
    s = {'id': sid, 'title': '测试剧', 'enabled': True,
         'target_provider': '115', 'tmdb_id': 100 + sid,
         'media_type': 'tv', 'interval_minutes': 360,
         'rules': [{'target_provider': '115', 'enabled': True,
                    'max_points': 10,
                    'preferences': {'max_points': 10}}]}
    s.update(kw)
    return s


def tg_cand(cid, status, season, ep, price=0, target='115'):
    cand = {'source': 're0', 'provider': target, 'target_provider': target,
            'slug': 'r%d' % cid, 'share_url': 'https://115.com/s/r%d' % cid,
            'unlock_points': price, 'episode_end': ep}
    if season is not None:
        cand['season'] = season
    return {'id': cid, 'subscription_id': 1, 'status': status,
            'candidate': cand}


class TgCase(unittest.TestCase):
    def run_chase(self, subs, cands, data_dir=None, run_due_fail=False,
                  params_extra=None):
        self.transfers = []
        self.urls = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            self.urls.append(url)
            if url.endswith('/run'):
                if run_due_fail:
                    return FakeResp({'success': False,
                                     'message': '到期检索炸了'})
                return FakeResp({'success': True})
            if '/subscriptions/' in url and '/candidates' not in url:
                return FakeResp({'success': True})
            if '/candidates' in url:
                return FakeResp({'data': cands})
            if url.endswith('/subscriptions'):
                return FakeResp({'data': subs})
            if url.endswith('/resources/transfer'):
                self.transfers.append(json.loads(req.data.decode()))
                return FakeResp({'message': '已转存'})
            raise AssertionError('unexpected url ' + url)

        params = {'token': 't', 'hdhaven_enabled': False}
        params.update(params_extra or {})
        if data_dir:
            with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
                return plugin.chase_fix(params, {'data_dir': data_dir})
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
                return plugin.chase_fix(params, {'data_dir': td})


class TestC4CrossSeasonTg(TgCase):
    def test_s2e1_not_blocked_by_s1e24(self):
        msg = self.run_chase([sub()], [
            tg_cand(1, 'transferred', 1, 24),
            tg_cand(2, 'skipped', 2, 1)])
        self.assertEqual(1, len(self.transfers), msg)
        self.assertEqual(2, self.transfers[0]['candidate_item_id'])

    def test_same_season_duplicate_blocked(self):
        msg = self.run_chase([sub()], [
            tg_cand(1, 'transferred', 2, 1),
            tg_cand(2, 'skipped', 2, 1)])
        self.assertEqual([], self.transfers, msg)

    def test_unknown_season_history_independent(self):
        # 旧记录季号未知独立存放，不归入当前季挡 S02E01
        msg = self.run_chase([sub()], [
            tg_cand(1, 'transferred', None, 24),
            tg_cand(2, 'skipped', 2, 1)])
        self.assertEqual(1, len(self.transfers), msg)
        # 已知季进度也不挡季号未知候选（独立桶）
        msg = self.run_chase([sub()], [
            tg_cand(1, 'transferred', 1, 24),
            tg_cand(2, 'skipped', None, 1)])
        self.assertEqual(1, len(self.transfers), msg)

    def test_multi_disk_same_episode_both(self):
        s = sub(rules=[{'target_provider': '115', 'enabled': True},
                       {'target_provider': 'guangya', 'enabled': True}])
        msg = self.run_chase([s], [
            tg_cand(1, 'transferred', 1, 24, target='115'),
            tg_cand(2, 'skipped', 2, 1, target='115'),
            tg_cand(3, 'skipped', 2, 1, target='guangya')])
        self.assertEqual(2, len(self.transfers), msg)
        self.assertEqual({'115', 'guangya'},
                         {t['target_provider'] for t in self.transfers})

    def test_changed_season_uses_new_season_progress(self):
        s = sub(metadata={'season': 2})
        msg = self.run_chase([s], [
            tg_cand(1, 'transferred', 1, 24),
            tg_cand(2, 'skipped', 2, 1),
            tg_cand(3, 'skipped', 1, 25)])
        self.assertEqual(1, len(self.transfers), msg)
        self.assertEqual(2, self.transfers[0]['candidate_item_id'])

    def test_progress_survives_candidate_history_truncation(self):
        with tempfile.TemporaryDirectory() as td:
            self.run_chase([sub()], [tg_cand(1, 'transferred', 2, 5)],
                           data_dir=td)
            self.assertEqual([], self.transfers)
            # 已转记录掉出最近 200 条，只剩同集 skipped 候选
            msg = self.run_chase([sub()], [tg_cand(2, 'skipped', 2, 5)],
                                 data_dir=td)
            self.assertEqual([], self.transfers, msg)


# ---------------- 栖影 ----------------

def haven_row(slug, season, ep, price=5, **kw):
    row = {'provider': '115', 'episode_end': ep, 'slug': slug,
           'title': '测试剧', 'resolution': ['1080p'],
           'unlock_points': price, 'user': {'nickname': '分享者'}}
    if season is not None:
        row['season'] = season
    row.update(kw)
    return row


class HavenHarness:
    def __init__(self, rows_by_tmdb, balance=1000, transfer_fail=False):
        self.rows_by_tmdb = rows_by_tmdb
        self.balance = balance
        self.transfer_fail = transfer_fail
        self.search_calls = []
        self.transfer_calls = []
        self.unlock_calls = []
        self.me_calls = 0

    def req(self, path, method='GET', data=None):
        if path.endswith('/resources/search'):
            self.search_calls.append(data)
            return {'data': {'items': self.rows_by_tmdb.get(
                data['tmdb_id'], []), 'errors': []}}
        if path.endswith('/resources/transfer'):
            self.transfer_calls.append(data)
            if self.transfer_fail:
                raise RuntimeError('模拟转存失败')
            return {'message': '已转存'}
        raise AssertionError(path)

    def urlopen(self, req, timeout=None):
        url = req.full_url
        if url.endswith('/me'):
            self.me_calls += 1
            return FakeResp({'data': {'points': self.balance}})
        if '/resources/' in url and url.endswith('/unlock'):
            slug = url.split('/resources/')[1][:-len('/unlock')]
            self.unlock_calls.append((slug, json.loads(req.data.decode())))
            return FakeResp({'data': {'url': 'https://115.com/s/' + slug,
                                      'access_code': '1234'}})
        raise AssertionError(url)


class HavenCase(unittest.TestCase):
    def setUp(self):
        self._old = plugin.HDHAVEN_RELAY_BASE
        self.addCleanup(setattr, plugin, 'HDHAVEN_RELAY_BASE', self._old)
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.data_dir = Path(self._td.name)
        self.ledger_path = self.data_dir / 'hdhaven_ledger.json'

    def write_state(self, **kw):
        acct = {'quota_date': plugin._today_cst(), 'quota_used': 0,
                'last_check': {}, 'cache': {}, 'detail_cache': {}}
        acct.update(kw)
        state = {'accounts': {plugin._haven_account_scope('tok'): acct}}
        (self.data_dir / 'hdhaven_state.json').write_text(
            json.dumps(state))

    def ledger_entry(self, slug):
        doc = json.loads(self.ledger_path.read_text())
        for key, ent in doc.items():
            if ent.get('slug') == slug or key == slug \
                    or key.endswith(':' + slug):
                return ent
        raise KeyError(slug)

    def run_haven(self, harness, subs, have=None, ledger=None,
                  params_extra=None):
        params = {'hdhaven_token': 'tok',
                  'hdhaven_global_max_points': 10,
                  'hdhaven_daily_budget': 100}
        params.update(params_extra or {})
        if ledger is None:
            try:
                ledger = json.loads(self.ledger_path.read_text())
            except Exception:
                ledger = {}
        with mock.patch.object(urllib.request, 'urlopen', harness.urlopen):
            lines = plugin.hdhaven_chase(
                params, {'data_dir': str(self.data_dir)}, subs,
                have or {}, plugin._rules_of, DISK_LABEL, harness.req,
                ledger, self.ledger_path)
        return '\n'.join(lines)


class TestC4CrossSeasonHaven(HavenCase):
    def test_s2e1_unlocks_despite_s1e24_have(self):
        harness = HavenHarness({101: [haven_row('s2e1', 2, 1)]})
        text = self.run_haven(harness, {1: sub()},
                              have={(1, '115', 1): 24})
        self.assertEqual([('s2e1', {'max_points': 5})],
                         harness.unlock_calls, text)
        ent = self.ledger_entry('s2e1')
        self.assertEqual(2, ent['season'])
        self.assertTrue(ent['transferred'])

    def test_old_ledger_without_season_does_not_block(self):
        ledger = {'old': {'subscription_id': 1, 'target': '115',
                          'episode': 24, 'points': 5,
                          'share_url': 'https://115.com/s/old',
                          'transferred': True, 'at': 1}}
        self.ledger_path.write_text(json.dumps(ledger))
        harness = HavenHarness({101: [haven_row('s2e1', 2, 1)]})
        # have 由 chase_fix 从账本并入；此处直接模拟未知季桶
        text = self.run_haven(harness, {1: sub()},
                              have={(1, '115', None): 24})
        self.assertEqual(1, len(harness.unlock_calls), text)


class TestC4ListDisplay(HavenCase):
    def test_list_shows_latest_season(self):
        s = sub(poster_url='https://image.tmdb.org/t/p/w185/x.jpg')
        cands = [tg_cand(1, 'transferred', 1, 24),
                 tg_cand(2, 'transferred', 2, 1)]

        def fake_req(params, path, method='GET', data=None, timeout=10):
            if '/candidates' in path:
                return {'data': cands}
            return {'data': [s]}

        with mock.patch.object(plugin, '_page_req', fake_req):
            out = plugin._list_subs({'token': 't'},
                                    {'data_dir': str(self.data_dir)})
        target = out['subs'][0]['targets'][0]
        self.assertEqual(1, target['have_ep'], out)
        self.assertEqual(2, target['have_season'], out)


PENDING = {'slugx': {'slug': 'slugx',
                     'account_scope': plugin._haven_account_scope('tok'),
                     'subscription_id': 1, 'target': '115', 'season': 2,
                     'episode': 5, 'points': 5,
                     'share_url': 'https://115.com/s/slugx',
                     'access_code': '1234', 'transferred': False,
                     'unlock_state': 'unlocked', 'at': 1}}


class TestC5PendingRetry(HavenCase):
    def seed_pending(self):
        self.ledger_path.write_text(json.dumps(PENDING))

    def test_dead_pending_is_not_reused_from_search(self):
        self.seed_pending()
        class Cancelled(HavenHarness):
            def req(self, path, method='GET', data=None):
                if path.endswith('/transfer') and 'slugx' in data['share_url']:
                    self.transfer_calls.append(data)
                    raise RuntimeError('分享已取消')
                return super().req(path, method, data)
        self.write_state()
        first = Cancelled({101: []})
        self.run_haven(first, {1: sub()})
        self.assertEqual(len(first.transfer_calls), 1)
        self.assertEqual(plugin._ledger_status(self.ledger_entry('slugx')), '分享已失效')
        self.write_state()
        again = Cancelled({101: [haven_row('slugx', 2, 5, resolution=['2160p']),
                                 haven_row('slugy', 2, 5, resolution=['1080p'])]})
        msg = self.run_haven(again, {1: sub()})
        self.assertEqual(len(again.transfer_calls), 1, msg)
        self.assertIn('slugy', again.transfer_calls[0]['share_url'])
        self.assertEqual([x[0] for x in again.unlock_calls], ['slugy'])

    def test_pending_timeout_blocks_another_unlock(self):
        self.seed_pending()
        class Timeout(HavenHarness):
            def req(self, path, method='GET', data=None):
                if path.endswith('/transfer'):
                    self.transfer_calls.append(data)
                    raise TimeoutError('timeout')
                return super().req(path, method, data)
        for count in (1, 0):
            self.write_state()
            h = Timeout({101: [haven_row('slugy', 2, 5)]})
            msg = self.run_haven(h, {1: sub()}, params_extra={'manual_force': True})
            self.assertEqual(len(h.transfer_calls), count, msg)
            self.assertEqual(h.unlock_calls, [])
            self.assertEqual(plugin._ledger_status(self.ledger_entry('slugx')), '转存待核对')

    def test_retry_bypasses_interval_and_candidate_gone(self):
        self.seed_pending()
        self.write_state(last_check={'1': int(time.time())})
        harness = HavenHarness({101: []})  # 候选已消失
        text = self.run_haven(harness, {1: sub()})
        self.assertEqual(1, len(harness.transfer_calls), text)
        self.assertEqual([], harness.search_calls, text)
        self.assertEqual([], harness.unlock_calls, text)
        ent = self.ledger_entry('slugx')
        self.assertTrue(ent['transferred'])

    def test_retry_without_credential_but_known_account(self):
        # 待转存只走本体：中转未配置也能重试，但须有 Token 确认
        # 账本归属当前账号（归属不明暂停，见 R6 回归）
        self.seed_pending()
        plugin.HDHAVEN_RELAY_BASE = ''
        harness = HavenHarness({101: []})
        text = self.run_haven(harness, {1: sub()})
        self.assertEqual(1, len(harness.transfer_calls), text)
        self.assertEqual([], harness.unlock_calls, text)

    def test_paused_deleted_or_target_disabled_no_retry(self):
        for subs in ({1: sub(enabled=False)}, {},
                     {1: sub(rules=[{'target_provider': '115',
                                     'enabled': False}])}):
            with self.subTest(subs=list(subs)):
                self.seed_pending()
                harness = HavenHarness({101: []})
                text = self.run_haven(harness, subs)
                self.assertEqual([], harness.transfer_calls, text)
                ent = self.ledger_entry('slugx')
                self.assertFalse(ent['transferred'])

    def test_backoff_then_retry_after_due(self):
        self.seed_pending()
        harness = HavenHarness({101: []}, transfer_fail=True)
        text = self.run_haven(harness, {1: sub()})
        self.assertEqual(1, len(harness.transfer_calls), text)
        ent = self.ledger_entry('slugx')
        self.assertGreater(ent.get('next_retry_at') or 0, time.time())
        # 退避期内不重试（心跳 5 分钟后才到期）；候选再出现也不绕退避
        self.write_state()
        harness2 = HavenHarness({101: [haven_row('slugx', 2, 5)]})
        text = self.run_haven(harness2, {1: sub()})
        self.assertEqual([], harness2.transfer_calls, text)
        self.assertEqual([], harness2.unlock_calls, text)
        # 到期后复用链接重试，零解锁
        ent['next_retry_at'] = int(time.time()) - 1
        self.ledger_path.write_text(json.dumps({'slugx': ent}))
        harness3 = HavenHarness({101: []})
        text = self.run_haven(harness3, {1: sub()})
        self.assertEqual(1, len(harness3.transfer_calls), text)
        self.assertEqual([], harness3.unlock_calls, text)


class TestC6FirstSettings(unittest.TestCase):
    def test_get_settings_no_network_no_token_leak(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td,
                   'params': {'token': 'secret-token-xyz',
                              'hdhaven_global_max_points': 10,
                              'hdhaven_enabled': True}}
            with mock.patch.object(
                    urllib.request, 'urlopen',
                    side_effect=AssertionError('不应联网')):
                out = plugin.handle_page_action('get_settings', {}, ctx)
            self.assertTrue(out['settings']['token_saved'])
            self.assertNotIn('secret-token-xyz', json.dumps(out))

    def test_get_settings_without_token(self):
        with tempfile.TemporaryDirectory() as td:
            out = plugin.handle_page_action(
                'get_settings', {}, {'data_dir': td, 'params': {}})
            self.assertFalse(out['settings']['token_saved'])
            self.assertEqual(10,
                             out['settings']['hdhaven_global_max_points'])

    def test_registered_and_page_uses_it(self):
        manifest = json.loads((ROOT / 'plugin.json').read_text())
        actions = manifest['sidebar'][0]['actions']
        self.assertIn('get_settings', actions)
        page = (ROOT / 'page.js').read_text()
        self.assertIn("call('get_settings')", page)
        if shutil.which('node'):
            subprocess.run(['node', '--check', str(ROOT / 'page.js')],
                           check=True)


def current_sub():
    return {
        'id': 1, 'title': '测试剧', 'enabled': True, 'media_type': 'tv',
        'metadata': {'season': 0},
        'preferences': {'max_points': 10, 'sharer': '甲',
                        'must_contain': ['中字'],
                        'resolutions': ['2160p', '1080p']},
        'rules': [
            {'target_provider': '115', 'enabled': True, 'max_points': 10,
             'preferences': {'max_points': 10, 'sharer': '甲',
                             'must_contain': ['中字'],
                             'resolutions': ['2160p', '1080p']}},
            {'target_provider': 'guangya', 'enabled': True, 'max_points': 0,
             'preferences': {'max_points': 0, 'sharer': '乙',
                             'must_contain': ['REMUX'],
                             'resolutions': ['1080p', '2160p']}}]}


def edit_payload(**kw):
    p = {'enabled': True, 'season': 0, 'disks': ['115', 'guangya'],
         'quality': '2160p', 'interval': 720, 'sharer': '甲',
         'keywords': '中字', 'points': 10, 'changed': ['interval']}
    p.update(kw)
    return p


class TestC7EditPreservesDisks(unittest.TestCase):
    def test_only_interval_changed_preserves_each_disk(self):
        body = plugin._sub_payload(edit_payload(), current_sub())
        self.assertEqual(720, body['interval_minutes'])
        by_disk = {r['target_provider']: r for r in body['rules']}
        self.assertEqual(10, by_disk['115']['max_points'])
        self.assertEqual(0, by_disk['guangya']['max_points'])
        self.assertEqual('乙',
                         by_disk['guangya']['preferences']['sharer'])
        self.assertEqual(['REMUX'],
                         by_disk['guangya']['preferences']['must_contain'])
        self.assertEqual(['1080p', '2160p'],
                         by_disk['guangya']['preferences']['resolutions'])
        self.assertEqual(0, by_disk['guangya']['preferences']['max_points'])

    def test_points_explicitly_changed_applies_but_others_kept(self):
        body = plugin._sub_payload(
            edit_payload(points=3, changed=['interval', 'points']),
            current_sub())
        by_disk = {r['target_provider']: r for r in body['rules']}
        self.assertEqual(3, by_disk['115']['max_points'])
        self.assertEqual(3, by_disk['guangya']['max_points'])
        self.assertEqual('乙',
                         by_disk['guangya']['preferences']['sharer'])
        self.assertEqual(['1080p', '2160p'],
                         by_disk['guangya']['preferences']['resolutions'])

    def test_new_disk_gets_form_values_kept_disk_preserved(self):
        body = plugin._sub_payload(
            edit_payload(disks=['115', 'guangya', '123'],
                         changed=['interval', 'disks']),
            current_sub())
        by_disk = {r['target_provider']: r for r in body['rules']}
        self.assertEqual(10, by_disk['123']['max_points'])
        self.assertEqual(0, by_disk['guangya']['max_points'])

    def test_edit_sub_patch_body_preserves(self):
        calls = []

        def fake_req(params, path, method='GET', data=None, timeout=10):
            calls.append((method, path, data))
            if method == 'PATCH':
                return {'success': True}
            return {'data': [current_sub()]}

        with mock.patch.object(plugin, '_page_req', fake_req):
            plugin._edit_sub({'token': 't'},
                             {'id': 1, **edit_payload()})
        patch = [c for c in calls if c[0] == 'PATCH'][0][2]
        by_disk = {r['target_provider']: r for r in patch['rules']}
        self.assertEqual(0, by_disk['guangya']['max_points'])


class TestC8ManualVsDue(HavenCase):
    def test_manual_force_bypasses_interval_and_cache(self):
        now = int(time.time())
        self.write_state(
            last_check={'1': now},
            cache={'v2:101:tv': {'at': now,
                                 'rows': [haven_row('old', 1, 5)]}})
        harness = HavenHarness({101: [haven_row('new', 1, 6)]})
        text = self.run_haven(harness, {1: sub()},
                              params_extra={'manual_force': True})
        self.assertEqual(1, len(harness.search_calls), text)
        self.assertEqual([('new', {'max_points': 5})],
                         harness.unlock_calls, text)

    def test_manual_force_still_respects_pause_and_cap(self):
        harness = HavenHarness({101: [haven_row('x', 1, 6, price=30)]})
        text = self.run_haven(harness, {1: sub(enabled=False)},
                              params_extra={'manual_force': True})
        self.assertEqual([], harness.unlock_calls, text)
        harness2 = HavenHarness({101: [haven_row('x', 1, 6, price=30)]})
        text = self.run_haven(harness2, {1: sub()},
                              params_extra={'manual_force': True})
        self.assertEqual([], harness2.unlock_calls, text)


class TestC8RunDueFailure(TgCase):
    def test_run_due_failure_reported_partial(self):
        msg = self.run_chase([sub()], [tg_cand(1, 'skipped', 1, 5)],
                             run_due_fail=True)
        self.assertIn('本体检索失败', msg)
        self.assertIn('已有候选', msg)
        self.assertEqual(1, len(self.transfers), msg)


class TestC8Heartbeat(unittest.TestCase):
    def test_manual_run_does_not_fake_heartbeat(self):
        with tempfile.TemporaryDirectory() as td:
            flag = Path(td) / 'manual_force.json'
            flag.write_text(json.dumps({'at': int(time.time())}))
            seen = {}

            def fake_chase(params, context):
                seen.update(params)
                flag.unlink(missing_ok=True)  # 真 chase_fix 会消费标记
                return '追更完成：手动'

            with mock.patch.object(plugin, 'chase_fix', fake_chase):
                plugin.run({'token': 't'}, {'data_dir': td})
            self.assertTrue(seen.get('manual_force'))
            self.assertFalse((Path(td) / 'heartbeat.json').exists())
            # 定时运行才写心跳
            with mock.patch.object(plugin, 'chase_fix',
                                   lambda p, c: '追更完成：定时'):
                plugin.run({'token': 't'}, {'data_dir': td})
            self.assertTrue((Path(td) / 'heartbeat.json').exists())

    def test_run_now_writes_flag_and_clears_on_failure(self):
        # v1.10.37 同步直跑：页面占锁嵌套 /run 必忙，不再写标记异步提交
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td, 'params': {'token': 't'}}
            seen = {}
            def fake(p, c):
                seen.update(p); return '追更完成：手动'
            with mock.patch.object(plugin, 'chase_fix', fake), \
                    mock.patch.object(plugin, '_page_req', return_value={'data': [
                        {'id': 1, 'title': 'x', 'enabled': True},
                        {'id': 2, 'title': 'y', 'enabled': False}]}), \
                    mock.patch.object(plugin, '_enforce_guard',
                                      lambda raw, patch, c: raw):
                out = plugin.handle_page_action('run_now', {}, ctx)
                for _ in range(100):
                    if seen: break
                    time.sleep(0.05)
            self.assertIn('1部追更中', out['message'])
            self.assertTrue(seen.get('manual_force'))
            self.assertFalse((Path(td) / 'manual_force.json').exists())


class TestC9LatestOverCap(HavenCase):
    def test_haven_picks_earlier_free(self):
        harness = HavenHarness({101: [haven_row('e20', 1, 20, price=30),
                                      haven_row('e19', 1, 19, price=0)]})
        text = self.run_haven(harness, {1: sub()},
                              have={(1, '115', 1): 18})
        self.assertEqual([('e19', {'max_points': 0})],
                         harness.unlock_calls, text)
        self.assertEqual(1, len(harness.transfer_calls), text)
        self.assertIn('改选', text)

    def test_haven_unknown_price_latest_picks_earlier(self):
        row20 = haven_row('e20', 1, 20)
        del row20['unlock_points']
        harness = HavenHarness({101: [row20,
                                      haven_row('e19', 1, 19, price=5)]})
        text = self.run_haven(harness, {1: sub()},
                              have={(1, '115', 1): 18})
        self.assertEqual([('e19', {'max_points': 5})],
                         harness.unlock_calls, text)

    def test_haven_balance_picks_cheaper_earlier(self):
        harness = HavenHarness(
            {101: [haven_row('e20', 1, 20, price=10),
                   haven_row('e19', 1, 19, price=5)]}, balance=7)
        text = self.run_haven(harness, {1: sub()},
                              have={(1, '115', 1): 18})
        self.assertEqual([('e19', {'max_points': 5})],
                         harness.unlock_calls, text)

    def test_quality_before_points_same_episode(self):
        # v1.10.23 用户口径：同集高画质优先，再比积分
        s = sub()
        s['rules'][0]['preferences']['resolutions'] = ['2160p', '1080p']
        harness = HavenHarness({101: [
            haven_row('hd', 1, 20, price=0, resolution=['1080p']),
            haven_row('uhd', 1, 20, price=5, resolution=['2160p'])]})
        text = self.run_haven(harness, {1: s})
        self.assertEqual([('uhd', {'max_points': 5})],
                         harness.unlock_calls, text)


class TestC9Tg(TgCase):
    def test_re0_picks_earlier_free(self):
        c20 = tg_cand(2, 'skipped', 1, 20, price=30)
        c19 = tg_cand(3, 'skipped', 1, 19, price=0)
        msg = self.run_chase([sub()], [
            tg_cand(1, 'transferred', 1, 18), c20, c19])
        self.assertEqual(1, len(self.transfers), msg)
        self.assertEqual(3, self.transfers[0]['candidate_item_id'])


if __name__ == '__main__':
    unittest.main()
