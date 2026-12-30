"""v1.10.92 原则验收：页面只展示 / 追更算快照 / 缓存只展示 /
刷新不闪失败保留旧 / 后台可看不重复提交。"""
import io
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / 'page.js').read_text(encoding='utf-8')


def make_sub(sid=17, guarded=True, enabled=True):
    cap = 0 if guarded else 10
    return {'id': sid, 'title': '甲%d' % sid,
            'enabled': False if guarded else enabled,
            'tmdb_id': 100 + sid, 'media_type': 'tv',
            'interval_minutes': 360,
            'poster_url': 'https://image.tmdb.org/t/p/w342/x.jpg',
            'preferences': {'max_points': cap},
            'rules': [{'id': sid, 'target_provider': '115',
                       'enabled': True, 'max_points': cap,
                       'preferences': {'max_points': cap}}]}


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Principles(unittest.TestCase):
    def run_chase(self, data_dir, subs):
        calls = []

        def fake_urlopen(req, timeout=None):
            path = urllib.parse.urlparse(req.full_url).path
            body = json.loads(req.data.decode()) if req.data else None
            calls.append((req.get_method(), path, body))
            if path.endswith('/candidates'):
                data = {'data': []}
            elif path.endswith('/resources/search'):
                data = {'data': {'items': [], 'errors': []}}
            elif path.endswith('/subscriptions'):
                data = {'data': json.loads(json.dumps(subs))}
            elif path.endswith('/api/env'):
                data = {'data': []}
            else:
                data = {'success': True}
            return FakeResp(json.dumps(data).encode())

        params = {'token': 't', 'manual_force': True,
                  'hdhaven_enabled': False, 'pansou_enabled': False,
                  'juying_enabled': False}
        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = M.chase_fix(params, {'data_dir': str(data_dir)})
        return msg, calls

    def test_light_guarded_display_only_single_get(self):
        # 已压护栏：轻量列表单 GET、零 PATCH、零候选/库存/TMDB，
        # 不写海报缓存（只展示不落盘，补丁才写）
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            calls = []

            def req(params, path, method='GET', data=None, timeout=None):
                calls.append((method, path, data))
                return {'data': [make_sub(guarded=True)]}

            heavy = mock.Mock(side_effect=AssertionError('不应调用'))
            with mock.patch.object(M, '_page_req', req), \
                    mock.patch.object(M, '_candidates_for_subs', heavy), \
                    mock.patch.object(M, '_merge_inventory', heavy), \
                    mock.patch.object(M, '_tmdb_detail', heavy):
                out = M._list_subs({'token': 'x'},
                                   {'data_dir': str(data_dir)},
                                   light=True)
            self.assertEqual(
                calls, [('GET', '/api/media/subscriptions', None)])
            heavy.assert_not_called()
            self.assertFalse((data_dir / 'poster_cache.json').exists())
            self.assertTrue(out['light'])
            self.assertEqual(len(out['subs']), 1)

    def test_light_unguarded_still_enforces_guard(self):
        # 未压护栏：轻量列表仍压（停用+上限0），显示恢复 intended
        with tempfile.TemporaryDirectory() as td:
            calls = []

            def req(params, path, method='GET', data=None, timeout=None):
                calls.append((method, path, data))
                return {'data': [make_sub(guarded=False)]}

            with mock.patch.object(M, '_page_req', req):
                out = M._list_subs({'token': 'x'},
                                   {'data_dir': str(Path(td) / 'data')},
                                   light=True)
            patches = [c for c in calls if c[0] == 'PATCH']
            self.assertEqual(len(patches), 1, calls)
            self.assertEqual(patches[0][1],
                             '/api/media/subscriptions/17')
            self.assertFalse(patches[0][2]['enabled'])
            self.assertEqual(patches[0][2]['preferences']['max_points'], 0)
            self.assertEqual(patches[0][2]['rules'][0]['max_points'], 0)
            self.assertTrue(out['subs'][0]['enabled'])
            self.assertEqual(
                out['subs'][0]['targets'][0]['max_points'], 10)

    def test_chase_guards_all_before_check_and_snapshot_readback(self):
        # 检查前全量压护栏（启用+暂停都压、都在 run 之前）；
        # 追更轮次算出核对快照，轻量列表读回（删进度账本也显示）
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            data_dir.mkdir(parents=True)
            (data_dir / 'chase_progress.json').write_text(
                json.dumps({'17|115|1': 36}))
            subs = [make_sub(17, guarded=False, enabled=True),
                    make_sub(18, guarded=False, enabled=False)]
            _msg, calls = self.run_chase(data_dir, subs)
            patch_at = [i for i, c in enumerate(calls) if c[0] == 'PATCH']
            run_at = [i for i, c in enumerate(calls)
                      if c[1].endswith('/run')]
            self.assertEqual(
                {calls[i][1] for i in patch_at},
                {'/api/media/subscriptions/17',
                 '/api/media/subscriptions/18'}, calls)
            self.assertEqual([calls[i][1] for i in run_at],
                             ['/api/media/subscriptions/17/run'], calls)
            self.assertLess(max(patch_at), min(run_at), calls)
            snap = json.loads(
                (data_dir / 'verified_snapshot.json').read_text())
            self.assertEqual(
                snap['subs']['17']['targets'][0]['have_ep'], 36)
            # 轻量读回：进度账本删掉，只靠追更写的快照显示已核对
            (data_dir / 'chase_progress.json').unlink()
            calls2 = []

            def req(params, path, method='GET', data=None, timeout=None):
                calls2.append((method, path, data))
                return {'data': [make_sub(17, guarded=True),
                                 make_sub(18, guarded=True)]}

            with mock.patch.object(M, '_page_req', req):
                out = M._list_subs({'token': 'x'},
                                   {'data_dir': str(data_dir)},
                                   light=True)
            self.assertEqual(
                calls2, [('GET', '/api/media/subscriptions', None)])
            sub17 = [s for s in out['subs'] if s['id'] == 17][0]
            self.assertEqual(sub17['targets'][0]['have_ep'], 36)
            self.assertFalse(sub17['progress_pending'])
            self.assertTrue(sub17['verified_at'])

    def test_cache_display_only_chase_ignores_snapshot(self):
        # 缓存只展示：展示快照写假进度 99 不进追更计算；
        # 库存 cache_ttl=0 现扫现算，不吃页面缓存
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            data_dir.mkdir(parents=True)
            (data_dir / 'chase_progress.json').write_text(
                json.dumps({'17|115|1': 36}))
            sub = make_sub(17, guarded=False)
            rv = M._rule_version({**sub, 'targets': [{'provider': '115'}]})
            (data_dir / 'verified_snapshot.json').write_text(json.dumps({
                'at': 1, 'subs': {'17': {
                    'rule_version': rv,
                    'targets': [{'provider': '115', 'have_ep': 99,
                                 'have_season': 1}]}}}))
            seen = {}
            real_merge = M._merge_inventory

            def spy_merge(*a, **kw):
                seen['cache_ttl'] = kw.get('cache_ttl', 0)
                return real_merge(*a, **kw)

            with mock.patch.object(M, '_merge_inventory', spy_merge):
                self.run_chase(data_dir, [sub])
            self.assertEqual(seen.get('cache_ttl'), 0)
            snap = json.loads(
                (data_dir / 'verified_snapshot.json').read_text())
            self.assertEqual(
                snap['subs']['17']['targets'][0]['have_ep'], 36)

    def test_refresh_no_flash_failure_keeps_old(self):
        # node 实跑 refreshSubs/fetchListPatch：轻量空进度不覆盖、
        # 数据没变不重渲染（不闪）、补丁/刷新失败保留旧数据
        seg_merge = PAGE[PAGE.index('let pendingTaking'):
                         PAGE.index('function subsSig')]
        seg_refresh = PAGE[PAGE.index('function subsSig'):
                           PAGE.index('async function refreshHistory')]
        code = """
let tab = 'subs', listSeq = 0, mutationSeq = 0;
let refreshing = false, activeOps = 0, renderCount = 0;
let mode = 'light-empty';
const document = {hidden: false};
const window = {scrollY: 0, scrollTo: () => {}};
const banner = () => {};
const renderSubs = () => { renderCount++; };
const updateSummary = () => {};
const isEditing = () => false;
const openAdd = () => {};
const subOld = {id: 1, rule_version: 'v1', progress_pending: false,
  verified_at: 111, poster_url: 'p', next_episode: null, pending: 0,
  pending_finish: false, finished_stopped: false, finished_seasons: [],
  next_check_at: null, status: 'pending',
  targets: [{provider: '115', have_ep: 36, have_complete: true,
             max_points: 10}]};
let data = {subs: [structuredClone(subOld)],
            settings: {enabled: true}, checked_at: 111};
async function call(action) {
  if (action === 'pending_add') return {pending: null};
  if (action === 'list_subs_patch') throw new Error('patch boom');
  if (action === 'list_subs') {
    if (mode === 'fail') throw new Error('net boom');
    const s = structuredClone(subOld);
    s.progress_pending = true;
    s.targets = [{provider: '115', have_ep: 0, have_complete: false,
                  max_points: 10}];
    return {subs: [s], settings: {enabled: true}, checked_at: 111};
  }
  throw new Error('unexpected ' + action);
}
""" + seg_merge + seg_refresh + """
(async () => {
  const assert = require('assert');
  assert.strictEqual(await refreshSubs(), true);
  await new Promise((r) => setTimeout(r, 10));  // 补丁失败落定
  assert.strictEqual(data.subs[0].targets[0].have_ep, 36);
  assert.strictEqual(data.patch_failed, true);
  assert.strictEqual(renderCount, 0);  // 没变不重渲染、不闪
  await fetchListPatch(listSeq, mutationSeq);  // 直跑补丁失败
  assert.strictEqual(data.subs[0].targets[0].have_ep, 36);
  assert.strictEqual(renderCount, 0);
  mode = 'fail';
  assert.strictEqual(await refreshSubs(), false);
  assert.strictEqual(data.subs[0].targets[0].have_ep, 36);
  assert.strictEqual(renderCount, 0);
})();
"""
        r = subprocess.run(['node', '-e', code], capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_background_visible_no_duplicate_submit(self):
        # 后台可看（running 记录落账）且重复点击不重复提交；
        # 前端按钮等待提交→已开始、快速点击只提交一次
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            ctx = {'data_dir': str(data_dir), 'params': {'token': 't'}}
            spawned = []
            with mock.patch.object(
                    M, '_get_sub',
                    lambda p, sid: {'id': sid, 'title': '甲',
                                    'enabled': True}), \
                    mock.patch.object(
                        M, '_enforce_guard',
                        lambda subs, patch, c: subs), \
                    mock.patch.object(
                        M, '_spawn_detached',
                        lambda *a, **kw: spawned.append(a)):
                out1 = M.handle_page_action('check_sub', {'id': 926}, ctx)
                rows = json.loads(
                    (data_dir / 'chase_history.json').read_text())
                out2 = M.handle_page_action('check_sub', {'id': 926}, ctx)
            self.assertIn('已开始检查', out1['message'])
            self.assertIn('结果看追更记录', out1['message'])
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['status'], 'running')
            self.assertIn('检查中', rows[0]['message'])
            self.assertIn('不会重复跑', out2['message'])
            self.assertEqual(len(spawned), 1)
        seg = PAGE[PAGE.index('function confirmCheck'):
                   PAGE.index('async function openAdd')]
        self.assertIn('ev.currentTarget.disabled = true', seg)
        self.assertLess(seg.index('等待提交…'), seg.index('已开始检查'))
        self.assertIn('pollHistorySoon()', seg)
        self.assertIn('if (runSubmitting) return;', PAGE)


if __name__ == '__main__':
    unittest.main()
