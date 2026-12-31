"""v1.10.96 回归：v1.10.95 复查 4 项。

1 等待落地暂缓判停 + 旧版误停存量核实撤销补集
2 Re0 不被本体 next_check_at 二次拦截
3 首屏旧快照 next_check_due 不覆盖现算值、卡片显示缺口
4 TMDB 仅本体取数显式空值缓存、间隔重试直连补全
"""
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M
import test_v11021_antiloop as T

ROOT = Path(__file__).resolve().parents[1]
DETAIL = {'number_of_seasons': 1, 'number_of_episodes': 36,
          'seasons': [{'season_number': 1, 'episode_count': 36}],
          'status': 'Ended'}
FULL = set(range(1, 37))
PARTIAL = FULL - {31, 32}


def eps_waiting(sid=17, target='115', season=1, waiting=(31, 32),
                age=300):
    return {(sid, target, season): {
        'eps': set(FULL), 'floor': 0, 'baseline': True,
        'pending': {e: time.time() - age for e in waiting}}}


class WaitingDefersStop(unittest.TestCase):
    SUB = {'id': 17, 'title': '样例剧', 'tmdb_id': 1,
           'media_type': 'tv', 'interval_minutes': 360,
           'rules': [{'target_provider': '115'}]}

    def test_tmdb_stop_deferred_while_waiting(self):
        self.assertEqual(
            M._tmdb_stops(self.SUB, eps_waiting(), DETAIL), [])
        landed = eps_waiting(waiting=())
        self.assertIn((None, 36),
                      M._tmdb_stops(self.SUB, landed, DETAIL))

    def test_tmdb_stop_after_grace_expiry(self):
        old = eps_waiting(age=M.LANDING_GRACE_SECONDS + 60)
        self.assertIn((None, 36),
                      M._tmdb_stops(self.SUB, old, DETAIL))

    def test_full_pack_stop_deferred_and_unreliable_mapping(self):
        info = {'season': 1, 'start': 1, 'end': 36,
                'is_complete': True}
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            stopped = {}
            self.assertFalse(M._stop_segments(
                ctx, stopped, 17, self.SUB, info, '全36集',
                eps_waiting(), '115', {(17, '115', 1): 36}))
            self.assertEqual(stopped, {})
            # 无可靠库存映射（扫描不完整）：保持原判停，
            # 映射恢复后靠存量核实兜底，不无限等落地
            M._INVENTORY_RELIABLE[(td, 17, '115')] = False
            self.assertTrue(M._stop_segments(
                ctx, stopped, 17, self.SUB, info, '全36集',
                eps_waiting(), '115', {(17, '115', 1): 36}))
            self.assertIn((17, 1), stopped)

    def test_multi_disk_other_waiting_defers(self):
        sub = dict(self.SUB, rules=[
            {'target_provider': '115'}, {'target_provider': '123'}])
        episodes = eps_waiting()
        episodes.update(eps_waiting(target='123', waiting=(36,)))
        self.assertEqual(M._tmdb_stops(sub, episodes, DETAIL), [])
        episodes[(17, '123', 1)]['pending'] = {}
        episodes[(17, '115', 1)]['pending'] = {}
        self.assertIn((None, 36),
                      M._tmdb_stops(sub, episodes, DETAIL))


class LegacyStoppedVerify(T.Case):
    def _setup(self, td, pending_age=7 * 3600, enabled=True):
        ctx = {'data_dir': td}
        s = T.sub(enabled=enabled)
        T.plugin._save_progress(ctx, {(17, '115', 1): 36})
        T.plugin._save_episodes(ctx, {(17, '115', 1): {
            'eps': set(FULL), 'floor': 0, 'baseline': True,
            'pending': {31: time.time() - pending_age,
                        32: time.time() - pending_age}}})
        T.plugin._save_stopped(
            ctx, {(17, None): {'ep': 36, 'at': int(time.time())}})
        Path(td, 'chase_state.json').write_text(json.dumps(
            {'last_check': {'17': int(time.time()) - 3600}}))  # 未到期也本轮补
        return ctx, s

    def _run(self, td, s, cands=None, inventory=None, **kw):
        inv = mock.patch.object(
            T.plugin, '_inventory_eps',
            return_value=({(1, '115'): {1: set(PARTIAL)}}
                          if inventory is None else inventory))
        with inv as inv_mock, mock.patch.object(
                T.plugin, '_tmdb_detail', return_value=DETAIL):
            msg, transfers, searches, runs = self.run_chase(
                cands or [], [], td, the_sub=s, **kw)
        return msg, transfers, searches, runs, inv_mock

    def test_interval_verify_revokes_and_fills_gap_once(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            cand = [T.re0(1, 32, price=0, episode_start=31)]
            msg, transfers, _searches, runs, _inv = self._run(
                td, s, cands=cand)
            self.assertFalse(T.plugin._stop_whole(
                s, T.plugin._load_stopped(ctx)), msg)
            self.assertIn('库存核对发现缺集', msg)
            self.assertEqual(len(runs), 1, msg)  # Re0 查了
            self.assertEqual(len(transfers), 1, msg)  # 只补缺口一次
            eps = T.plugin._load_episodes(ctx)[(17, '115', 1)]['eps']
            self.assertTrue(FULL <= eps, eps)

    def test_verify_interval_gate_no_rescan_every_heartbeat(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            # 库存齐套：核实后仍停止，且记核实时间
            _msg, _t, _s2, runs, inv = self._run(
                td, s, inventory={(1, '115'): {1: set(FULL)}})
            self.assertTrue(T.plugin._stop_whole(
                s, T.plugin._load_stopped(ctx)))
            self.assertEqual(runs, [])
            first_calls = inv.call_count
            self.assertGreaterEqual(first_calls, 1)
            # 5 分钟后心跳：间隔未到不再全扫库存
            _msg, _t, _s2, _r, inv2 = self._run(
                td, s, inventory={(1, '115'): {1: set(FULL)}})
            scans = [c for c in inv2.call_args_list if c.args[0]]
            self.assertEqual(scans, [])

    def test_no_mapping_or_incomplete_scan_no_revoke(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            self._run(td, s, inventory={})  # 无库存条目
            self.assertTrue(T.plugin._stop_whole(
                s, T.plugin._load_stopped(ctx)))
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)

            def broken(subs, bases=None, *, params=None,
                       incomplete=None, cache_ttl=0, context=None):
                if incomplete is not None:
                    incomplete.add('挂载断开')
                return {(1, '115'): {1: set(PARTIAL)}}

            with mock.patch.object(T.plugin, '_inventory_eps',
                                   side_effect=broken), \
                    mock.patch.object(T.plugin, '_tmdb_detail',
                                      return_value=DETAIL):
                self.run_chase([], [], td, the_sub=s)
            self.assertTrue(T.plugin._stop_whole(
                s, T.plugin._load_stopped(ctx)))

    def test_waiting_within_grace_no_revoke(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td, pending_age=300)
            self._run(td, s)
            self.assertTrue(T.plugin._stop_whole(
                s, T.plugin._load_stopped(ctx)))

    def test_manual_pause_never_revoked(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td, enabled=False)
            self._run(td, s, params={'manual_force': True})
            self.assertTrue(T.plugin._stop_whole(
                s, T.plugin._load_stopped(ctx)))

    def test_check_sub_explicit_verify_submits(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            with mock.patch.object(
                    T.plugin, '_merged_params',
                    return_value={'enabled': True, 'token': 't'}), \
                    mock.patch.object(T.plugin, '_get_sub',
                                      return_value=s), \
                    mock.patch.object(
                        T.plugin, '_enforce_guard',
                        side_effect=lambda x, *a: x), \
                    mock.patch.object(T.plugin, '_submit_manual',
                                      return_value='submitted'):
                out = T.plugin.handle_page_action(
                    'check_sub', {'id': 17}, ctx)
            self.assertEqual(out, {'message': 'submitted'})


class Re0DueGate(T.Case):
    def _state(self, td, last):
        Path(td, 'chase_state.json').write_text(json.dumps(
            {'last_check': {'17': last}}))

    def test_plugin_due_host_future_re0_runs_once(self):
        now = int(time.time())
        future = datetime.fromtimestamp(
            now + 3600, timezone.utc).isoformat()
        with tempfile.TemporaryDirectory() as td:
            self._state(td, now - 7 * 3600)
            _msg, _t, _s, runs = self.run_chase(
                [], [], td, the_sub=T.sub(next_check_at=future))
            self.assertEqual(len(runs), 1)

    def test_first_no_record_host_future_no_re0(self):
        future = (datetime.now(timezone.utc)
                  + timedelta(hours=1)).isoformat()
        with tempfile.TemporaryDirectory() as td:
            _msg, _t, _s, runs = self.run_chase(
                [], [], td, the_sub=T.sub(next_check_at=future))
            self.assertEqual(runs, [])

    def test_manual_bypasses_both_clocks(self):
        now = int(time.time())
        future = datetime.fromtimestamp(
            now + 3600, timezone.utc).isoformat()
        with tempfile.TemporaryDirectory() as td:
            self._state(td, now - 60)
            _msg, _t, _s, runs = self.run_chase(
                [], [], td, params={'manual_force': True},
                the_sub=T.sub(next_check_at=future))
            self.assertEqual(len(runs), 1)


class SnapshotNextCheck(unittest.TestCase):
    def test_verified_fields_exclude_next_check(self):
        self.assertNotIn('next_check_at', M._VERIFIED_FIELDS)
        self.assertNotIn('next_check_due', M._VERIFIED_FIELDS)
        page = (ROOT / 'page.js').read_text(encoding='utf-8')
        patch_fields = page.split('const PATCH_FIELDS')[1] \
            .split('];')[0]
        self.assertNotIn('next_check_at', patch_fields)
        self.assertNotIn('next_check_due', patch_fields)
        self.assertIn('t.missing_eps', page)  # 卡片显示缺口

    def test_old_snapshot_due_not_cover_fresh(self):
        now = int(time.time())
        s = T.sub(next_check_at=datetime.fromtimestamp(
            now - 4 * 3600, timezone.utc).isoformat())
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            Path(td, 'chase_state.json').write_text(json.dumps(
                {'last_check': {'17': now - 7 * 3600}}))

            def listing(light):
                with mock.patch.object(
                        M, '_page_req', return_value={'data': [s]}), \
                        mock.patch.object(
                            M, '_enforce_guard',
                            side_effect=lambda x, *a: x), \
                        mock.patch.object(
                            M, '_guard_restore_readonly',
                            side_effect=lambda x, *a: x), \
                        mock.patch.object(
                            M, '_candidates_for_subs',
                            return_value=[]), \
                        mock.patch.object(
                            M, '_inventory_eps', return_value={}):
                    return M._list_subs(
                        {'token': 't'}, ctx, light=light)['subs'][0]

            self.assertTrue(listing(False)['next_check_due'])
            Path(td, 'chase_state.json').write_text(json.dumps(
                {'last_check': {'17': now - 3600}}))
            light = listing(True)
            self.assertFalse(light['next_check_due'])
            self.assertTrue(light['next_check_at'])


class TmdbNullCache(unittest.TestCase):
    SUB = {'id': 17, 'tmdb_id': 1, 'media_type': 'tv'}

    def test_host_only_explicit_null_and_retry(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            calls = []

            def fetch(path):
                calls.append(path)
                return {'data': DETAIL}

            with mock.patch.object(M, '_tmdb_direct',
                                   return_value=None):
                M._TMDB_MEMO.clear()
                first = M._tmdb_detail(ctx, self.SUB, fetch)
                self.assertIn('season_final_episode', first)
                self.assertIsNone(first['season_final_episode'])
                M._TMDB_MEMO.clear()  # 模拟跨进程
                M._tmdb_detail(ctx, self.SUB, fetch)
                self.assertEqual(len(calls), 1)
                # 超 1 小时重试：直连恢复能补全末集
                cache_path = Path(td, 'chase_tmdb.json')
                doc = json.loads(cache_path.read_text())
                doc['tv:1']['at'] -= 3700
                cache_path.write_text(json.dumps(doc))
                M._TMDB_MEMO.clear()
                direct = dict(DETAIL, direct=True, upcoming=[],
                              season_final_episode={
                                  'air_date': '2026-12-28',
                                  'season': 1, 'episode': 36})
                with mock.patch.object(M, '_tmdb_direct',
                                       return_value=direct):
                    got = M._tmdb_detail(ctx, self.SUB, fetch)
                self.assertEqual(len(calls), 2)
                self.assertEqual(
                    got['season_final_episode']['episode'], 36)


if __name__ == '__main__':
    unittest.main()
