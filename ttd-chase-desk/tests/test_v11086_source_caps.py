"""v1.10.87 回归：分来源积分上限（Re0/栖影/聚影）。

留空继承该路原有效上限；填了只压该路 min(原上限, 分来源)；
填 0 只放免费/已解锁；其他路不受影响。全部模拟接口。
"""
import importlib.util, io, json, tempfile, unittest, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'ttd_chase_v11086', ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sub(cap=10):
    return {'id': 1, 'title': '测试剧', 'enabled': True,
            'target_provider': '115', 'tmdb_id': 111,
            'media_type': 'tv', 'interval_minutes': 360,
            'preferences': {'max_points': cap},
            'rules': [{'id': 1, 'target_provider': '115',
                       'enabled': True, 'max_points': cap,
                       'preferences': {'max_points': cap}}]}


def re0_cand(price=5, **kw):
    cand = {'source': 're0', 'provider': '115',
            'target_provider': '115', 'slug': 'r1',
            'share_url': 'https://115.com/s/r1', 'episode_end': 5,
            'unlock_points': price}
    cand.update(kw)
    return {'id': 9001, 'subscription_id': 1, 'status': 'skipped',
            'candidate': cand}


def jy_row(price=None, **kw):
    row = {'title': '测试剧 S01', 'url': 'https://115.com/s/jy5',
           'provider': '115', 'season': 1, 'episode_end': 5,
           'resolution': '1080p'}
    if price is not None:
        row['unlock_points'] = price
    row.update(kw)
    return row


class ChaseCase(unittest.TestCase):
    def run_chase(self, params=None, cands=None, jy_rows=None,
                  sub_cap=10, receipt=None, haven_rows=None):
        transfers = []
        self.unlocks = []

        def fake(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if url.endswith('/me'):
                return FakeResp(json.dumps({'data': {'points': 1000}}).encode())
            if url.endswith('/unlock'):
                self.unlocks.append(body)
                return FakeResp(json.dumps({'data': {'url': 'https://115.com/s/hd'}}).encode())
            if '/candidates' in url:
                return FakeResp(json.dumps(
                    {'data': cands or []}).encode())
            if url.endswith('/resources/search'):
                src = str(body.get('sources'))
                items = ((jy_rows or []) if 'juying' in src else
                         (haven_rows or []) if 'hdhaven' in src else [])
                return FakeResp(json.dumps(
                    {'data': {'items': items,
                              'errors': []}}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                return FakeResp(json.dumps(
                    receipt or {'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps(
                    {'data': [sub(sub_cap)]}).encode())
            return FakeResp(json.dumps({'success': True}).encode())

        p = {'token': 't', 'hdhaven_enabled': False,
             'pansou_enabled': False, 'juying_enabled': True}
        p.update(params or {})
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(urllib.request, 'urlopen', fake):
                msg = plugin.chase_fix(p, {'data_dir': td})
            ledger = Path(td) / 'juying_ledger.json'
            self.jy_entries = (list(json.loads(ledger.read_text(encoding='utf-8')).values())
                               if ledger.exists() else [])
        return msg, transfers


class TestStationOrder(ChaseCase):
    order = 'juying,hdhaven,re0,pansou'

    def test_same_quality_free_then_site_then_price(self):
        for price, owned, order, cap, winner in (
                (1, False, '', 10, 're0'),
                (1, False, self.order, 10, 'juying'),
                (1, False, self.order, 2, 're0'),
                (0, False, self.order, 10, 're0'),
                (8, True, self.order, 10, 're0')):
            with self.subTest(price=price, owned=owned, order=order, cap=cap):
                msg, calls = self.run_chase(
                    {'source_order': order, 'juying_max_points': cap},
                    [re0_cand(price, season=1, resolution='1080p', is_unlocked=owned)],
                    [jy_row(5)])
                self.assertEqual(1, len(calls), msg)
                self.assertIn(winner, calls[0]['source'], msg)

    def test_haven_precheck_agrees_with_unlock_and_fallback(self):
        row = {'provider': '115', 'episode_end': 5, 'season': 1, 'slug': 'hd',
               'title': '测试剧 S01E05', 'resolution': ['1080p'], 'unlock_points': 5}
        for price, limit, unlock in ((1, 10, True), (0, 10, False), (1, 3, False)):
            with self.subTest(price=price, limit=limit):
                msg, calls = self.run_chase(
                    {'source_order': self.order, 'hdhaven_enabled': True,
                     'hdhaven_token': 'test', 'hdhaven_max_points': limit},
                    [re0_cand(price, season=1, resolution='1080p')], haven_rows=[row])
                self.assertEqual(len(calls), 1, msg)
                self.assertEqual(bool(self.unlocks), unlock, msg)

    def test_enabled_free_pansou_beats_first_paid_source(self):
        cand = re0_cand(0, season=1, resolution='1080p', source='plugin:ttd-pansou:pansou')
        msg, calls = self.run_chase({'source_order': self.order, 'pansou_enabled': True},
                                    [cand], [jy_row(5)])
        self.assertEqual(len(calls), 1, msg)
        self.assertIn('pansou', calls[0]['source'], msg)

    def test_ranking_never_beats_gap_newer_quality_or_share(self):
        def key(source, price, ep=5, quality=3, size=10, **kw):
            priority = plugin._source_priority({'source_order': self.order}, {}, '115', source)
            return plugin._pool_key(1, {'end': ep}, price,
                                    {'rank': (quality, 0, 0, 0, 0, 0, size)},
                                    priority=priority, **kw)
        best = key('juying', 1)
        self.assertLess(key('re0', 5, ep=2, gap=True), best)
        self.assertLess(key('re0', 5, ep=6), best)
        self.assertLess(key('re0', 5, quality=4), best)
        self.assertLess(key('re0', 0, size=1), best)
        self.assertLess(key('re0', 1), key('juying', 0, offline=True))
        self.assertLess(best, key('juying', 2))
        self.assertLess(key('juying', 5, movie=True), key('re0', 2, movie=True))

    def test_order_save_restore_and_subscription_override(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': str(Path(td) / 'data')}
            Path(td, 'data').mkdir()
            plugin._save_settings({'token': 't'}, {'source_order': self.order}, ctx)
            for invalid in ('re0,re0,juying,pansou', 're0,other', 1):
                with self.assertRaises(ValueError):
                    plugin._save_settings({}, {'source_order': invalid}, ctx)
            params = plugin._merged_params({'source_order': ''}, ctx)
            self.assertEqual(params['source_order'], self.order)
            custom = 're0,hdhaven,juying,pansou'
            current = sub()
            current.update(plugin._guard_patch_body(current))
            payload = {'id': 1, 'changed': ['source_order'], 'disks': ['115']}
            with mock.patch.object(plugin, '_get_sub', return_value=current), \
                    mock.patch.object(plugin, '_page_req') as request:
                for override in (custom, ''):
                    result = plugin._edit_sub(params, dict(payload, source_order=override), ctx)
                    self.assertEqual(result['source_order'], override)
                    for restored in (plugin._guard_restore_readonly([current], ctx)[0],
                                     plugin._enforce_guard([current], request, ctx)[0]):
                        rank = plugin._source_priority(params, restored, '115', 're0')
                        self.assertEqual(rank[0], 0 if override else 2)
                request.assert_not_called()


class TestMixedSources(ChaseCase):
    def test_disabled_source_excluded_even_when_free(self):
        for kind in ('hdhaven', 'juying', 'pansou'):
            with self.subTest(source=kind):
                _, calls = self.run_chase({kind + '_enabled': False}, [
                    re0_cand(0, source=f'plugin:ttd-{kind}:{kind}')])
                self.assertEqual(calls, [])

    def test_log_uses_matching_source_cap(self):
        params = {'hdhaven_enabled': True, 're0_max_points': 0,
                  'hdhaven_max_points': 10}
        cands = [re0_cand(5, source='plugin:ttd-hdhaven:hdhaven')]
        msg, calls = self.run_chase(params, cands)
        self.assertEqual(len(calls), 1)
        self.assertIn('栖影上限10分', msg)
        self.assertNotIn('上限0分', msg)
        params['hdhaven_max_points'] = 0
        self.assertEqual(self.run_chase(params, cands)[1], [])

    def test_ledger_records_receipt_before_persisting(self):
        for fields, charged in (({'points_spent': 0}, 0),
                                ({'data': {'points_spent': 2}}, 2), ({}, None)):
            with self.subTest(charged=charged):
                self.run_chase(jy_rows=[jy_row(5)],
                               receipt={'message': '已转存', **fields})
                entry, = self.jy_entries
                self.assertEqual(entry['points_listed'], 5)
                self.assertEqual(entry['points_charged'], charged)
                self.assertEqual(entry['charge_confirmed'], charged is not None)
                self.assertEqual(entry['points'], charged if charged is not None else 5)


class TestCapMath(unittest.TestCase):
    def test_blank_inherits_and_filled_takes_min(self):
        s, r = sub(10), sub(10)['rules'][0]
        for src in ('re0', 'hdhaven', 'juying'):
            self.assertEqual(10, plugin._cap_for_source(
                {}, src, s, r, 10))
            self.assertEqual(10, plugin._cap_for_source(
                {plugin.SOURCE_CAP_FIELDS[src]: ''}, src, s, r, 10))
            self.assertEqual(3, plugin._cap_for_source(
                {plugin.SOURCE_CAP_FIELDS[src]: 3}, src, s, r, 10))
            self.assertEqual(0, plugin._cap_for_source(
                {plugin.SOURCE_CAP_FIELDS[src]: 0}, src, s, r, 10))
            # 分来源填高不放宽原上限
            self.assertEqual(10, plugin._cap_for_source(
                {plugin.SOURCE_CAP_FIELDS[src]: 99}, src, s, r, 10))
            # 非法值禁付费
            self.assertEqual(0, plugin._cap_for_source(
                {plugin.SOURCE_CAP_FIELDS[src]: 'abc'}, src, s, r, 10))

    def test_other_source_field_does_not_press(self):
        s, r = sub(10), sub(10)['rules'][0]
        self.assertEqual(10, plugin._cap_for_source(
            {'re0_max_points': 0}, 'juying', s, r, 10))
        self.assertEqual(10, plugin._cap_for_source(
            {'juying_max_points': 0}, 're0', s, r, 10))
        self.assertEqual(10, plugin._cap_for_source(
            {'hdhaven_max_points': 0}, 're0', s, r, 10))


class TestRe0(ChaseCase):
    def test_blank_inherits(self):
        msg, tr = self.run_chase(cands=[re0_cand(5)])
        self.assertEqual(1, len(tr), msg)

    def test_low_cap_blocks_paid(self):
        msg, tr = self.run_chase({'re0_max_points': 3},
                                 cands=[re0_cand(5)])
        self.assertEqual([], tr, msg)
        self.assertIn('积分超上限', msg)
        self.assertIn('上限3分', msg)

    def test_zero_only_free_or_unlocked(self):
        msg, tr = self.run_chase({'re0_max_points': 0},
                                 cands=[re0_cand(5)])
        self.assertEqual([], tr, msg)
        msg, tr = self.run_chase({'re0_max_points': 0},
                                 cands=[re0_cand(0)])
        self.assertEqual(1, len(tr), msg)
        msg, tr = self.run_chase(
            {'re0_max_points': 0},
            cands=[re0_cand(5, is_unlocked=True)])
        self.assertEqual(1, len(tr), msg)


class TestJuying(ChaseCase):
    def test_blank_inherits_priced_row(self):
        msg, tr = self.run_chase(jy_rows=[jy_row(5)])
        self.assertEqual(1, len(tr), msg)

    def test_low_cap_blocks_priced_row(self):
        msg, tr = self.run_chase({'juying_max_points': 3},
                                 jy_rows=[jy_row(5)])
        self.assertEqual([], tr, msg)
        self.assertIn('积分超上限', msg)

    def test_zero_only_free(self):
        msg, tr = self.run_chase({'juying_max_points': 0},
                                 jy_rows=[jy_row(5)])
        self.assertEqual([], tr, msg)
        msg, tr = self.run_chase({'juying_max_points': 0},
                                 jy_rows=[jy_row(0)])
        self.assertEqual(1, len(tr), msg)
        # 直链无价格字段按免费，填 0 仍可转
        msg, tr = self.run_chase({'juying_max_points': 0},
                                 jy_rows=[jy_row()])
        self.assertEqual(1, len(tr), msg)
        # 已解锁按 0 分放行
        msg, tr = self.run_chase(
            {'juying_max_points': 0},
            jy_rows=[jy_row(5, is_unlocked=True)])
        self.assertEqual(1, len(tr), msg)

    def test_unknown_price_blocked(self):
        msg, tr = self.run_chase(
            jy_rows=[jy_row(points_known=False)])
        self.assertEqual([], tr, msg)
        self.assertIn('价格未知', msg)


class TestCrossSource(ChaseCase):
    def test_re0_zero_juying_still_transfers(self):
        msg, tr = self.run_chase(
            {'re0_max_points': 0},
            cands=[re0_cand(5)], jy_rows=[jy_row(5)])
        self.assertEqual(1, len(tr), msg)
        self.assertIn('juying', tr[0]['source'])

    def test_juying_zero_re0_still_transfers(self):
        msg, tr = self.run_chase(
            {'juying_max_points': 0},
            cands=[re0_cand(5)], jy_rows=[jy_row(5)])
        self.assertEqual(1, len(tr), msg)
        self.assertNotIn('juying', str(tr[0].get('source')))


class TestHdhaven(unittest.TestCase):
    def setUp(self):
        self._old = plugin.HDHAVEN_RELAY_BASE
        self.addCleanup(setattr, plugin, 'HDHAVEN_RELAY_BASE', self._old)

    def run_haven(self, params, price=5, **row_kw):
        unlocks, transfers = [], []
        row = {'provider': '115', 'episode_end': 5, 'slug': 's1',
               'title': '测试剧 第5集', 'resolution': ['1080p'],
               'unlock_points': price}
        row.update(row_kw)

        def req(path, method='GET', data=None):
            if path.endswith('/resources/search'):
                return {'data': {'items': [row], 'errors': []}}
            if path.endswith('/resources/transfer'):
                transfers.append(data)
                return {'message': '已转存'}
            raise AssertionError(path)

        def urlopen(req_, timeout=None):
            url = req_.full_url
            if url.endswith('/me'):
                return FakeResp(json.dumps(
                    {'data': {'points': 1000}}).encode())
            if url.endswith('/unlock'):
                unlocks.append(json.loads(req_.data.decode()))
                return FakeResp(json.dumps({'data': {
                    'url': 'https://115.com/s/s1',
                    'access_code': '1234'}}).encode())
            raise AssertionError(url)

        p = {'hdhaven_token': 'tok', 'hdhaven_daily_budget': 100,
             'hdhaven_global_max_points': 10}
        p.update(params)
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(urllib.request, 'urlopen', urlopen):
                lines = plugin.hdhaven_chase(
                    p, {'data_dir': td}, {1: sub(10)}, {},
                    plugin._rules_of,
                    {'115': '115 网盘'}, req, {},
                    Path(td) / 'hdhaven_ledger.json')
        return '\n'.join(lines), unlocks, transfers

    def test_blank_inherits(self):
        msg, unlocks, tr = self.run_haven({})
        self.assertEqual([{'max_points': 5}], unlocks, msg)
        self.assertEqual(1, len(tr), msg)

    def test_low_cap_blocks(self):
        msg, unlocks, tr = self.run_haven({'hdhaven_max_points': 3})
        self.assertEqual([], unlocks, msg)
        self.assertEqual([], tr, msg)
        self.assertIn('上限3分', msg)

    def test_zero_only_free(self):
        msg, unlocks, tr = self.run_haven({'hdhaven_max_points': 0})
        self.assertEqual([], unlocks, msg)
        msg, unlocks, tr = self.run_haven(
            {'hdhaven_max_points': 0}, price=0)
        self.assertEqual([{'max_points': 0}], unlocks, msg)
        self.assertEqual(1, len(tr), msg)


class TestSettings(unittest.TestCase):
    def test_save_get_roundtrip_and_preserve(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': str(Path(td) / 'data')}
            Path(td, 'data').mkdir()
            params = {'token': 't', 'enabled': True,
                      're0_max_points': 7}
            out = plugin._save_settings(params, {
                'enabled': True, 'hdhaven_enabled': True,
                'hdhaven_global_max_points': 10,
                're0_max_points': '', 'hdhaven_max_points': 3,
                'juying_max_points': 0}, ctx)
            s = out['settings']
            self.assertIsNone(s['re0_max_points'])
            self.assertEqual(3, s['hdhaven_max_points'])
            self.assertEqual(0, s['juying_max_points'])
            saved = json.loads(
                Path(td, 'settings.json').read_text())['params']
            self.assertEqual('', saved['re0_max_points'])
            self.assertEqual(3, saved['hdhaven_max_points'])
            # payload 没带分来源字段时保留原值
            out = plugin._save_settings(saved, {
                'enabled': True, 'hdhaven_enabled': True,
                'hdhaven_global_max_points': 10}, ctx)
            self.assertEqual(3, out['settings']['hdhaven_max_points'])
            self.assertEqual(0, out['settings']['juying_max_points'])
            got = plugin._settings_dict(saved, ctx)
            self.assertIsNone(got['re0_max_points'])
            self.assertEqual(3, got['hdhaven_max_points'])

    def test_save_rejects_bad_value(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': str(Path(td) / 'data')}
            Path(td, 'data').mkdir()
            with self.assertRaises(ValueError):
                plugin._save_settings(
                    {'token': 't', 'enabled': True},
                    {'enabled': True, 'hdhaven_enabled': True,
                     'hdhaven_global_max_points': 10,
                     're0_max_points': 'abc'}, ctx)


class TestFrontendAlignment(unittest.TestCase):
    def test_page_and_manifest(self):
        js = (ROOT / 'page.js').read_text(encoding='utf-8')
        for fid, field in (('set-re0-points', 're0_max_points'),
                           ('set-hd-src-points', 'hdhaven_max_points'),
                           ('set-jy-points', 'juying_max_points')):
            self.assertIn(fid, js)
            self.assertIn(field, js)
        self.assertIn('分来源积分上限', js)
        self.assertIn('留空继承全局/订阅原上限', js)
        self.assertIn('填 0 只转免费/已解锁', js)
        self.assertIn('跟随洗版策略', js)
        self.assertNotIn('保留原设置', js)
        self.assertIn('cd-save-bar', js)
        self.assertIn('const dirty = snap() !== savedSnap', js)
        meta = json.loads((ROOT / 'plugin.json').read_text(
            encoding='utf-8'))
        self.assertEqual(plugin.__version__, meta['version'])
        inputs = {i['name']: i for i in meta['inputs']}
        for field in ('re0_max_points', 'hdhaven_max_points',
                      'juying_max_points'):
            self.assertEqual('', inputs[field]['default'])
            self.assertIn('留空继承', inputs[field]['help'])


if __name__ == '__main__':
    unittest.main()


class TestQualityKeepClear(unittest.TestCase):
    """同版修：明确选「跟随洗版策略」清 resolutions，未改不误清。"""

    def current(self):
        return {'media_type': 'tv', 'metadata': {},
                'preferences': {'max_points': 10,
                                'resolutions': ['2160p', '1080p']},
                'rules': [
                    {'target_provider': '115', 'enabled': True,
                     'max_points': 10,
                     'preferences': {'max_points': 10,
                                     'resolutions': ['2160p', '1080p']}},
                    {'target_provider': 'guangya', 'enabled': True,
                     'max_points': 10,
                     'preferences': {'max_points': 10,
                                     'resolutions': ['1080p', '2160p']}}]}

    def payload(self, quality, changed_marker):
        p = {'disks': ['115', 'guangya'], 'points': 10,
             'interval': 360, 'season': 0, 'quality': quality,
             'sharer': '', 'keywords': ''}
        if changed_marker is not None:
            p['changed'] = changed_marker
        return p

    def test_explicit_keep_clears_all(self):
        out = plugin._sub_payload(
            self.payload('keep', ['quality']), self.current())
        self.assertNotIn('resolutions', out['preferences'])
        for rule in out['rules']:
            self.assertNotIn('resolutions', rule['preferences'])
            self.assertEqual(10, rule['preferences']['max_points'])

    def test_unchanged_quality_keeps_each_disk(self):
        out = plugin._sub_payload(
            self.payload('2160p', ['points']), self.current())
        self.assertEqual(['2160p', '1080p'],
                         out['preferences']['resolutions'])
        by = {r['target_provider']: r for r in out['rules']}
        self.assertEqual(['2160p', '1080p'],
                         by['115']['preferences']['resolutions'])
        self.assertEqual(['1080p', '2160p'],
                         by['guangya']['preferences']['resolutions'])

    def test_keep_without_changed_flag_does_not_clear(self):
        for changed in ([], None):
            out = plugin._sub_payload(
                self.payload('keep', changed), self.current())
            self.assertEqual(['2160p', '1080p'],
                             out['preferences']['resolutions'])
            for rule in out['rules']:
                self.assertIn('resolutions', rule['preferences'])

    def test_explicit_1080_sets_all(self):
        out = plugin._sub_payload(
            self.payload('1080p', ['quality']), self.current())
        self.assertEqual(['1080p', '2160p'],
                         out['preferences']['resolutions'])
        for rule in out['rules']:
            self.assertEqual(['1080p', '2160p'],
                             rule['preferences']['resolutions'])
