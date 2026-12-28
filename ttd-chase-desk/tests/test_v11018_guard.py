"""v1.10.18 回归：本体护栏、立即检查总开关、记录拼候选。

本体 transfer_mode manual 被覆写 auto 且 PATCH 改不回，
护栏=本体停用+本体上限0，原始上限/intended 存账本。
全部模拟，不联网。
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11018',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def sub(**kw):
    s = {'id': 15, 'title': '嫁金钗', 'enabled': True,
         'transfer_mode': 'auto', 'target_provider': '115',
         'preferences': {'max_points': 10},
         'rules': [{'id': 24, 'target_provider': '115', 'enabled': True,
                    'max_points': 10,
                    'preferences': {'max_points': 10}}]}
    s.update(kw)
    return s


class Guard(unittest.TestCase):
    def test_enforce_patches_and_restores(self):
        patches = []
        with tempfile.TemporaryDirectory() as td:
            out = plugin._enforce_guard(
                [sub()], lambda i, b: patches.append((i, b)),
                {'data_dir': td})
            self.assertEqual(1, len(patches))
            body = patches[0][1]
            self.assertIs(body['enabled'], False)
            self.assertEqual(0, body['preferences']['max_points'])
            self.assertEqual(0, body['rules'][0]['max_points'])
            # 内存恢复 intended + 原始上限
            self.assertTrue(out[0]['enabled'])
            self.assertEqual(10, out[0]['preferences']['max_points'])
            # 第二轮本体已是护栏状态：不再 PATCH，上限仍恢复 10
            guarded = sub(enabled=False,
                          preferences={'max_points': 0},
                          rules=[{'id': 24, 'target_provider': '115',
                                  'enabled': True, 'max_points': 0,
                                  'preferences': {'max_points': 0}}])
            out2 = plugin._enforce_guard(
                [guarded], lambda i, b: patches.append((i, b)),
                {'data_dir': td})
            self.assertEqual(1, len(patches))
            self.assertTrue(out2[0]['enabled'])
            self.assertEqual(10, out2[0]['preferences']['max_points'])

    def test_paused_intended_kept(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            plugin._enforce_guard([sub()], lambda i, b: None, ctx,
                                  intended={15: False})
            out = plugin._enforce_guard(
                [sub(enabled=False, preferences={'max_points': 0},
                     rules=[{'target_provider': '115', 'enabled': True,
                             'max_points': 0,
                             'preferences': {'max_points': 0}}])],
                lambda i, b: None, ctx)
            self.assertFalse(out[0]['enabled'])


class CheckSub(unittest.TestCase):
    def test_master_switch_off_no_body_call(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td,
                   'params': {'token': 't', 'enabled': False}}
            with mock.patch.object(
                    plugin, '_page_req',
                    side_effect=AssertionError('总开关关不许联网')):
                out = plugin.handle_page_action(
                    'check_sub', {'id': 15}, ctx)
            self.assertIn('总开关已关闭', out['message'])


class HistoryDetails(unittest.TestCase):
    def test_cand_detail_fields(self):
        c = {'status': 'transferred', 'run_id': 21,
             'candidate': {'source': 'hdhive', 'target_provider': '115',
                           'sharer': '傲世文', 'unlock_points': 4,
                           'is_unlocked': False, 'season': None,
                           'episode_start': 1, 'episode_end': 30,
                           'is_complete': True, 'remark': '30集全'}}
        d = plugin._cand_detail(c)
        self.assertEqual('Re0', d['source'])
        self.assertEqual('E01-E30整包', d['episode'])
        self.assertEqual('4分', d['points'])
        self.assertEqual('已转存', d['status'])

    def test_history_joins_candidates_by_run(self):
        hist = [{'id': 21, 'started_at': '2026-12-28T13:09:18+00:00',
                 'status': 'success', 'subscription_title': '嫁金钗',
                 'message': '已自动转存 2 条；已跳过 17 条',
                 'transferred_count': 2, 'selected_count': 9,
                 'trigger_type': 'manual'}]
        cands = [{'id': 85, 'run_id': 21, 'status': 'transferred',
                  'candidate': {'source': 'hdhive',
                                'target_provider': '115',
                                'unlock_points': 0, 'is_unlocked': True,
                                'season': 1, 'remark': 'S01整包'}},
                 {'id': 86, 'run_id': 99, 'status': 'skipped',
                  'candidate': {'source': 'hdhive'}}]

        def fake_req(params, path, **kw):
            if 'history' in path:
                return {'data': hist}
            return {'data': cands}

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(plugin, '_page_req', fake_req):
                out = plugin._history({'token': 't'}, {'data_dir': td})
        self.assertEqual(1, len(out['body'][0]['details']))
        self.assertEqual('已解锁0分',
                         out['body'][0]['details'][0]['points'])


if __name__ == '__main__':
    unittest.main()
