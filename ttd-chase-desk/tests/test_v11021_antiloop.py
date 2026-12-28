"""v1.10.21 回归：防连环洗版（到期门/画质基准/跨桶去重）。"""
import importlib.util
import io
import json
import tempfile
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11021',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sub(**kw):
    s = {'id': 17, 'title': '嫁金钗', 'enabled': True,
         'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
         'interval_minutes': 360,
         'preferences': {'max_points': 10},
         'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                    'max_points': 10,
                    'preferences': {'max_points': 10}}]}
    s.update(kw)
    return s


def tg(cid, ep, price=0, season=1, **kw):
    c = {'source': 'hdhive', 'provider': '115', 'target_provider': '115',
         'slug': 's%d' % cid, 'share_url': 'https://115.com/s/%d' % cid,
         'unlock_points': price, 'season': season, 'episode_end': ep}
    c.update(kw)
    return {'id': cid, 'subscription_id': 17, 'status': 'skipped',
            'candidate': c}


def pansou_row(ep, season=1, **kw):
    row = {'title': '嫁金钗 S01', 'provider': '115',
           'share_url': 'https://115.com/s/pansou%d' % ep,
           'season': season, 'episode_end': ep, 'unlock_points': 0}
    row.update(kw)
    return row


class Case(unittest.TestCase):
    def run_chase(self, cands, pansou_rows, td, params=None, the_sub=None):
        transfers, searches, runs = [], [], []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': cands}).encode())
            if url.endswith('/resources/search'):
                searches.append(body)
                rows = pansou_rows if 'pansou' in str(
                    body.get('sources')) else []
                return FakeResp(json.dumps(
                    {'data': {'items': rows, 'errors': []}}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                return FakeResp(json.dumps({'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps(
                    {'data': [the_sub or sub()]}).encode())
            if '/run' in url:
                runs.append(url)
            return FakeResp(json.dumps({'success': True}).encode())

        p = {'token': 't', 'hdhaven_enabled': False}
        p.update(params or {})
        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = plugin.chase_fix(p, {'data_dir': td})
        return msg, transfers, searches, runs

    def seed(self, td, progress, quality=None, complete=None):
        Path(td, 'chase_progress.json').write_text(json.dumps(progress))
        if quality is not None:
            Path(td, 'chase_quality.json').write_text(json.dumps(quality))
        if complete is not None:
            Path(td, 'chase_complete.json').write_text(json.dumps(complete))


class DueGate(Case):
    def test_not_due_heartbeat_no_judge_no_transfer(self):
        # 本体 next_check 在未来：旧候选洗版/盘搜都不判不转、不检索
        future = (datetime.now(timezone.utc)
                  + timedelta(hours=5)).isoformat()
        with tempfile.TemporaryDirectory() as td:
            self.seed(td, {'17|115|': 30},
                      {'17|115|': {'episode': 30, 'res': 3, 'tag': 0,
                                    'size': 100, 'source': 'TG/Re0'}})
            msg, transfers, searches, runs = self.run_chase(
                [tg(1, None, price=4, season=None, is_complete=True,
                    resolution='2160p')],
                [pansou_row(26)], td,
                the_sub=sub(next_check_at=future))
            self.assertEqual([], transfers, msg)
            self.assertEqual([], searches, msg)
            self.assertEqual([], runs, msg)
            self.assertIn('未到检查间隔', msg)
            self.assertIn('本轮未查未转', msg)

    def test_second_heartbeat_blocked_by_own_last_check(self):
        # 第一轮到期洗版一次，第二轮心跳（本体时间没更新）不再跑
        with tempfile.TemporaryDirectory() as td:
            self.seed(td, {'17|115|1': 20},
                      {'17|115|1': {'episode': 20, 'res': 3, 'tag': 0,
                                     'size': 100, 'source': 'TG/Re0'}})
            cand = [tg(1, 20, price=4, resolution='2160p')]
            msg, transfers, _, _ = self.run_chase(cand, [], td)
            self.assertEqual(1, len(transfers), msg)
            msg, transfers, searches, runs = self.run_chase(cand, [], td)
            self.assertEqual([], transfers, msg)
            self.assertEqual([], runs, msg)
            self.assertIn('未到检查间隔', msg)

    def test_manual_bypasses_due_gate(self):
        future = (datetime.now(timezone.utc)
                  + timedelta(hours=5)).isoformat()
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(
                [tg(1, 21, price=0)], [], td,
                params={'manual_force': True},
                the_sub=sub(next_check_at=future))
            self.assertEqual(1, len(transfers), msg)


class QualityBaseline(Case):
    def test_unknown_complete_wash_updates_baseline_no_repeat(self):
        # 未知全集 ep=0 洗版必须更新画质基准，手动再跑同候选不重复洗
        with tempfile.TemporaryDirectory() as td:
            self.seed(td, {'17|115|': 30},
                      {'17|115|': {'episode': 30, 'res': 3, 'tag': 0,
                                    'size': 100, 'source': 'TG/Re0'}},
                      {'17|115|': 30})
            cand = [tg(1, None, price=4, season=None, is_complete=True,
                       resolution='2160p')]
            msg, transfers, _, _ = self.run_chase(
                cand, [], td, params={'manual_force': True})
            self.assertEqual(1, len(transfers), msg)
            q = json.loads(Path(td, 'chase_quality.json').read_text())
            self.assertEqual(4, q['17|115|']['res'], q)
            self.assertEqual(30, q['17|115|']['episode'], q)
            msg, transfers, _, _ = self.run_chase(
                cand, [], td, params={'manual_force': True})
            self.assertEqual([], transfers, msg)

    def test_record_quality_unknown_ep_keeps_endpoint(self):
        with tempfile.TemporaryDirectory() as td:
            quality = {(17, '115', None): {
                'episode': 30, 'res': 3, 'tag': 0, 'size': 100}}
            plugin._record_quality(
                {'data_dir': td}, quality, (17, '115', None), 0,
                {'res': 4, 'tag': 4, 'size': 200}, 'TG/Re0', True)
            ent = quality[(17, '115', None)]
            self.assertEqual(30, ent['episode'])
            self.assertEqual(4, ent['res'])


class CrossBucket(Case):
    def test_pansou_s01_low_blocked_by_unknown_progress(self):
        with tempfile.TemporaryDirectory() as td:
            self.seed(td, {'17|115|': 30})
            msg, transfers, _, _ = self.run_chase(
                [], [pansou_row(26)], td,
                params={'manual_force': True})
            self.assertEqual([], transfers, msg)
            self.assertIn('已有集数高于候选', msg)

    def test_tg_s01_low_blocked_by_unknown_progress(self):
        with tempfile.TemporaryDirectory() as td:
            self.seed(td, {'17|115|': 30})
            msg, transfers, _, _ = self.run_chase(
                [tg(1, 26, price=0)], [], td,
                params={'manual_force': True})
            self.assertEqual([], transfers, msg)

    def test_s02e1_not_blocked_by_unknown_progress(self):
        with tempfile.TemporaryDirectory() as td:
            self.seed(td, {'17|115|': 24})
            msg, transfers, _, _ = self.run_chase(
                [tg(1, 1, price=0, season=2)], [], td,
                params={'manual_force': True})
            self.assertEqual(1, len(transfers), msg)

    def test_effective_helpers(self):
        have = {(17, '115', None): 30}
        self.assertEqual(30, plugin._effective_have(have, 17, '115', 1))
        self.assertEqual(0, plugin._effective_have(have, 17, '115', 2))
        self.assertTrue(plugin._has_complete(
            {(17, '115', None): 30}, 17, '115', 1))


if __name__ == '__main__':
    unittest.main()
