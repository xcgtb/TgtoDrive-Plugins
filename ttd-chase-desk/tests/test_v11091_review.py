"""v1.10.91 审查修复回归：动作登记/busy分读写/库存补扫/时区/
多盘齐套/回执累积/候选补拉/pending与轻量刷新。"""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / 'page.js').read_text(encoding='utf-8')


def node_eval(segment, checks=''):
    code = segment + '\n' + checks
    r = subprocess.run(['node', '-e', code], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr + r.stdout


class ManifestAndBusy(unittest.TestCase):
    def test_action_registered_and_version_aligned(self):
        meta = json.loads((ROOT / 'plugin.json').read_text())
        self.assertEqual(meta["version"], M.__version__)
        self.assertTrue((ROOT / 'README.md').read_text()
                        .startswith('# 追更订阅 v' + M.__version__))
        actions = meta['sidebar'][0]['actions']
        self.assertIn('list_subs_patch', actions)
        # page 调用与 plugin 处理分支参数一致：补丁无 payload、非 light
        self.assertIn("call('list_subs_patch')", PAGE)
        src = (ROOT / 'plugin.py').read_text()
        self.assertIn("action in ('list_subs', 'list_subs_patch')", src)
        self.assertIn("and action == 'list_subs')", src)

    def test_busy_retry_read_write_and_code_priority(self):
        seg = PAGE[PAGE.index('const READ_ACTIONS'):
                   PAGE.index('const LOW_ACTIONS')]
        node_eval(seg, """
const assert = require('assert');
// 写动作：文案操作暂不可用但带 PLUGIN_BUSY 要重试
assert.strictEqual(isBusyRetry('run_now',
  {code: 'PLUGIN_BUSY'}, '操作暂不可用'), true);
assert.strictEqual(isBusyRetry('run_now', null,
  '操作暂不可用 (PLUGIN_BUSY)'), true);
// 写动作：只有 busy 文案、无明确错误码不重试（防重复提交）
assert.strictEqual(isBusyRetry('run_now', null, '正在运行，请稍候'), false);
assert.strictEqual(isBusyRetry('add_sub', null, '稍后重试'), false);
// 错误码优先于文案：非 busy 码不重试
assert.strictEqual(isBusyRetry('list_subs',
  {code: 'VALIDATION'}, '正在运行'), false);
assert.strictEqual(isBusyRetry('run_now',
  {error_code: 'PLUGIN_BUSY'}, '操作暂不可用'), true);
// 读动作 busy 文案重试；pending_add 取走算写不在读集合
assert.strictEqual(isBusyRetry('list_subs', null, '正在运行，请稍候'), true);
assert.strictEqual(READ_ACTIONS.has('pending_add'), false);
""")
        self.assertIn('结果可能已提交，请先刷新或看追更记录核实', PAGE)


class InventoryMixedMapping(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.ctx = {'data_dir': temp.name}

    def put(self, folder, ep):
        show = folder / '甲 {tmdb-11501}' / 'Season 1'
        show.mkdir(parents=True, exist_ok=True)
        (show / ('甲.S01E%02d.strm' % ep)).write_text('x')

    def sub(self, mapped):
        return {'id': 7, 'tmdb_id': 11501, 'media_type': 'tv',
                'title': '甲', 'rules': [
                    {'target_provider': '115',
                     'strm_root': str(mapped)},
                    {'target_provider': '123'}]}

    def test_share_and_unmapped_disk_scanned_no_false_revoke(self):
        mapped = self.base / '115网盘' / '影视媒体库'
        self.put(mapped, 1)
        self.put(mapped, 3)
        self.put(self.base / '分享影视库', 2)      # 分享库补扫
        for ep in (1, 2, 3):
            self.put(self.base / '123网盘', ep)    # 未映射盘补扫
        key = (7, '115', 1)
        episodes = {key: {'eps': {1, 2, 3}, 'baseline': True,
                          'floor': 0, 'pending': {2: 0}}}
        have = {}
        with mock.patch.object(M, '_STRM_BASES', (self.base, self.base)):
            inv = M._merge_inventory(
                self.ctx, [self.sub(mapped)], have, episodes,
                now=time.time())
        self.assertEqual(episodes[key]['eps'], {1, 2, 3})
        self.assertEqual(episodes[key]['pending'], {})  # E2 落地销等待
        self.assertEqual(have.get((7, '123', 1)), 3)
        self.assertIn((11501, '115'), inv)
        self.assertIn((11501, '123'), inv)

    def test_uncovered_entry_only_adds_never_revokes(self):
        mapped = self.base / '映射库'
        self.put(mapped, 1)
        self.put(mapped, 3)
        key = (7, '115', 1)
        episodes = {key: {'eps': {1, 2, 3}, 'baseline': True,
                          'floor': 0, 'pending': {2: 0}}}
        missing = self.base / '不存在的入口'
        with mock.patch.object(M, '_STRM_BASES', (missing,)):
            M._merge_inventory(self.ctx, [self.sub(mapped)], {},
                               episodes, now=time.time())
        # 合法入口没扫到、证明不了完整：E2 不撤账
        self.assertEqual(episodes[key]['eps'], {1, 2, 3})


class FinishTimezone(unittest.TestCase):
    def detail(self, air):
        return {'status': 'Returning Series',
                'last_episode_to_air': {
                    'air_date': air, 'season_number': 1,
                    'episode_number': 10}}

    def test_offset_converted_to_utc(self):
        # -05:00 零点 = UTC 05:00，次日 UTC 04:00 真年龄 23 小时
        age = M._tmdb_air_age_hours(
            self.detail('2026-01-01T00:00:00-05:00'),
            today='2026-01-02T04:00:00+00:00')
        self.assertAlmostEqual(age, 23.0)
        self.assertFalse(M._tmdb_true_finished(
            self.detail('2026-01-01T00:00:00-05:00'), 1, 10,
            today='2026-01-02T04:00:00+00:00'))
        # +08:00 20:00 = UTC 12:00，次日 UTC 13:00 真年龄 25 小时
        age = M._tmdb_air_age_hours(
            self.detail('2026-01-01T20:00:00+08:00'),
            today='2026-01-02T13:00:00Z')
        self.assertAlmostEqual(age, 25.0)

    def test_date_precision_conservative(self):
        import datetime
        d = self.detail('2026-01-01')
        self.assertFalse(M._tmdb_true_finished(
            d, 1, 10, today=datetime.date(2026, 1, 2)))
        self.assertTrue(M._tmdb_true_finished(
            d, 1, 10, today=datetime.date(2026, 1, 3)))


class MultiTargetStop(unittest.TestCase):
    def setUp(self):
        self.sub = {'id': 7, 'media_type': 'tv', 'title': '甲',
                    'rules': [{'target_provider': '115'},
                              {'target_provider': '123'}]}
        self.detail = {'status': 'Ended', 'number_of_seasons': 1,
                       'number_of_episodes': 3,
                       'seasons': [{'season_number': 1,
                                    'episode_count': 3}]}

    def eps(self, e123):
        return {(7, '115', 1): {'eps': {1, 2, 3}},
                (7, '123', 1): {'eps': set(e123)}}

    def test_tmdb_stop_requires_all_targets(self):
        self.assertEqual(
            M._tmdb_stops(self.sub, self.eps({1, 2}), self.detail), [])
        stops = M._tmdb_stops(self.sub, self.eps({1, 2, 3}),
                              self.detail)
        self.assertIn((None, 3), stops)

    def test_stop_segments_requires_all_targets(self):
        info = {'season': 1, 'start': 1, 'end': 3,
                'is_complete': True}
        have = {(7, '115', 1): 3, (7, '123', 1): 2}
        stopped = {}
        with tempfile.TemporaryDirectory() as d:
            ctx = {'data_dir': d}
            self.assertFalse(M._stop_segments(
                ctx, stopped, 7, self.sub, info, '全集',
                self.eps({1, 2}), '115', have))
            self.assertEqual(stopped, {})
            have[(7, '123', 1)] = 3
            self.assertTrue(M._stop_segments(
                ctx, stopped, 7, self.sub, info, '全集',
                self.eps({1, 2, 3}), '115', have))
        self.assertIn('部分网盘已集齐，继续追更', PAGE)

    def test_existing_wrong_stop_heals(self):
        stopped = {(7, None): {'ep': 3, 'at': 1}}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(M, '_tmdb_detail',
                                  return_value=self.detail):
            M._derive_stopped_tmdb(
                {'data_dir': d}, {7: self.sub}, stopped,
                self.eps({1, 2}), fetch=lambda p: {})
        self.assertEqual(stopped, {})


class ReceiptAccumulation(unittest.TestCase):
    def test_window_slide_keeps_first_receipt(self):
        at = '2026-01-01T00:00:10+00:00'
        started = datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()
        a = {'id': 1, 'subscription_id': 1, 'status': 'transferred',
             'transferred_at': at,
             'candidate': {'target_provider': '115'}}
        b = {'id': 2, 'subscription_id': 2, 'status': 'transferred',
             'transferred_at': at,
             'candidate': {'target_provider': '123'}}
        windows = iter([{'data': [a]}, {'data': [b]},
                        {'data': [b]}, {'data': [b]}])
        cands, settled, pending = M._wait_body_settle(
            lambda path: next(windows), [1, 2], started,
            wait_seconds=60, poll_interval=0,
            sleep=lambda s: None, now_fn=lambda: started)
        self.assertEqual({c['id'] for c in cands}, {1, 2})
        self.assertEqual(settled, {1, 2})
        self.assertEqual(pending, set())


class CandidateRefill(unittest.TestCase):
    def cand(self, cid, sid):
        return {'id': cid, 'subscription_id': sid,
                'status': 'transferred',
                'candidate': {'target_provider': '115'}}

    def run_case(self, per, full):
        def req(params, path, **kw):
            if 'subscription_id=' in path:
                sid = int(path.rsplit('=', 1)[1])
                got = per[sid]
                if isinstance(got, Exception):
                    raise got
                return {'data': got}
            return {'data': full}
        with mock.patch.object(M, '_page_req', req):
            return M._candidates_for_subs(
                {'token': 'x'}, [{'id': 1}, {'id': 2}])

    def test_subquery_failure_refills(self):
        out = self.run_case(
            {1: [self.cand(1, 1)], 2: RuntimeError('boom')},
            [self.cand(1, 1), self.cand(2, 2)])
        self.assertEqual([c['id'] for c in out], [1, 2])

    def test_ignored_filter_refills_and_merges(self):
        out = self.run_case(
            {1: [self.cand(1, 1), self.cand(2, 2)],
             2: [self.cand(1, 1)]},
            [self.cand(1, 1), self.cand(2, 2), self.cand(3, 2)])
        self.assertEqual({c['id'] for c in out}, {1, 2, 3})
        self.assertEqual(len(out), 3)  # 去重不重复

    def test_uncovered_id_refills(self):
        out = self.run_case(
            {1: [self.cand(1, 1)], 2: []},
            [self.cand(1, 1), self.cand(2, 2)])
        self.assertEqual({c['id'] for c in out}, {1, 2})


class PendingAndLightRefresh(unittest.TestCase):
    def test_list_and_patch_do_not_consume_pending(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = {'data_dir': d}
            path = Path(d) / 'pending_add.json'
            path.write_text(json.dumps(
                {'title': '新剧', 'year': '2026',
                 'media_type': 'tv', 'entity_key': '',
                 'at': int(time.time())}))
            with mock.patch.object(
                    M, '_page_req',
                    lambda params, p, **kw: {'data': []}):
                light = M._list_subs({'token': 'x'}, ctx, light=True)
                patch = M._list_subs({'token': 'x'}, ctx, light=False)
            self.assertIsNone(light['pending'])
            self.assertIsNone(patch['pending'])
            self.assertTrue(path.exists())  # 没被列表/补丁消费
            got = M._pending_add({}, ctx)   # 明确入口才取走
            self.assertEqual(got['pending']['title'], '新剧')
            self.assertFalse(path.exists())

    def test_light_empty_does_not_overwrite_progress(self):
        seg = PAGE[PAGE.index('let pendingTaking'):
                   PAGE.index('function subsSig')]
        node_eval(seg, """
const assert = require('assert');
const prev = {subs: [{id: 1, pending: 2, pending_finish: true,
  next_episode: {air_date: '2026-01-05', episode: 31},
  targets: [{provider: '115', have_ep: 30, have_complete: false}]}]};
const next = {subs: [{id: 1, pending: 0, pending_finish: false,
  next_episode: null,
  targets: [{provider: '115', have_ep: 0, have_complete: false}]}]};
const merged = mergeProgress(prev, next).subs[0];
assert.strictEqual(merged.targets[0].have_ep, 30);
assert.strictEqual(merged.next_episode.episode, 31);
assert.strictEqual(merged.pending, 2);
assert.strictEqual(merged.pending_finish, true);
""")
        self.assertIn("call('pending_add')", PAGE)
        self.assertIn('补丁失败保留上次有效值', PAGE)
        self.assertIn('mergeProgress(data,', PAGE)



class AppendSpeedReview(unittest.TestCase):
    SUB = {'id': 7, 'title': '甲', 'tmdb_id': 11501,
           'media_type': 'tv', 'enabled': True,
           'preferences': {'max_points': 10},
           'rules': [{'target_provider': '115', 'max_points': 10,
                      'preferences': {'max_points': 10}}]}

    def fake(self, calls):
        def req(params, path, method='GET', data=None, timeout=None):
            calls.append((method, path))
            if path == '/api/media/subscriptions':
                return {'data': [json.loads(json.dumps(self.SUB))]}
            return {'data': []}
        return req

    def test_patch_guard_readonly_light_enforces(self):
        with tempfile.TemporaryDirectory() as d:
            calls = []
            with mock.patch.object(M, '_page_req', self.fake(calls)):
                M._list_subs({'token': 'x'}, {'data_dir': d},
                             light=False)
            self.assertFalse(any(m == 'PATCH' for m, _ in calls),
                             calls)  # 补充不重复整套护栏
            calls.clear()
            with mock.patch.object(M, '_page_req', self.fake(calls)):
                M._list_subs({'token': 'x'}, {'data_dir': d},
                             light=True)
            self.assertTrue(any(m == 'PATCH' for m, _ in calls),
                            calls)  # 轻量/迁移仍压护栏不削弱

    def test_verified_snapshot_first_and_rule_version(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = {'data_dir': d}
            rv = M._rule_version({**self.SUB,
                                  'targets': [{'provider': '115'}]})
            M._verified_snapshot_write(ctx, {7: {
                'rule_version': rv,
                'targets': [{'provider': '115', 'have_ep': 36,
                             'have_season': 1, 'have_complete': True}],
                'finished_stopped': True,
                'next_episode': None, 'pending': 0}}, merge=False)
            with mock.patch.object(M, '_page_req', self.fake([])):
                out = M._list_subs({'token': 'x'}, ctx, light=True)
            sub = out['subs'][0]
            self.assertEqual(sub['targets'][0]['have_ep'], 36)
            self.assertTrue(sub['finished_stopped'])
            self.assertFalse(sub['progress_pending'])
            self.assertTrue(out['checked_at'])
            # 规则版本变了不继承，首次无可靠记录显示核对中
            M._verified_snapshot_write(ctx, {7: {
                'rule_version': 'other',
                'targets': [{'provider': '115', 'have_ep': 36}]}},
                merge=False)
            with mock.patch.object(M, '_page_req', self.fake([])):
                out = M._list_subs({'token': 'x'}, ctx, light=True)
            self.assertEqual(out['subs'][0]['targets'][0]['have_ep'], 0)
            self.assertTrue(out['subs'][0]['progress_pending'])
        self.assertIn('进度核对中', PAGE)
        self.assertIn('更新失败，显示最近核对信息', PAGE)
        self.assertIn('最近核对 ', PAGE)

    def test_inventory_snapshot_two_processes_and_fault_retain(self):
        with tempfile.TemporaryDirectory() as td:
            base, data = Path(td) / 'base', Path(td) / 'data'
            mapped = base / '115网盘' / '影视媒体库'
            show = mapped / '甲 {tmdb-11501}' / 'Season 1'
            show.mkdir(parents=True)
            strm = show / '甲.S01E36.strm'
            strm.write_text('x')
            code = (
                "import sys; sys.path.insert(0, %r);"
                "import plugin as M;"
                "sub={'id':7,'tmdb_id':11501,'media_type':'tv',"
                "'rules':[{'target_provider':'115',"
                "'strm_root':%r}]};"
                "inv=M._inventory_eps([sub],[%r],cache_ttl=60,"
                "context={'data_dir':%r});"
                "print(sorted(inv.get((11501,'115'),{}).get(1,[])))"
                % (str(ROOT), str(mapped), str(base), str(data)))
            r1 = subprocess.run([sys.executable, '-c', code],
                                capture_output=True, text=True)
            self.assertEqual(r1.stdout.strip(), '[36]', r1.stderr)
            self.assertTrue((data / 'inventory_snapshot.json').exists())
            strm.unlink()  # 文件没了，另一进程仍读跨进程快照
            r2 = subprocess.run([sys.executable, '-c', code],
                                capture_output=True, text=True)
            self.assertEqual(r2.stdout.strip(), '[36]', r2.stderr)
            # 目录故障：保留上次有效并标待核对
            import shutil
            shutil.rmtree(mapped)
            sub = {'id': 7, 'tmdb_id': 11501, 'media_type': 'tv',
                   'rules': [{'target_provider': '115',
                              'strm_root': str(mapped)}]}
            incomplete = set()
            # 仅展示允许回退；正式对账不得引用旧快照。
            with mock.patch.object(M, '_inventory_snapshot_read',
                                   wraps=M._inventory_snapshot_read) as read:
                live = M._inventory_eps([sub], [base], cache_ttl=0,
                                        context={'data_dir': str(data)})
                read.assert_not_called()
                self.assertFalse(live)
            # 让页面缓存超过 TTL，确认触发实际扫描和展示回退。
            with mock.patch('time.time', return_value=time.time()+120):
                inv = M._inventory_eps(
                    [sub], [base], cache_ttl=60,
                    context={'data_dir': str(data)},
                    incomplete=incomplete)
            self.assertEqual(inv[(11501, '115')][1], {36})
            self.assertIn('库存待核对', incomplete)

    def test_queue_user_before_unstarted_prefetch(self):
        seg = PAGE[PAGE.index('const READ_ACTIONS'):
                   PAGE.index("let tab = 'subs'")]
        node_eval("""
let data = null;
const $ = () => null;
const order = [];
const TTD = { call: (a) => { order.push(a);
  return new Promise((r) => setTimeout(() => r({}), 20)); } };
""" + seg + """
(async () => {
  const assert = require('assert');
  const p1 = call('providers');       // 已发出，不能抢占
  const p2 = call('list_subs_patch'); // 未发出的补充
  let started = false;
  const p3 = call('run_now', null, () => { started = true; });
  assert.strictEqual(started, false); // 等待提交，未冒充已开始
  await Promise.all([p1, p2, p3]);
  assert.deepStrictEqual(order,
    ['providers', 'run_now', 'list_subs_patch']);
  assert.strictEqual(started, true);
})();
""")
        self.assertIn('等待提交…', PAGE)
        self.assertIn('已开始…', PAGE)
        self.assertIn('runSubmitting', PAGE)
        load = PAGE[PAGE.index('async function load()'):
                    PAGE.index("root.querySelectorAll('[data-tab]')", PAGE.index('async function load()'))]
        self.assertNotIn('loadProviders()', load)

    def test_verified_patch_can_correct_down(self):
        seg = PAGE[PAGE.index('let pendingTaking'):
                   PAGE.index('function subsSig')]
        seg2 = PAGE[PAGE.index('function applyListPatch'):
                    PAGE.index('async function fetchListPatch')]
        node_eval("""
let tab = 'subs', listSeq = 1, mutationSeq = 0;
let data = {subs: [{id: 1, rule_version: 'v1',
  targets: [{provider: '115', have_ep: 36}]}]};
const window = {scrollY: 0, scrollTo: () => {}};
const updateSummary = () => {};
const renderSubs = () => {};
const isEditing = () => false;
""" + seg + seg2 + """
const assert = require('assert');
// 完整新核对可修正集数，不永久取最大
applyListPatch({verified: true, checked_at: 123, subs: [{id: 1,
  rule_version: 'v1',
  targets: [{provider: '115', have_ep: 30}]}]}, 1, 0);
assert.strictEqual(data.subs[0].targets[0].have_ep, 30);
assert.strictEqual(data.checked_at, 123);
// 规则版本变更不继承旧进度
const merged = mergeProgress(
  {subs: [{id: 1, rule_version: 'v1',
           targets: [{provider: '115', have_ep: 36}]}]},
  {subs: [{id: 1, rule_version: 'v2',
           targets: [{provider: '123', have_ep: 0}]}]});
assert.strictEqual(merged.subs[0].targets[0].have_ep, 0);
""")


if __name__ == '__main__':
    unittest.main()
