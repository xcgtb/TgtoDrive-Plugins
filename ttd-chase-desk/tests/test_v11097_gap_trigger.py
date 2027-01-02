"""v1.10.97 回归：未到期缺集立即补查。

心跳（非手动）时未到间隔的启用剧集订阅也做库存对账，
确认中间缺集立即纳入本轮补查；同缺口 30 分钟冷却；
等待落地/手动暂停/已完结停止/电影/扫描不完整/无映射
不触发；页面展示不触发、不写正式账本。
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M
import test_v11021_antiloop as T

FULL = set(range(1, 37))
PARTIAL = FULL - {31, 32}


class GapTrigger(T.Case):
    def _setup(self, td, pending_age=7 * 3600, enabled=True, **sub_kw):
        ctx = {'data_dir': td}
        s = T.sub(enabled=enabled, **sub_kw)
        T.plugin._save_progress(ctx, {(17, '115', 1): 36})
        T.plugin._save_episodes(ctx, {(17, '115', 1): {
            'eps': set(FULL), 'floor': 0, 'baseline': True,
            'pending': {31: time.time() - pending_age,
                        32: time.time() - pending_age}}})
        # 1 小时前查过、间隔 360 分钟：未到期
        Path(td, 'chase_state.json').write_text(json.dumps(
            {'last_check': {'17': int(time.time()) - 3600}}))
        return ctx, s

    def _run(self, td, s, cands=None, inventory=None, **kw):
        inv = mock.patch.object(
            T.plugin, '_inventory_eps',
            return_value=({(1, '115'): {1: set(PARTIAL)}}
                          if inventory is None else inventory))
        with inv as inv_mock, mock.patch.object(
                T.plugin, '_tmdb_detail', return_value={}):
            msg, transfers, searches, runs = self.run_chase(
                cands or [], [], td, the_sub=s, **kw)
        return msg, transfers, searches, runs, inv_mock

    def test_gap_rechecks_all_enabled_sources_before_interval(self):
        # 卡片已到 E90，缺 E64–75 和 E87–89，近期来源缓存为空。
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            s = T.sub(title='欲望的陷阱')
            now = int(time.time())
            missing = set(range(64, 76)) | {87, 88, 89}
            seen = set(range(1, 91)) - missing
            key = (17, '115', 1)
            T.plugin._save_progress(ctx, {key: 90})
            T.plugin._save_episodes(ctx, {key: {
                'eps': seen, 'floor': 0, 'baseline': True, 'pending': {}}})
            state = {'last_check': {'17': now - 600},
                     'cache': {'17': {'at': now - 600, 'rows': []}}}
            for src in ('chase', 'pansou', 'juying'):
                Path(td, src + '_state.json').write_text(json.dumps(state))
            scope = T.plugin._haven_account_scope('mock')
            Path(td, 'hdhaven_state.json').write_text(json.dumps(
                {'accounts': {scope: state}}))
            rows = [T.pansou_row(end, title='欲望的陷阱 S01E%d-E%d' % (start, end),
                                 episode_start=start)
                    for start, end in [(64, 75), (87, 89)]]
            params = {'juying_enabled': True, 'hdhaven_enabled': True,
                      'hdhaven_token': 'mock'}
            with mock.patch.object(T.plugin, '_inventory_eps',
                                   return_value={(1, '115'): {1: seen}}), \
                    mock.patch.object(T.plugin, '_tmdb_detail', return_value={
                        'number_of_seasons': 1, 'number_of_episodes': 100}), \
                    mock.patch.object(T.plugin, '_hdhaven_relay_available', return_value=True), \
                    mock.patch.object(T.plugin, '_hdhaven_token', return_value='mock'), \
                    mock.patch.object(T.plugin, '_sibling_quota_exceeded', return_value=False):
                msg, transfers, searches, runs = self.run_chase(
                    [], rows, td, the_sub=s, params=params)
            self.assertEqual(len(runs), 1, msg)
            self.assertCountEqual([v['sources'][0].split(':')[-1] for v in searches],
                                  ['pansou', 'juying', 'hdhaven'], msg)
            self.assertEqual(len(transfers), 2, msg)
            self.assertTrue(missing <= T.plugin._load_episodes(ctx)[key]['eps'])

    def test_not_due_missing_triggers_fill_once(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            cand = [T.re0(1, 32, price=0, episode_start=31)]
            msg, transfers, _searches, runs, inv = self._run(
                td, s, cands=cand)
            self.assertIn('发现缺集', msg)
            self.assertIn('立即补查', msg)
            self.assertNotIn('未到检查间隔', msg)
            self.assertEqual(len(runs), 1, msg)  # Re0 本轮就查
            self.assertEqual(len(transfers), 1, msg)  # 只补缺口一次
            eps = T.plugin._load_episodes(ctx)[(17, '115', 1)]['eps']
            self.assertTrue(FULL <= eps, eps)
            state = json.loads(
                Path(td, 'chase_state.json').read_text())
            self.assertIn('115|1|31,32',
                          state['gap_trigger']['17']['sig'])
            # 只扫未到期订阅（本例只有这一部）
            scanned = [c.args[0] for c in inv.call_args_list
                       if c.args and c.args[0]]
            self.assertTrue(scanned)
            self.assertTrue(all(
                [x['id'] for x in batch] == [17]
                for batch in scanned))

    def test_cooldown_same_gap_no_repeat_gap_change_retriggers(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            cand = [T.re0(1, 32, price=0, episode_start=31)]
            _msg, transfers, _s2, runs, _inv = self._run(
                td, s, cands=cand)
            self.assertEqual((len(runs), len(transfers)), (1, 1))
            # 模拟补转未落地且超宽限：同缺口再现，冷却内不重查
            episodes = T.plugin._load_episodes(ctx)
            episodes[(17, '115', 1)]['pending'] = {
                31: time.time() - 7 * 3600,
                32: time.time() - 7 * 3600}
            T.plugin._save_episodes(ctx, episodes)
            msg, transfers, _s2, runs, _inv = self._run(
                td, s, cands=cand)
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            self.assertIn('未到检查间隔', msg)
            # 缺口变化（32 已落地只缺 31）：冷却内也可再触发
            msg, transfers, _s2, runs, _inv = self._run(
                td, s, cands=[T.re0(2, 31, price=0,
                                    episode_start=31)],
                inventory={(1, '115'): {1: FULL - {31}}})
            self.assertEqual(len(runs), 1, msg)
            self.assertEqual(len(transfers), 1, msg)
            self.assertIn('发现缺集', msg)

    def test_waiting_within_grace_no_trigger(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td, pending_age=300)
            msg, transfers, _s2, runs, _inv = self._run(td, s)
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            self.assertIn('未到检查间隔', msg)
            state = json.loads(
                Path(td, 'chase_state.json').read_text())
            self.assertNotIn('gap_trigger', state)

    def _setup_batch(self, td, pending_eps, inv_eps, ledger_eps):
        ctx = {'data_dir': td}
        s = T.sub()
        ts = time.time() - 3600  # pending 1 小时，未超 2 小时宽限
        T.plugin._save_progress(
            ctx, {(17, '115', 1): max(ledger_eps)})
        T.plugin._save_episodes(ctx, {(17, '115', 1): {
            'eps': set(ledger_eps), 'floor': 0, 'baseline': True,
            'pending': {e: ts for e in pending_eps}}})
        Path(td, 'chase_state.json').write_text(json.dumps(
            {'last_check': {'17': int(time.time()) - 3600}}))
        return ctx, s, {(1, '115'): {1: set(inv_eps)}}

    def test_same_batch_landed_only_middle_missing_triggers(self):
        # 实证形态：E05 pending 未超宽限，但同批 E06-E11 已
        # 整理入库销等待、库存有更高集且只缺中间集 E05，
        # 提前结束宽限认定缺口，未到期也立即补查补转。
        with tempfile.TemporaryDirectory() as td:
            ctx, s, inv = self._setup_batch(
                td, pending_eps=range(5, 12),
                inv_eps=FULL - {5}, ledger_eps=FULL)
            cand = [T.re0(1, 5, price=0, episode_start=5)]
            msg, transfers, _s2, runs, _inv = self._run(
                td, s, cands=cand, inventory=inv)
            self.assertIn('发现缺集', msg)
            self.assertIn('S01E5', msg)
            self.assertEqual(len(runs), 1, msg)
            self.assertEqual(len(transfers), 1, msg)

    def test_whole_batch_not_landed_no_higher_no_trigger(self):
        # pending 整批未落地、库存无更高集：仍宽限不触发，
        # 不撤账（防重复转）。
        with tempfile.TemporaryDirectory() as td:
            ctx, s, inv = self._setup_batch(
                td, pending_eps=range(5, 12),
                inv_eps={1, 2, 3, 4}, ledger_eps=set(range(1, 12)))
            msg, transfers, _s2, runs, _inv = self._run(
                td, s, inventory=inv)
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            self.assertIn('未到检查间隔', msg)
            eps = T.plugin._load_episodes(ctx)[(17, '115', 1)]['eps']
            self.assertTrue(set(range(1, 12)) <= eps, eps)

    def test_middle_missing_without_batch_evidence_no_trigger(self):
        # 库存只缺中间集但 pending 只有该集、无同批已落地
        # 实证：仍走宽限，不提前触发。
        with tempfile.TemporaryDirectory() as td:
            ctx, s, inv = self._setup_batch(
                td, pending_eps=[5],
                inv_eps=FULL - {5}, ledger_eps=FULL)
            msg, transfers, _s2, runs, _inv = self._run(
                td, s, inventory=inv)
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            self.assertIn('未到检查间隔', msg)

    def test_manual_pause_no_trigger(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td, enabled=False)
            msg, transfers, _s2, runs, _inv = self._run(td, s)
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            state = json.loads(
                Path(td, 'chase_state.json').read_text())
            self.assertNotIn('gap_trigger', state)

    def test_incomplete_or_no_mapping_no_trigger_no_revoke(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            msg, transfers, _s2, runs, _inv = self._run(
                td, s, inventory={})  # 无库存条目/无映射
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            eps = T.plugin._load_episodes(ctx)[(17, '115', 1)]['eps']
            self.assertTrue(FULL <= eps, eps)  # 不撤账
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
                                      return_value={}):
                msg, transfers, _s2, runs = self.run_chase(
                    [], [], td, the_sub=s)
            self.assertEqual(runs, [], msg)
            self.assertEqual(transfers, [], msg)
            eps = T.plugin._load_episodes(ctx)[(17, '115', 1)]['eps']
            self.assertTrue(FULL <= eps, eps)  # 扫描不完整不撤账
            state = json.loads(
                Path(td, 'chase_state.json').read_text())
            self.assertNotIn('gap_trigger', state)

    def test_stopped_and_movie_no_scan_no_trigger(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            state_path = Path(td, 'chase_state.json')
            stopped = {(17, None): {'ep': 36, 'at': int(time.time())}}
            with mock.patch.object(M, '_inventory_eps') as inv:
                lines, missing, triggered = M._verify_not_due_missing(
                    ctx, [T.sub()], stopped, {}, {}, state_path,
                    time.time())
                self.assertEqual((lines, missing, triggered),
                                 ([], {}, []))
                lines, missing, triggered = M._verify_not_due_missing(
                    ctx, [T.sub(media_type='movie')], {}, {}, {},
                    state_path, time.time())
                self.assertEqual((lines, missing, triggered),
                                 ([], {}, []))
                # 无未到期订阅不扫库存
                lines, missing, triggered = M._verify_not_due_missing(
                    ctx, [], {}, {}, {}, state_path, time.time())
                self.assertEqual((lines, missing, triggered),
                                 ([], {}, []))
            inv.assert_not_called()
            # S00 特别篇有空洞、正片齐套：不触发
            with mock.patch.object(
                    M, '_inventory_eps',
                    return_value={(1, '115'): {0: {1, 3},
                                                1: set(FULL)}}):
                lines, missing, triggered = \
                    M._verify_not_due_missing(
                        ctx, [T.sub()], {}, {}, {}, state_path,
                        time.time())
            self.assertEqual((lines, missing, triggered),
                             ([], {}, []))

    def test_page_list_no_trigger_no_ledger_write(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, s = self._setup(td)
            state_before = Path(td, 'chase_state.json').read_bytes()
            eps_before = Path(td, 'chase_episodes.json').read_bytes() \
                if Path(td, 'chase_episodes.json').exists() else None
            with mock.patch.object(
                    M, '_page_req', return_value={'data': [s]}), \
                    mock.patch.object(
                        M, '_enforce_guard',
                        side_effect=lambda x, *a: x), \
                    mock.patch.object(
                        M, '_guard_restore_readonly',
                        side_effect=lambda x, *a: x), \
                    mock.patch.object(
                        M, '_candidates_for_subs', return_value=[]), \
                    mock.patch.object(
                        M, '_inventory_eps',
                        return_value={(1, '115'): {1: set(PARTIAL)}}), \
                    mock.patch.object(
                        M, '_tmdb_detail', return_value={}):
                out = M._list_subs({'token': 't'}, ctx, light=False)
            self.assertEqual(len(out['subs']), 1)
            # 页面只展示：不写冷却/检查时间，不写正式集数账本
            self.assertEqual(
                Path(td, 'chase_state.json').read_bytes(),
                state_before)
            if eps_before is not None:
                self.assertEqual(
                    Path(td, 'chase_episodes.json').read_bytes(),
                    eps_before)


if __name__ == '__main__':
    unittest.main()
