"""v1.10.22 回归：完结自动停止从严判定，防误停漏集。"""
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11022',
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
         'interval_minutes': 360, 'metadata': {'season': None},
         'preferences': {'max_points': 10},
         'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                    'max_points': 10,
                    'preferences': {'max_points': 10}}]}
    s.update(kw)
    return s


def re0(cid, ep, price=0, season=None, status='skipped', **kw):
    c = {'source': 'hdhive', 'provider': '115', 'target_provider': '115',
         'slug': 's%d' % cid, 'share_url': 'https://115.com/s/%d' % cid,
         'unlock_points': price, 'season': season, 'episode_end': ep}
    c.update(kw)
    return {'id': cid, 'subscription_id': 17, 'status': status,
            'candidate': c}


class Strict(unittest.TestCase):
    def info(self, **kw):
        base = {'season': None, 'start': 1, 'end': 30,
                'is_complete': True, 'structured': True}
        base.update(kw)
        return base

    def test_known_complete_start1(self):
        self.assertTrue(plugin._strict_complete(
            self.info(), '30集全', sub()))

    def test_segment_not_complete(self):
        # 27-30 分段包即使标全集也不算完结
        self.assertFalse(plugin._strict_complete(
            self.info(start=27), '27-30集 全集', sub()))

    def test_not_complete_flag(self):
        self.assertFalse(plugin._strict_complete(
            self.info(is_complete=False), '全集', sub()))

    def test_unknown_needs_explicit_text(self):
        unk = self.info(start=None, end=999)
        self.assertTrue(plugin._strict_complete(unk, '嫁金钗全集', sub()))
        self.assertTrue(plugin._strict_complete(unk, '已完结', sub()))
        self.assertFalse(plugin._strict_complete(unk, '4K 高码', sub()))

    def test_known_no_start_no_text_unsure(self):
        self.assertFalse(plugin._strict_complete(
            self.info(start=None), '4K 高码', sub()))

    def test_season_mismatch(self):
        want2 = sub(metadata={'season': 2})
        self.assertFalse(plugin._strict_complete(
            self.info(season=1), '全集', want2))
        self.assertTrue(plugin._strict_complete(
            self.info(season=2), '全集', want2))

    def test_stop_whole_rules(self):
        # 季未知全集停整部；全季订阅只 S01 完结不整停；指定季完结停
        self.assertTrue(plugin._stop_whole(sub(), {(17, None): {}}))
        self.assertFalse(plugin._stop_whole(sub(), {(17, 1): {}}))
        self.assertTrue(plugin._stop_whole(
            sub(metadata={'season': 1}), {(17, 1): {}}))
        self.assertFalse(plugin._stop_whole(
            sub(metadata={'season': 2}), {(17, 1): {}}))


class Chase(unittest.TestCase):
    def run_chase(self, cands, td, params=None, the_sub=None,
                  fail_transfer=False):
        transfers, searches, runs = [], [], []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': cands}).encode())
            if url.endswith('/resources/search'):
                searches.append(body)
                return FakeResp(json.dumps(
                    {'data': {'items': [], 'errors': []}}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                if fail_transfer:
                    raise RuntimeError('transfer boom')
                return FakeResp(json.dumps({'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps(
                    {'data': [the_sub or sub()]}).encode())
            if '/run' in url:
                runs.append(url)
            return FakeResp(json.dumps({'success': True}).encode())

        p = {'token': 't', 'hdhaven_enabled': False,
             'pansou_enabled': False}
        p.update(params or {})
        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = plugin.chase_fix(p, {'data_dir': td})
        return msg, transfers, searches, runs

    def stopped(self, td):
        p = Path(td, 'chase_stopped.json')
        return json.loads(p.read_text()) if p.exists() else {}

    def test_complete_transfer_stops_then_no_retrieval(self):
        cand = [re0(1, 30, episode_start=1, is_complete=True,
                    remark='30集全')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(cand, td)
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('已完结，自动停止追更', msg)
            self.assertIn('17|', self.stopped(td))
            # 下一轮：不再检索/转存
            msg, transfers, searches, runs = self.run_chase(cand, td)
            self.assertEqual([], transfers, msg)
            self.assertEqual([], runs, msg)
            self.assertIn('已完结已停止', msg)

    def test_segment_transfer_does_not_stop(self):
        cand = [re0(1, 30, episode_start=27, is_complete=True,
                    remark='27-30集')]
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(
                json.dumps({'17|115|': 26}))
            msg, transfers, _, _ = self.run_chase(cand, td)
            self.assertEqual(1, len(transfers), msg)
            self.assertEqual({}, self.stopped(td), msg)

    def test_failed_transfer_does_not_stop(self):
        cand = [re0(1, 30, episode_start=1, is_complete=True,
                    remark='30集全')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(
                cand, td, fail_transfer=True)
            self.assertEqual({}, self.stopped(td), msg)

    def test_unknown_explicit_stops(self):
        cand = [re0(1, None, is_complete=True, remark='嫁金钗全集')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(cand, td)
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('17|', self.stopped(td), msg)

    def test_unknown_no_text_no_stop(self):
        cand = [re0(1, None, is_complete=True, remark='4K 高码')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(cand, td)
            self.assertEqual({}, self.stopped(td), msg)

    def test_s01_complete_all_season_not_whole_stop(self):
        # 全季订阅 S01 全集：按季记，S02 新集仍可追
        cand = [re0(1, 30, season=1, episode_start=1,
                    is_complete=True, remark='S01 全集')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(cand, td)
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('17|1', self.stopped(td), msg)
            cand2 = [re0(2, 1, season=2, episode_start=1)]
            msg, transfers, _, runs = self.run_chase(
                cand2, td, params={'manual_force': True})
            self.assertEqual(1, len(transfers), msg)
            self.assertTrue(runs, msg)

    def test_auto_stop_off_continues(self):
        cand = [re0(1, 30, episode_start=1, is_complete=True,
                    remark='30集全')]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _, _ = self.run_chase(
                cand, td, params={'complete_auto_stop': False})
            self.assertEqual(1, len(transfers), msg)
            self.assertEqual({}, self.stopped(td), msg)
            # 关掉时已停止记录也不挡
            Path(td, 'chase_stopped.json').write_text(
                json.dumps({'17|': {'ep': 30}}))
            cand2 = [re0(2, 30, episode_start=1, is_complete=True,
                         remark='30集全', resolution='2160p')]
            Path(td, 'chase_quality.json').write_text(json.dumps(
                {'17|115|': {'episode': 30, 'res': 3, 'tag': 0,
                             'size': 100, 'source': 'Re0'}}))
            msg, transfers, _, runs = self.run_chase(
                cand2, td, params={'complete_auto_stop': False,
                        'manual_force': True})
            self.assertTrue(runs, msg)

    def test_stock_derive_only_transferred_strict(self):
        with tempfile.TemporaryDirectory() as td:
            stopped = {}
            cands = [
                re0(1, 30, episode_start=27, is_complete=True,
                    status='transferred', remark='27-30集'),
                re0(2, 30, episode_start=1, is_complete=True,
                    status='skipped', remark='30集全'),
            ]
            changed = plugin._derive_stopped(
                {'data_dir': td}, {17: sub()}, cands, stopped)
            self.assertFalse(changed)
            self.assertEqual({}, stopped)
            cands.append(re0(3, 30, episode_start=1, is_complete=True,
                             status='transferred', remark='30集全'))
            changed = plugin._derive_stopped(
                {'data_dir': td}, {17: sub()}, cands, stopped)
            self.assertTrue(changed)
            self.assertIn((17, None), stopped)


if __name__ == '__main__':
    unittest.main()
