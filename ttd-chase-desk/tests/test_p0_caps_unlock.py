"""P0 C1-C3 回归：零积分/停用规则、三级上限取最小、解锁记账。

全部模拟接口（本体 req / urllib urlopen），断言请求次数与请求体，
不连真实 TTD/栖影。运行：python3 -m unittest discover -s tests -v
"""
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

PLUGIN_PATH = Path(__file__).resolve().parent.parent / 'plugin.py'
spec = importlib.util.spec_from_file_location('ttd_chase_desk_plugin',
                                              PLUGIN_PATH)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

MISSING = object()


def old_rules_of(sub):
    """修复前 chase_fix 内的 rules_of 复刻，仅供红阶段对照；
    修复后插件应提供 _rules_of，测试改用它。"""
    rules = [r for r in (sub.get('rules') or [])
             if r.get('enabled') is not False and r.get('target_provider')]
    if not rules:
        rules = [{'target_provider': sub.get('target_provider') or '115'}]
    seen, out = set(), []
    for r in rules:
        if r['target_provider'] not in seen:
            seen.add(r['target_provider'])
            out.append(r)
    return out


RULES_OF = getattr(plugin, '_rules_of', old_rules_of)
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


def http_error(url, code, payload):
    return urllib.error.HTTPError(
        url, code, 'err', {}, io.BytesIO(json.dumps(payload).encode()))


# ---------------- Re0（chase_fix）----------------

def tg_sub(pref=MISSING, rules=MISSING, **kw):
    sub = {'id': 1, 'title': '测试剧', 'enabled': True,
           'target_provider': '115', 'tmdb_id': 111,
           'media_type': 'tv', 'interval_minutes': 360}
    if pref is not MISSING:
        sub['preferences'] = pref
    if rules is not MISSING:
        sub['rules'] = rules
    sub.update(kw)
    return sub


def tg_cand(price=5, **kw):
    cand = {'source': 're0', 'provider': '115', 'target_provider': '115',
            'slug': 'r1', 'share_url': 'https://115.com/s/r1',
            'episode_end': 5}
    if price is not MISSING:
        cand['unlock_points'] = price
    cand.update(kw)
    return {'id': 9001, 'subscription_id': 1, 'status': 'skipped',
            'candidate': cand}


class TgCase(unittest.TestCase):
    def run_chase(self, sub, cand):
        self.transfers = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            if '/subscriptions/' in url and '/candidates' not in url:
                # 护栏 PATCH + 逐部手动 run 检索
                return FakeResp({'success': True})
            if '/candidates' in url:
                return FakeResp({'data': [cand]})
            if url.endswith('/subscriptions'):
                return FakeResp({'data': [sub]})
            if url.endswith('/resources/transfer'):
                self.transfers.append(json.loads(req.data.decode()))
                return FakeResp({'message': '已转存'})
            raise AssertionError('unexpected url ' + url)

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
                return plugin.chase_fix(
                    {'token': 't', 'hdhaven_enabled': False},
                    {'data_dir': td})

    def assert_no_transfer(self, sub, cand):
        msg = self.run_chase(sub, cand)
        self.assertEqual([], self.transfers, msg)
        return msg

    def assert_one_transfer(self, sub, cand, target='115'):
        msg = self.run_chase(sub, cand)
        self.assertEqual(1, len(self.transfers), msg)
        self.assertEqual(target, self.transfers[0]['target_provider'])
        return msg


class TestC1TgCaps(TgCase):
    def test_sub_pref_zero_no_rules_blocks_paid(self):
        msg = self.assert_no_transfer(
            tg_sub(pref={'max_points': 0}), tg_cand(5))
        self.assertIn('上限0分', msg)

    def test_sub_pref_zero_all_rules_disabled_blocks_paid(self):
        self.assert_no_transfer(
            tg_sub(pref={'max_points': 0},
                   rules=[{'target_provider': '115', 'enabled': False,
                           'max_points': 10}]),
            tg_cand(5))

    def test_all_rules_disabled_no_default_disk(self):
        # 无任何上限设置（默认本是 10），全停用也不得补默认网盘转存
        msg = self.assert_no_transfer(
            tg_sub(rules=[{'target_provider': '115', 'enabled': False}]),
            tg_cand(5))
        self.assertIn('停用', msg)

    def test_all_rules_disabled_free_also_blocked(self):
        self.assert_no_transfer(
            tg_sub(rules=[{'target_provider': '115', 'enabled': False}]),
            tg_cand(0))

    def test_rule_top_zero_blocks(self):
        self.assert_no_transfer(
            tg_sub(pref={'max_points': 10},
                   rules=[{'target_provider': '115', 'enabled': True,
                           'max_points': 0}]),
            tg_cand(5))

    def test_sub_zero_not_overridden_by_rule_top(self):
        msg = self.assert_no_transfer(
            tg_sub(pref={'max_points': 0},
                   rules=[{'target_provider': '115', 'enabled': True,
                           'max_points': 10}]),
            tg_cand(5))
        self.assertIn('上限0分', msg)

    def test_sub_zero_not_overridden_by_rule_pref(self):
        self.assert_no_transfer(
            tg_sub(pref={'max_points': 0},
                   rules=[{'target_provider': '115', 'enabled': True,
                           'preferences': {'max_points': 10}}]),
            tg_cand(5))

    def test_rule_pref_zero_blocks(self):
        self.assert_no_transfer(
            tg_sub(pref={'max_points': 10},
                   rules=[{'target_provider': '115', 'enabled': True,
                           'max_points': 10,
                           'preferences': {'max_points': 0}}]),
            tg_cand(5))

    def test_invalid_caps_block_paid(self):
        for bad in ('abc', -3, True, 2.5, [10], {'x': 1}):
            with self.subTest(bad=bad):
                self.assert_no_transfer(
                    tg_sub(pref={'max_points': bad}), tg_cand(1))
                self.assert_no_transfer(
                    tg_sub(rules=[{'target_provider': '115',
                                   'enabled': True, 'max_points': bad}]),
                    tg_cand(1))

    def test_missing_caps_legacy_default_10(self):
        self.assert_one_transfer(tg_sub(), tg_cand(5))
        self.assert_one_transfer(
            tg_sub(rules=[{'target_provider': '115', 'enabled': True}]),
            tg_cand(5))
        self.assert_no_transfer(tg_sub(), tg_cand(11))

    def test_empty_rules_list_is_legacy_no_rules(self):
        self.assert_one_transfer(tg_sub(rules=[]), tg_cand(5))

    def test_explicit_cap_equal_price_allowed(self):
        self.assert_one_transfer(
            tg_sub(pref={'max_points': 5}), tg_cand(5))

    def test_free_candidate_allowed_at_zero_cap(self):
        self.assert_one_transfer(
            tg_sub(pref={'max_points': 0}), tg_cand(0))

    def test_free_candidate_allowed_at_invalid_cap(self):
        # 非法值只禁付费，已确认免费仍可转
        self.assert_one_transfer(
            tg_sub(pref={'max_points': 'abc'}), tg_cand(0))

    def test_unlocked_candidate_allowed_at_zero_cap(self):
        self.assert_one_transfer(
            tg_sub(pref={'max_points': 0}),
            tg_cand(5, is_unlocked=True))

    def test_one_disk_disabled_other_still_works(self):
        rules = [{'target_provider': '115', 'enabled': False},
                 {'target_provider': 'guangya', 'enabled': True}]
        self.assert_one_transfer(
            tg_sub(rules=rules),
            tg_cand(5, target_provider='guangya', provider='guangya'),
            target='guangya')
        self.assert_no_transfer(tg_sub(rules=rules), tg_cand(5))

    def test_unknown_price_never_transfers(self):
        for price in (MISSING, None, 'abc', -1, True, 2.5):
            with self.subTest(price=price):
                self.assert_no_transfer(tg_sub(), tg_cand(price))


# ---------------- 栖影联动（hdhaven_chase）----------------

def haven_sub(sid=1, sub_cap=MISSING, rule_cap=MISSING, pref_cap=MISSING,
              rules=MISSING, **kw):
    sub = {'id': sid, 'title': '测试剧%d' % sid, 'enabled': True,
           'target_provider': '115', 'tmdb_id': 100 + sid,
           'media_type': 'tv', 'interval_minutes': 360}
    if sub_cap is not MISSING:
        sub['preferences'] = {'max_points': sub_cap}
    if rules is not MISSING:
        sub['rules'] = rules
    else:
        rule = {'target_provider': '115', 'enabled': True}
        if rule_cap is not MISSING:
            rule['max_points'] = rule_cap
        if pref_cap is not MISSING:
            rule['preferences'] = {'max_points': pref_cap}
        sub['rules'] = [rule]
    sub.update(kw)
    return sub


def haven_row(slug='s1', price=5, **kw):
    row = {'provider': '115', 'episode_end': 5, 'slug': slug,
           'title': '测试剧 第5集', 'resolution': ['1080p'],
           'user': {'nickname': '分享者'}}
    if price is not MISSING:
        row['unlock_points'] = price
    row.update(kw)
    return row


class HavenHarness:
    """模拟本体 req（检索/转存）与栖影 HTTP（/me、/unlock）。"""

    def __init__(self, rows_by_tmdb, balance=1000, transfer_fail=False,
                 unlock_behavior=None, me_balances=None):
        self.rows_by_tmdb = rows_by_tmdb
        self.balance = balance
        self.me_balances = list(me_balances) if me_balances else None
        self.transfer_fail = transfer_fail
        self.unlock_behavior = unlock_behavior or {}
        self.search_calls = []
        self.transfer_calls = []
        self.unlock_calls = []   # [(slug, body)]
        self.me_calls = 0

    def req(self, path, method='GET', data=None):
        if path.endswith('/resources/search'):
            self.search_calls.append(data)
            rows = self.rows_by_tmdb.get(data['tmdb_id'], [])
            return {'data': {'items': rows, 'errors': []}}
        if path.endswith('/resources/transfer'):
            self.transfer_calls.append(data)
            if self.transfer_fail:
                raise RuntimeError('模拟转存失败')
            return {'message': '已转存'}
        raise AssertionError('unexpected req ' + path)

    def urlopen(self, req, timeout=None):
        url = req.full_url
        if url.endswith('/me'):
            self.me_calls += 1
            if self.me_balances:
                bal = self.me_balances.pop(0)
            else:
                bal = self.balance
            return FakeResp({'data': {'points': bal}})
        if '/resources/' in url and url.endswith('/unlock'):
            slug = url.split('/resources/')[1][:-len('/unlock')]
            body = json.loads(req.data.decode())
            self.unlock_calls.append((slug, body))
            behavior = self.unlock_behavior.get(slug, 'ok')
            if callable(behavior):
                return behavior(slug, body)
            if behavior == 'timeout':
                raise TimeoutError('模拟解锁超时')
            if isinstance(behavior, Exception):
                raise behavior
            return FakeResp({'data': {
                'url': 'https://115.com/s/%s' % slug,
                'access_code': '1234'}})
        raise AssertionError('unexpected url ' + url)


class HavenCase(unittest.TestCase):
    def setUp(self):
        self._old_key = plugin.HDHAVEN_APP_KEY
        plugin.HDHAVEN_APP_KEY = 'test-key'
        self.addCleanup(setattr, plugin, 'HDHAVEN_APP_KEY', self._old_key)
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.data_dir = Path(self._td.name)
        self.ledger_path = self.data_dir / 'hdhaven_ledger.json'

    def run_haven(self, harness, subs, global_cap=MISSING, ledger=None):
        params = {'hdhaven_token': 'tok', 'hdhaven_daily_budget': 100}
        if global_cap is not MISSING:
            params['hdhaven_global_max_points'] = global_cap
        if ledger is None:
            try:
                ledger = json.loads(self.ledger_path.read_text())
            except Exception:
                ledger = {}
        with mock.patch.object(urllib.request, 'urlopen', harness.urlopen):
            lines = plugin.hdhaven_chase(
                params, {'data_dir': str(self.data_dir)}, subs, {},
                RULES_OF, DISK_LABEL, harness.req, ledger,
                self.ledger_path)
        return lines, ledger

    def ledger_entry(self, slug):
        doc = json.loads(self.ledger_path.read_text())
        for key, ent in doc.items():
            if ent.get('slug') == slug or key == slug \
                    or key.endswith(':' + slug):
                return ent
        raise KeyError(slug)

    def reset_due(self):
        """清掉检查间隔与检索缓存，模拟下一轮到期（账本保留）。"""
        state_path = self.data_dir / 'hdhaven_state.json'
        try:
            state = json.loads(state_path.read_text())
        except Exception:
            state = {}
        state['last_check'] = {}
        state['cache'] = {}
        for acct in (state.get('accounts') or {}).values():
            if isinstance(acct, dict):
                acct['last_check'] = {}
                acct['cache'] = {}
                acct['detail_cache'] = {}
        state_path.write_text(json.dumps(state))
        # 同时模拟待转存退避已到期（下一轮已隔检查间隔）
        try:
            ledger = json.loads(self.ledger_path.read_text())
            for ent in ledger.values():
                if isinstance(ent, dict):
                    ent.pop('next_retry_at', None)
            self.ledger_path.write_text(json.dumps(ledger))
        except Exception:
            pass


class TestC2HavenCaps(HavenCase):
    def one(self, global_cap=MISSING, sub_cap=MISSING, rule_cap=MISSING,
            pref_cap=MISSING, price=5, row_kw=None, **harness_kw):
        # 每组合独立账本/状态，避免上一组合的链接被复用
        self.ledger_path.unlink(missing_ok=True)
        (self.data_dir / 'hdhaven_state.json').unlink(missing_ok=True)
        harness = HavenHarness({101: [haven_row(price=price,
                                                **(row_kw or {}))]},
                               **harness_kw)
        lines, _ = self.run_haven(
            harness,
            {1: haven_sub(sub_cap=sub_cap, rule_cap=rule_cap,
                          pref_cap=pref_cap)},
            global_cap=global_cap)
        return harness, '\n'.join(lines)

    def test_min_of_all_levels(self):
        cases = [
            # (global, sub, rule, pref, expected_cap or None=不解锁)
            (10, 0, 10, 10, None),      # 审查复现例
            (0, 10, 10, 10, None),
            (10, 10, 0, 10, None),
            (10, 10, 10, 0, None),
            (3, 10, 10, 10, None),
            (10, 3, 10, 10, None),
            (10, 10, 3, 10, None),
            (10, 10, 10, 3, None),
            (10, 10, 10, 10, 10),
            (MISSING, MISSING, MISSING, MISSING, 10),
            (20, MISSING, MISSING, MISSING, 20),
            (20, 15, MISSING, MISSING, 15),
            (20, 15, 12, MISSING, 12),
            (20, 15, 12, 8, 8),
            ('abc', 10, 10, 10, None),
            (10, 'abc', 10, 10, None),
            (10, 10, 'abc', 10, None),
            (10, 10, 10, 'abc', None),
            (10, '0', 10, 10, None),
            ('', 10, 10, 10, 10),
            (10, 5, 10, 10, 5),
        ]
        for g, s, r, p, cap in cases:
            with self.subTest(global_cap=g, sub=s, rule=r, pref=p):
                self.reset_due()
                harness, text = self.one(global_cap=g, sub_cap=s,
                                         rule_cap=r, pref_cap=p)
                if cap is None:
                    self.assertEqual([], harness.unlock_calls, text)
                    self.assertEqual([], harness.transfer_calls, text)
                else:
                    self.assertEqual(1, len(harness.unlock_calls), text)
                    slug, body = harness.unlock_calls[0]
                    # 授权 = min(有效上限, 已确认价 5)
                    self.assertEqual({'max_points': min(cap, 5)}, body, text)
                    self.assertIn('上限%d分' % cap, text)
                    self.assertEqual(1, len(harness.transfer_calls), text)

    def test_zero_cap_free_and_unlocked_only(self):
        harness, text = self.one(global_cap=0, price=0)
        self.assertEqual([('s1', {'max_points': 0})],
                         harness.unlock_calls, text)
        self.reset_due()
        harness, text = self.one(global_cap=0, price=5,
                                 row_kw={'is_unlocked': True})
        self.assertEqual([('s1', {'max_points': 0})],
                         harness.unlock_calls, text)

    def test_unknown_price_never_unlocks(self):
        for price in (MISSING, None, 'abc', -1, True, 2.5):
            with self.subTest(price=price):
                self.reset_due()
                harness, text = self.one(global_cap=10, price=price)
                self.assertEqual([], harness.unlock_calls, text)
                self.assertEqual([], harness.transfer_calls, text)

    def test_all_rules_disabled_no_search_no_unlock(self):
        harness = HavenHarness({101: [haven_row()]})
        sub = haven_sub(rules=[{'target_provider': '115',
                                'enabled': False, 'max_points': 10}])
        lines, _ = self.run_haven(harness, {1: sub}, global_cap=10)
        text = '\n'.join(lines)
        self.assertEqual([], harness.search_calls, text)
        self.assertEqual([], harness.unlock_calls, text)
        self.assertEqual([], harness.transfer_calls, text)
        self.assertIn('停用', text)

    def test_legacy_no_rules_sub_zero_blocks(self):
        harness = HavenHarness({101: [haven_row()]})
        sub = haven_sub(sub_cap=0, rules=MISSING)
        del sub['rules']
        lines, _ = self.run_haven(harness, {1: sub}, global_cap=10)
        self.assertEqual([], harness.unlock_calls, '\n'.join(lines))

    def test_legacy_no_rules_default_cap(self):
        harness = HavenHarness({101: [haven_row()]})
        sub = haven_sub(rules=MISSING)
        del sub['rules']
        lines, _ = self.run_haven(harness, {1: sub}, global_cap=10)
        self.assertEqual([('s1', {'max_points': 5})],
                         harness.unlock_calls, '\n'.join(lines))


class TestC3UnlockAccounting(HavenCase):
    def many_subs(self, n, price=5):
        subs, rows = {}, {}
        for i in range(1, n + 1):
            subs[i] = haven_sub(sid=i, sub_cap=10, rule_cap=10,
                                pref_cap=10)
            rows[100 + i] = [haven_row(slug='s%d' % i, price=price)]
        return subs, rows

    def test_12_transfer_fail_unlock_at_most_10(self):
        subs, rows = self.many_subs(12)
        harness = HavenHarness(rows, balance=1000, transfer_fail=True)
        # /me 刷新余额：随已发解锁数递减，模拟接口实际余额
        harness.me_balances = None
        orig_urlopen = harness.urlopen

        def urlopen(req, timeout=None):
            if req.full_url.endswith('/me'):
                harness.balance = 1000 - 5 * len(harness.unlock_calls)
            return orig_urlopen(req, timeout)

        harness.urlopen = urlopen
        lines, ledger = self.run_haven(harness, subs, global_cap=10)
        text = '\n'.join(lines)
        self.assertLessEqual(len(harness.unlock_calls), 10, text)
        self.assertEqual(10, len(harness.unlock_calls), text)
        self.assertEqual(10, len(harness.transfer_calls), text)
        self.assertIn('栖影积分余额950', text)
        saved = json.loads(self.ledger_path.read_text())
        self.assertEqual(10, len(saved), text)
        for ent in saved.values():
            self.assertTrue(ent['share_url'])
            self.assertFalse(ent['transferred'])

    def test_unlock_failure_also_consumes_round_quota(self):
        subs, rows = self.many_subs(12)
        behavior = {('s%d' % i): http_error('u', 400,
                                            {'message': '积分超上限'})
                    for i in range(1, 13)}
        harness = HavenHarness(rows, unlock_behavior=behavior)
        lines, _ = self.run_haven(harness, subs, global_cap=10)
        self.assertEqual(10, len(harness.unlock_calls), '\n'.join(lines))
        self.assertEqual([], harness.transfer_calls)

    def test_reused_link_no_unlock_no_quota(self):
        subs, rows = self.many_subs(11)
        ledger = {'s1': {'slug': 's1',
                         'account_scope': plugin._haven_account_scope('tok'),
                         'subscription_id': 1, 'target': '115',
                         'episode': 5, 'points': 5,
                         'share_url': 'https://115.com/s/s1',
                         'access_code': '1234', 'transferred': False,
                         'at': 1}}
        harness = HavenHarness(rows, balance=1000)
        lines, _ = self.run_haven(harness, subs, global_cap=10,
                                  ledger=ledger)
        text = '\n'.join(lines)
        self.assertEqual(10, len(harness.unlock_calls), text)
        self.assertNotIn('s1', [s for s, _ in harness.unlock_calls], text)
        self.assertEqual(11, len(harness.transfer_calls), text)
        self.assertNotIn('本轮解锁已达', text)

    def test_balance_from_unlock_response(self):
        subs, rows = self.many_subs(2)
        rows[102] = [haven_row(slug='s2', price=95)]
        for s in subs.values():
            s['preferences'] = {'max_points': 100}
            s['rules'][0]['max_points'] = 100
            s['rules'][0]['preferences'] = {'max_points': 100}

        def unlock_s1(slug, body):
            return FakeResp({'data': {
                'url': 'https://115.com/s/s1', 'access_code': '1234',
                'points_used': 7, 'balance': 90}})

        harness = HavenHarness(rows, balance=100,
                               unlock_behavior={'s1': unlock_s1})
        lines, ledger = self.run_haven(harness, subs, global_cap=100)
        text = '\n'.join(lines)
        # 实际余额 90 < 第二部 95 分，不得再解锁
        self.assertEqual(1, len(harness.unlock_calls), text)
        self.assertIn('栖影积分余额90', text)
        ent = self.ledger_entry('s1')
        self.assertEqual(7, ent['points_charged'])
        self.assertTrue(ent['charge_confirmed'])
        self.assertEqual('分享者', ent['sharer'])
        self.assertEqual('1080p', ent['resource_meta']['resolution'])
        self.assertEqual(90, ent['balance_after'])
        self.assertTrue(ent['transferred'])

    def test_balance_refreshed_via_me_after_unlock(self):
        subs, rows = self.many_subs(2)
        rows[102] = [haven_row(slug='s2', price=95)]
        for s in subs.values():
            s['preferences'] = {'max_points': 100}
            s['rules'][0]['max_points'] = 100
            s['rules'][0]['preferences'] = {'max_points': 100}
        # 首次 /me=100，解锁后刷新 /me=90（实际扣了 10，非标价 5）
        harness = HavenHarness(rows, me_balances=[100, 90])
        lines, _ = self.run_haven(harness, subs, global_cap=100)
        text = '\n'.join(lines)
        self.assertEqual(1, len(harness.unlock_calls), text)
        self.assertIn('栖影积分余额90', text)
        ent = self.ledger_entry('s1')
        self.assertEqual(90, ent['balance_after'])
        self.assertTrue(ent['share_url'])

    def test_unknown_unlock_result_no_blind_retry(self):
        subs, rows = self.many_subs(1)
        harness = HavenHarness(rows, unlock_behavior={'s1': 'timeout'})
        lines, _ = self.run_haven(harness, subs, global_cap=10)
        text = '\n'.join(lines)
        self.assertEqual(1, len(harness.unlock_calls), text)
        self.assertEqual([], harness.transfer_calls, text)
        ent = self.ledger_entry('s1')
        self.assertEqual('unknown', ent['unlock_state'])
        self.assertFalse(ent.get('share_url'))
        # 下一轮：检索仍显示未解锁 -> 先核对，禁止盲目重解锁
        self.reset_due()
        harness2 = HavenHarness(rows)
        lines, _ = self.run_haven(harness2, subs, global_cap=10)
        text = '\n'.join(lines)
        self.assertEqual([], harness2.unlock_calls, text)
        self.assertIn('结果不明', text)
        # 核对到已解锁后，只以 max_points=0 取链接，不再扣分
        self.reset_due()
        rows_owned = {101: [haven_row(slug='s1', price=5,
                                      is_unlocked=True)]}
        harness3 = HavenHarness(rows_owned)
        lines, _ = self.run_haven(harness3, subs, global_cap=10)
        text = '\n'.join(lines)
        self.assertEqual([('s1', {'max_points': 0})],
                         harness3.unlock_calls, text)
        self.assertEqual(1, len(harness3.transfer_calls), text)

    def test_unlock_no_url_and_5xx_are_unknown(self):
        for behavior in (
                lambda slug, body: FakeResp({'data': {}}),
                http_error('u', 500, {'message': 'server error'})):
            with self.subTest(behavior=behavior):
                self.ledger_path.unlink(missing_ok=True)
                (self.data_dir / 'hdhaven_state.json').unlink(
                    missing_ok=True)
                subs, rows = self.many_subs(1)
                harness = HavenHarness(
                    rows, unlock_behavior={'s1': behavior})
                lines, _ = self.run_haven(harness, subs, global_cap=10)
                text = '\n'.join(lines)
                self.assertEqual(1, len(harness.unlock_calls), text)
                self.assertEqual([], harness.transfer_calls, text)
                ent = self.ledger_entry('s1')
                self.assertEqual('unknown', ent['unlock_state'])
                self.reset_due()
                harness2 = HavenHarness(rows)
                lines, _ = self.run_haven(harness2, subs, global_cap=10)
                self.assertEqual([], harness2.unlock_calls,
                                 '\n'.join(lines))

    def test_definite_unlock_failure_can_retry_next_round(self):
        subs, rows = self.many_subs(1)
        harness = HavenHarness(rows, unlock_behavior={
            's1': http_error('u', 400, {'message': '积分超上限'})})
        lines, _ = self.run_haven(harness, subs, global_cap=10)
        self.assertEqual(1, len(harness.unlock_calls), '\n'.join(lines))
        ent = self.ledger_entry('s1')
        self.assertEqual('failed', ent['unlock_state'])
        self.reset_due()
        harness2 = HavenHarness(rows)
        lines, _ = self.run_haven(harness2, subs, global_cap=10)
        self.assertEqual(1, len(harness2.unlock_calls), '\n'.join(lines))
        self.assertEqual(1, len(harness2.transfer_calls), '\n'.join(lines))

    def test_transfer_fail_keeps_link_and_balance(self):
        subs, rows = self.many_subs(1)
        harness = HavenHarness(rows, balance=100, transfer_fail=True,
                               me_balances=[100, 95])
        lines, _ = self.run_haven(harness, subs, global_cap=10)
        text = '\n'.join(lines)
        ent = self.ledger_entry('s1')
        self.assertTrue(ent['share_url'])
        self.assertFalse(ent['transferred'])
        self.assertEqual(95, ent['balance_after'])
        self.assertIn('栖影积分余额95', text)
        # 下一轮复用链接重试转存，零解锁
        self.reset_due()
        harness2 = HavenHarness(rows, balance=95)
        lines, _ = self.run_haven(harness2, subs, global_cap=10)
        text = '\n'.join(lines)
        self.assertEqual([], harness2.unlock_calls, text)
        self.assertEqual(1, len(harness2.transfer_calls), text)
        ent = self.ledger_entry('s1')
        self.assertTrue(ent['transferred'])


if __name__ == '__main__':
    unittest.main()
