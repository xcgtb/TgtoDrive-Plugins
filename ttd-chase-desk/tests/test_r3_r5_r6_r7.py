"""R3/R5/R6/R7 复查回归：未知价、手动标志、账号隔离、额度标记。

附录 PriceAndQuota 两项并入此处；全部模拟，零真实请求。
运行：python3 -m unittest discover -s tests -v
"""
import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))
import test_p1_c4_c9 as chase  # noqa: E402

plugin = chase.plugin
spec = importlib.util.spec_from_file_location(
    'ttd_hdhaven_plugin_r3', ROOT.parent / 'ttd-hdhaven' / 'plugin.py')
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)


class DetailHarness(chase.HavenHarness):
    """在 P1 替身上补栖影详情 GET /resources/<slug>。"""

    def __init__(self, *args, detail_by_slug=None, **kw):
        super().__init__(*args, **kw)
        self.detail_by_slug = detail_by_slug or {}
        self.detail_calls = []

    def urlopen(self, req, timeout=None):
        url = req.full_url
        if '/resources/' in url and not url.endswith('/unlock'):
            slug = url.split('/resources/')[1]
            self.detail_calls.append(slug)
            return chase.FakeResp(
                {'data': self.detail_by_slug.get(slug, {})})
        return super().urlopen(req, timeout=timeout)


class PriceAndQuota(chase.HavenCase):
    """附录两回归：未知价不解锁、手动标志只消费一次。"""

    def test_unknown_quote_must_not_unlock(self):
        item = hd._quote_item(dict(pan_type='115', title='测试剧',
                                   slug='demo', tmdb_id=101,
                                   media_type='tv'))
        self.assertFalse(item['points_known'])
        h = DetailHarness({101: [dict(item, season=1, episode_end=1)]})
        self.run_haven(h, {1: chase.sub()})
        self.assertEqual(h.unlock_calls, [])
        # 未知价先查详情，仍未知才跳过
        self.assertEqual(h.detail_calls, ['demo'])

    def test_manual_flag_is_consumed_once(self):
        ctx = {'data_dir': str(self.data_dir),
               'params': {'token': 'demo', 'hdhaven_enabled': False}}
        # v1.10.44 run_now 全部立即检查后台跑，不写标记、不冒充心跳
        with mock.patch.object(plugin, 'chase_fix',
                               lambda p, c: '追更完成：手动'), \
                mock.patch.object(plugin, '_page_req', return_value={'data': [
                    {'id': 1, 'title': 'x', 'enabled': True}]}), \
                mock.patch.object(plugin, '_enforce_guard',
                                  lambda raw, patch, c: raw):
            plugin.handle_page_action('run_now', {}, ctx)
            plugin._ALL_CHECK_LOCK.acquire(); plugin._ALL_CHECK_LOCK.release()
        self.assertFalse((self.data_dir / 'manual_force.json').exists())
        self.assertFalse((self.data_dir / 'heartbeat.json').exists())
        (self.data_dir / 'manual_force.json').write_text(
            '{"at": %d}' % __import__('time').time())

        def fake_http(req, **kwargs):
            data = b'{}' if '/subscriptions/' in req.full_url and '/candidates' not in req.full_url else b'[]'
            return io.BytesIO(data)

        with mock.patch('urllib.request.urlopen', side_effect=fake_http):
            plugin.run(ctx['params'], ctx)
            # 手动轮不冒充心跳，标志已被消费
            self.assertFalse((self.data_dir / 'heartbeat.json').exists())
            self.assertFalse(
                (self.data_dir / 'manual_force.json').exists())
            plugin.run(ctx['params'], ctx)
        self.assertTrue((self.data_dir / 'heartbeat.json').exists())


def haven_row(slug='demo', price=5, ep=1, **kw):
    return chase.haven_row(slug, 1, ep, price=price, **kw)


def unknown_row(slug='demo', ep=1, **kw):
    row = haven_row(slug, ep=ep, **kw)
    del row['unlock_points']
    row.update({'points_known': False, 'price_state': 'unknown',
                'remark': '价格未知，确认前需复查 · 115'})
    return row


class R3Price(chase.HavenCase):
    def reset_files(self):
        self.ledger_path.unlink(missing_ok=True)
        (self.data_dir / 'hdhaven_state.json').unlink(missing_ok=True)

    def test_unknown_detail_confirms_price_capped(self):
        h = DetailHarness({101: [unknown_row()]},
                          detail_by_slug={'demo': {
                              'slug': 'demo', 'pan_type': '115',
                              'unlock_points': 5}})
        text = self.run_haven(h, {1: chase.sub()})
        self.assertEqual(h.detail_calls, ['demo'], text)
        # 上限 10、确认价 5：只授权 5，涨价由服务端拒
        self.assertEqual(h.unlock_calls, [('demo', {'max_points': 5})], text)
        self.assertEqual(len(h.transfer_calls), 1, text)

    def test_unknown_detail_over_cap_or_still_unknown_no_unlock(self):
        for detail in ({'slug': 'demo', 'unlock_points': 15},
                       {'slug': 'demo'}, {}):
            with self.subTest(detail=detail):
                self.reset_files()
                h = DetailHarness({101: [unknown_row()]},
                                  detail_by_slug={'demo': detail})
                text = self.run_haven(h, {1: chase.sub()})
                self.assertEqual(h.detail_calls, ['demo'], text)
                self.assertEqual(h.unlock_calls, [], text)
                self.assertEqual(h.transfer_calls, [], text)

    def test_unknown_detail_free_and_owned_zero_only(self):
        for detail in ({'slug': 'demo', 'unlock_points': 0},
                       {'slug': 'demo', 'unlock_points': 5,
                        'is_unlocked': True}):
            with self.subTest(detail=detail):
                self.reset_files()
                h = DetailHarness({101: [unknown_row()]},
                                  detail_by_slug={'demo': detail})
                text = self.run_haven(h, {1: chase.sub()})
                self.assertEqual(h.unlock_calls,
                                 [('demo', {'max_points': 0})], text)

    def test_free_owned_paid_authorization(self):
        cases = [
            (haven_row(price=0, points_known=True,
                       price_state='free'), 0),
            (haven_row(price=5, is_unlocked=True), 0),
            (haven_row(price=5), 5),
            (haven_row(price=8), 8),
        ]
        for row, want in cases:
            with self.subTest(row=row):
                self.reset_files()
                h = DetailHarness({101: [row]})
                text = self.run_haven(h, {1: chase.sub()})
                self.assertEqual(h.detail_calls, [], text)
                self.assertEqual(h.unlock_calls,
                                 [('demo', {'max_points': want})], text)

    def test_trimmed_flags_zero_not_misread_as_free(self):
        # 标志被裁剪：只剩 unlock_points=0 + 备注价格未知
        row = haven_row(price=0, remark='价格未知，确认前需复查 · 115')
        h = DetailHarness({101: [row]})
        text = self.run_haven(h, {1: chase.sub()})
        self.assertEqual(h.detail_calls, ['demo'], text)
        self.assertEqual(h.unlock_calls, [], text)
        # 详情确认 5 分后才解锁，且只授权 5
        self.reset_files()
        h = DetailHarness({101: [row]}, detail_by_slug={
            'demo': {'slug': 'demo', 'unlock_points': 5}})
        text = self.run_haven(h, {1: chase.sub()})
        self.assertEqual(h.unlock_calls, [('demo', {'max_points': 5})], text)

    def test_price_rise_after_quote_rejected_at_confirmed_cap(self):
        class RiseHarness(DetailHarness):
            def urlopen(self, req, timeout=None):
                if req.full_url.endswith('/unlock'):
                    self.unlock_calls.append(
                        ('demo', json.loads(req.data.decode())))
                    raise urllib.error.HTTPError(
                        req.full_url, 400, 'err', {},
                        io.BytesIO(json.dumps(
                            {'message': 'PRICE_EXCEEDS_LIMIT'}).encode()))
                return super().urlopen(req, timeout=timeout)

        h = RiseHarness({101: [unknown_row()]}, detail_by_slug={
            'demo': {'slug': 'demo', 'unlock_points': 5}})
        text = self.run_haven(h, {1: chase.sub()})
        self.assertEqual(h.unlock_calls, [('demo', {'max_points': 5})], text)
        self.assertEqual(h.transfer_calls, [], text)
        self.assertEqual(self.ledger_entry('demo')['unlock_state'], 'failed')

    def test_unknown_detail_needs_budget_for_detail_and_unlock(self):
        h = DetailHarness({101: [unknown_row()]}, detail_by_slug={
            'demo': {'slug': 'demo', 'unlock_points': 5}})
        text = self.run_haven(h, {1: chase.sub()},
                              params_extra={'hdhaven_daily_budget': 2})
        self.assertEqual(h.detail_calls, [], text)
        self.assertEqual(h.unlock_calls, [], text)

    def test_hdhaven_quote_unknown_omits_zero(self):
        item = hd._quote_item(dict(pan_type='115', title='测试剧',
                                   slug='demo', tmdb_id=101,
                                   media_type='tv'))
        self.assertNotIn('unlock_points', item)
        self.assertFalse(item['points_known'])
        self.assertEqual(item['price_state'], 'unknown')


class R5Manual(chase.HavenCase):
    def test_task_param_priority_and_flag_consumed(self):
        for manual_force, want_manual in ((True, True), (False, False)):
            with self.subTest(manual_force=manual_force):
                (self.data_dir / 'manual_force.json').write_text(
                    json.dumps({'at': int(time.time())}))
                (self.data_dir / 'heartbeat.json').unlink(missing_ok=True)
                ctx = {'data_dir': str(self.data_dir)}
                params = {'token': 'demo', 'hdhaven_enabled': False,
                          'manual_force': manual_force}

                def fake_http(req, **kwargs):
                    data = b'{}' if '/subscriptions/' in req.full_url and '/candidates' not in req.full_url else b'[]'
                    return io.BytesIO(data)

                with mock.patch('urllib.request.urlopen',
                                side_effect=fake_http):
                    out = plugin.run(params, ctx)
                    self.assertEqual('手动立即追更' in out['message'],
                                     want_manual, out)
                    self.assertFalse(
                        (self.data_dir / 'manual_force.json').exists())
                    self.assertEqual(
                        (self.data_dir / 'heartbeat.json').exists(),
                        not want_manual)
                    plugin.run({'token': 'demo',
                                'hdhaven_enabled': False}, ctx)
                self.assertTrue((self.data_dir / 'heartbeat.json').exists())

    def test_real_run_twice_second_restores_interval_backoff(self):
        # 真实 run -> chase_fix 连跑：第一轮手动绕间隔/退避，
        # 第二轮恢复间隔、退避并写心跳
        scope = plugin._haven_account_scope('tok')
        ledger = {'%s:slugx' % scope: {
            'slug': 'slugx', 'account_scope': scope,
            'subscription_id': 1, 'target': '115', 'season': 1,
            'episode': 5, 'share_url': 'https://115.com/s/slugx',
            'access_code': '1234', 'transferred': False,
            'unlock_state': 'unlocked', 'transfer_attempts': 1,
            'next_retry_at': int(time.time()) + 3600, 'at': 1}}
        self.ledger_path.write_text(json.dumps(ledger))
        self.write_state(last_check={'1': int(time.time())})
        (self.data_dir / 'manual_force.json').write_text(
            json.dumps({'at': int(time.time())}))
        calls = {'search': 0, 'transfer': 0, 'unlock': 0, 'me': 0}

        def fake_http(req, **kwargs):
            url = req.full_url
            if '/subscriptions/' in url and '/candidates' not in url:
                return chase.FakeResp({'success': True})
            if '/candidates' in url:
                return chase.FakeResp({'data': []})
            if url.endswith('/subscriptions'):
                return chase.FakeResp({'data': [chase.sub()]})
            if url.endswith('/resources/search'):
                calls['search'] += 1
                return chase.FakeResp({'data': {'items': [], 'errors': []}})
            if url.endswith('/resources/transfer'):
                calls['transfer'] += 1
                raise RuntimeError('模拟转存失败')
            if url.endswith('/me'):
                calls['me'] += 1
                return chase.FakeResp({'data': {'points': 100}})
            if url.endswith('/unlock'):
                calls['unlock'] += 1
                return chase.FakeResp({'data': {'url': 'https://115.com/s/x'}})
            raise AssertionError(url)

        params = {'token': 'demo', 'hdhaven_token': 'tok',
                  'hdhaven_enabled': True,
                  'hdhaven_global_max_points': 10}
        ctx = {'data_dir': str(self.data_dir)}
        with mock.patch('urllib.request.urlopen', side_effect=fake_http):
            first = plugin.run(params, ctx)
            self.assertIn('手动立即追更', first['message'])
            self.assertEqual(calls['transfer'], 1, first)   # 绕退避重试
            self.assertEqual(calls['search'], 2, first)     # 栖影+盘搜绕间隔检索（聚影默认关）
            self.assertFalse((self.data_dir / 'heartbeat.json').exists())
            second = plugin.run(params, ctx)
        self.assertEqual(calls['transfer'], 1, second)      # 退避恢复
        self.assertEqual(calls['search'], 2, second)        # 间隔恢复
        self.assertEqual(calls['unlock'], 0, second)
        self.assertTrue((self.data_dir / 'heartbeat.json').exists())
        self.assertIn('未到检查间隔', second['message'])


def pending_entry(scope, slug='slugx', ep=5):
    ent = {'slug': slug, 'subscription_id': 1, 'target': '115',
           'season': 1, 'episode': ep,
           'share_url': 'https://115.com/s/' + slug,
           'access_code': '1234', 'transferred': False,
           'unlock_state': 'unlocked', 'at': 1}
    if scope:
        ent['account_scope'] = scope
    return ent


class R6AccountIsolation(chase.HavenCase):
    def test_pending_a_b_a(self):
        scope_a = plugin._haven_account_scope('token-A')
        self.ledger_path.write_text(json.dumps(
            {'slugx': pending_entry(scope_a)}))
        # B：不复用 A 的链接
        h_b = DetailHarness({101: []})
        text = self.run_haven(h_b, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-B'})
        self.assertEqual(h_b.transfer_calls, [], text)
        self.assertEqual(h_b.unlock_calls, [], text)
        self.assertIn('非当前栖影账号', text)
        self.assertFalse(self.ledger_entry('slugx')['transferred'])
        # 切回 A：复用自己的链接，零解锁
        h_a = DetailHarness({101: []})
        text = self.run_haven(h_a, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(len(h_a.transfer_calls), 1, text)
        self.assertEqual(h_a.unlock_calls, [], text)
        self.assertTrue(self.ledger_entry('slugx')['transferred'])

    def test_legacy_pending_unknown_paused_no_double_unlock(self):
        self.ledger_path.write_text(json.dumps(
            {'slugx': pending_entry('')}))
        # 候选再出现且未解锁：不复用旧链接、也不重复付费解锁
        h = DetailHarness({101: [haven_row('slugx', price=5, ep=5)]})
        text = self.run_haven(h, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(h.transfer_calls, [], text)
        self.assertEqual(h.unlock_calls, [], text)
        self.assertIn('归属不明', text)
        # 当前账号确认已解锁时，只以 0 分取链接并记到当前账号
        h2 = DetailHarness({101: [haven_row(
            'slugx', price=5, ep=5, is_unlocked=True)]})
        text = self.run_haven(
            h2, {1: chase.sub()},
            params_extra={'hdhaven_token': 'token-A',
                          'manual_force': True})
        self.assertEqual(h2.unlock_calls,
                         [('slugx', {'max_points': 0})], text)
        self.assertEqual(len(h2.transfer_calls), 1, text)
        # 认领转存后旧条目 superseded，下一轮不再重复报归属不明
        h3 = DetailHarness({101: []})
        text = self.run_haven(
            h3, {1: chase.sub()}, have={(1, '115', 1): 5},
            params_extra={'hdhaven_token': 'token-A',
                          'manual_force': True})
        self.assertNotIn('归属不明', text)
        self.assertEqual(h3.transfer_calls, [], text)

    def test_other_account_unlock_preserves_both(self):
        scope_a = plugin._haven_account_scope('token-A')
        self.ledger_path.write_text(json.dumps(
            {'slugx': pending_entry(scope_a)}))
        # B 对同一资源付费解锁是 B 自己的花费，不覆盖 A 的队列
        h_b = DetailHarness({101: [haven_row('slugx', price=5, ep=5)]})
        text = self.run_haven(h_b, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-B'})
        self.assertEqual(h_b.unlock_calls,
                         [('slugx', {'max_points': 5})], text)
        doc = json.loads(self.ledger_path.read_text())
        self.assertEqual(len(doc), 2, doc)
        scopes = {e.get('account_scope') for e in doc.values()}
        self.assertEqual(scopes, {scope_a,
                                  plugin._haven_account_scope('token-B')})
        # 切回 A 且该集已有（chase_fix 并入已转集数）：不重复转存
        h_a = DetailHarness({101: []})
        text = self.run_haven(h_a, {1: chase.sub()},
                              have={(1, '115', 1): 5},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(h_a.transfer_calls, [], text)
        self.assertIn('已有同集', text)

    def test_cache_quota_interval_isolated_and_legacy_ignored(self):
        # 旧顶层状态归属不明：缓存/间隔/子预算都不复用
        (self.data_dir / 'hdhaven_state.json').write_text(json.dumps({
            'quota_date': plugin._today_cst(), 'quota_used': 99,
            'last_check': {'1': int(time.time())},
            'cache': {'v2:101:tv': {'at': int(time.time()),
                                    'rows': [haven_row('old', ep=9)]}}}))
        h_a = DetailHarness({101: [haven_row('demo', price=5)]})
        text = self.run_haven(h_a, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(len(h_a.search_calls), 1, text)
        self.assertEqual(h_a.unlock_calls,
                         [('demo', {'max_points': 5})], text)
        # B 立即跑：不吃 A 的间隔/缓存/子预算，自己检索
        h_b = DetailHarness({101: []})
        text = self.run_haven(h_b, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-B'})
        self.assertEqual(len(h_b.search_calls), 1, text)
        state = json.loads(
            (self.data_dir / 'hdhaven_state.json').read_text())
        acct_a = state['accounts'][plugin._haven_account_scope('token-A')]
        acct_b = state['accounts'][plugin._haven_account_scope('token-B')]
        self.assertEqual(acct_a['quota_used'], 2)   # 检索+解锁
        self.assertEqual(acct_b['quota_used'], 1)   # 只有检索
        self.assertIn('v2:101:tv', acct_a['cache'])
        # A 再跑未到间隔：不检索、子预算不变
        h_a2 = DetailHarness({101: [haven_row('demo', price=5)]})
        text = self.run_haven(h_a2, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(h_a2.search_calls, [], text)
        self.assertIn('未到检查间隔', text)

    def test_detail_cache_isolated(self):
        h_a = DetailHarness({101: [unknown_row()]}, detail_by_slug={
            'demo': {'slug': 'demo', 'unlock_points': 5}})
        text = self.run_haven(h_a, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(h_a.detail_calls, ['demo'], text)
        self.assertEqual(h_a.unlock_calls,
                         [('demo', {'max_points': 5})], text)
        # B 详情价不同：必须自己查详情，不能吃 A 的详情缓存
        h_b = DetailHarness({101: [unknown_row()]}, detail_by_slug={
            'demo': {'slug': 'demo', 'unlock_points': 6}})
        text = self.run_haven(h_b, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-B'})
        self.assertEqual(h_b.detail_calls, ['demo'], text)
        self.assertEqual(h_b.unlock_calls,
                         [('demo', {'max_points': 6})], text)
        state = json.loads(
            (self.data_dir / 'hdhaven_state.json').read_text())
        for token, price in (('token-A', 5), ('token-B', 6)):
            acct = state['accounts'][plugin._haven_account_scope(token)]
            self.assertEqual(acct['detail_cache']['demo']['price'], price)


class SiblingCase(chase.HavenCase):
    """真实兄弟目录布局：root/ttd-chase-desk/data + root/ttd-hdhaven/data。"""

    def setUp(self):
        super().setUp()
        self.root = Path(self._td.name)
        self.data_dir = self.root / 'ttd-chase-desk' / 'data'
        self.data_dir.mkdir(parents=True)
        self.haven_dir = self.root / 'ttd-hdhaven' / 'data'
        self.haven_dir.mkdir(parents=True)
        self.ledger_path = self.data_dir / 'hdhaven_ledger.json'


class R7QuotaMarker(SiblingCase):
    def test_same_account_stops_billing_other_and_next_day_ok(self):
        # 栖影按账号写标记，追更读同一份状态
        hd._mark_quota({'data_dir': str(self.haven_dir)}, 'token-A')
        self.assertTrue(hd._quota_exceeded_today(
            {'data_dir': str(self.haven_dir)}, 'token-A'))
        self.assertFalse(hd._quota_exceeded_today(
            {'data_dir': str(self.haven_dir)}, 'token-B'))
        self.assertEqual(
            plugin._haven_account_scope('token-A'),
            hd._account_scope('token-A'))
        # 同账号：检索/详情/解锁//me 零调用
        h_a = DetailHarness({101: [unknown_row()]})
        text = self.run_haven(h_a, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(h_a.search_calls, [], text)
        self.assertEqual(h_a.detail_calls, [], text)
        self.assertEqual(h_a.unlock_calls, [], text)
        self.assertEqual(h_a.me_calls, 0, text)
        self.assertIn('今日额度已用完', text)
        # 换号独立：正常检索解锁
        h_b = DetailHarness({101: [haven_row(price=5)]})
        text = self.run_haven(h_b, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-B'})
        self.assertEqual(len(h_b.search_calls), 1, text)
        self.assertEqual(h_b.unlock_calls,
                         [('demo', {'max_points': 5})], text)
        # 次日恢复：标记日期改成昨天，A 恢复检索
        marker = self.haven_dir / ('quota.%s.json'
                                   % plugin._haven_account_scope('token-A'))
        marker.write_text(json.dumps({'date': '2000-01-01'}))
        h_a2 = DetailHarness({101: [haven_row(price=5)]})
        text = self.run_haven(h_a2, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(len(h_a2.search_calls), 1, text)

    def test_quota_exceeded_pending_still_transfers(self):
        # 额度满只停计费接口；当前账号待转存只走本体，照常重试
        hd._mark_quota({'data_dir': str(self.haven_dir)}, 'token-A')
        scope_a = plugin._haven_account_scope('token-A')
        self.ledger_path.write_text(json.dumps(
            {'slugx': pending_entry(scope_a)}))
        h = DetailHarness({101: []})
        text = self.run_haven(h, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(len(h.transfer_calls), 1, text)
        self.assertEqual(h.search_calls, [], text)
        self.assertEqual(h.unlock_calls, [], text)
        self.assertIn('今日额度已用完', text)

    def test_legacy_quota_marker_ignored(self):
        (self.haven_dir / 'quota.json').write_text(
            json.dumps({'date': plugin._today_cst()}))
        h = DetailHarness({101: [haven_row(price=5)]})
        text = self.run_haven(h, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertEqual(len(h.search_calls), 1, text)

    def test_chase_quota_error_writes_same_marker(self):
        class QuotaSearchHarness(DetailHarness):
            def req(self, path, method='GET', data=None):
                if path.endswith('/resources/search'):
                    self.search_calls.append(data)
                    return {'data': {'items': [], 'errors': [
                        {'error_code': 'quota_exceeded',
                         'error': 'DAILY_QUOTA_EXCEEDED'}]}}
                return super().req(path, method, data)

        h = QuotaSearchHarness({101: []})
        text = self.run_haven(h, {1: chase.sub()},
                              params_extra={'hdhaven_token': 'token-A'})
        self.assertIn('今日额度已用完', text)
        self.assertTrue(hd._quota_exceeded_today(
            {'data_dir': str(self.haven_dir)}, 'token-A'))
        self.assertFalse(hd._quota_exceeded_today(
            {'data_dir': str(self.haven_dir)}, 'token-B'))


class EnabledSwitch(chase.HavenCase):
    def test_heartbeat_disabled_zero_requests_no_history(self):
        calls = []

        def fake_http(req, **kwargs):
            calls.append(req.full_url)
            raise AssertionError('关时不应发任何请求: ' + req.full_url)

        with mock.patch('urllib.request.urlopen', side_effect=fake_http):
            out = plugin.run({'token': 'demo', 'enabled': False},
                             {'data_dir': str(self.data_dir)})
        self.assertEqual(calls, [])
        self.assertIn('总开关已关闭', out['message'])
        self.assertTrue((self.data_dir / 'heartbeat.json').exists())
        self.assertFalse((self.data_dir / 'chase_history.json').exists())

    def test_manual_disabled_zero_requests_and提示(self):
        (self.data_dir / 'manual_force.json').write_text(
            json.dumps({'at': int(time.time())}))
        calls = []

        def fake_http(req, **kwargs):
            calls.append(req.full_url)
            raise AssertionError('关时不应发任何请求')

        with mock.patch('urllib.request.urlopen', side_effect=fake_http):
            out = plugin.run({'token': 'demo', 'enabled': False},
                             {'data_dir': str(self.data_dir)})
        self.assertEqual(calls, [])
        self.assertIn('总开关已关闭', out['message'])
        self.assertFalse((self.data_dir / 'manual_force.json').exists())
        self.assertFalse((self.data_dir / 'heartbeat.json').exists())
        history = json.loads(
            (self.data_dir / 'chase_history.json').read_text())
        self.assertIn('总开关已关闭', history[0]['message'])

    def test_run_now_and_chase_fix_disabled_zero_requests(self):
        ctx = {'data_dir': str(self.data_dir),
               'params': {'token': 'demo', 'enabled': False}}
        with mock.patch.object(plugin, '_page_req',
                               side_effect=AssertionError('不应提交任务')):
            out = plugin.handle_page_action('run_now', {}, ctx)
        self.assertIn('总开关已关闭', out['message'])
        self.assertFalse((self.data_dir / 'manual_force.json').exists())
        with mock.patch('urllib.request.urlopen',
                        side_effect=AssertionError('不应发请求')):
            msg = plugin.chase_fix({'token': 'demo', 'enabled': False},
                                   {'data_dir': str(self.data_dir)})
        self.assertIn('总开关已关闭', msg)

    def test_default_on_and_settings_roundtrip(self):
        manifest = json.loads((ROOT / 'plugin.json').read_text())
        self.assertEqual(plugin.__version__, manifest['version'])
        enabled = [i for i in manifest['inputs']
                   if i['name'] == 'enabled'][0]
        self.assertIs(enabled['default'], True)
        self.assertIn('set-enabled', (ROOT / 'page.js').read_text())
        out = plugin.handle_page_action(
            'get_settings', {},
            {'data_dir': str(self.data_dir), 'params': {}})
        self.assertIs(out['settings']['enabled'], True)
        # 关开关可先保存（不逼填令牌），且不联网验证
        ctx = {'data_dir': str(self.data_dir / 'data'), 'params': {}}
        (self.data_dir / 'data').mkdir()
        with mock.patch.object(plugin, '_page_req',
                               side_effect=AssertionError('不应联网')):
            saved = plugin.handle_page_action(
                'save_settings', {'enabled': False}, ctx)
        self.assertIs(saved['settings']['enabled'], False)
        doc = json.loads((self.data_dir / 'settings.json').read_text())
        self.assertIs(doc['params']['enabled'], False)
        # payload 没带 enabled 时保留关闭状态，不被旧页面打开
        ctx['params'] = doc['params']
        with mock.patch.object(plugin, '_page_req',
                               side_effect=AssertionError('不应联网')):
            saved = plugin.handle_page_action('save_settings', {}, ctx)
        self.assertIs(saved['settings']['enabled'], False)

    def test_zero_subs_no_recreate_no_haven_calls(self):
        # 真实场景：订阅 0 部只读列表，不新建订阅、不查栖影
        urls = []

        def fake_http(req, **kwargs):
            urls.append((req.get_method(), req.full_url))
            if '/subscriptions/' in req.full_url and '/candidates' not in req.full_url:
                return chase.FakeResp({'success': True})
            return chase.FakeResp({'data': []})

        with mock.patch('urllib.request.urlopen', side_effect=fake_http):
            out = plugin.run({'token': 'demo', 'hdhaven_enabled': True},
                             {'data_dir': str(self.data_dir)})
        self.assertIn('追更完成', out['message'])
        self.assertFalse(any('hdhaven.com' in u for _m, u in urls), urls)
        self.assertFalse(any(m == 'POST' and 'subscriptions' in u
                             for m, u in urls), urls)


if __name__ == '__main__':
    unittest.main()
