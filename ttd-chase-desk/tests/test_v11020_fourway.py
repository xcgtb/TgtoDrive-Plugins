"""v1.10.20 回归：三路追新排序、盘搜接入、洗版。"""
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11020',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sub():
    return {'id': 17, 'title': '嫁金钗', 'enabled': True,
            'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
            'interval_minutes': 360,
            'preferences': {'max_points': 10},
            'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                       'max_points': 10,
                       'preferences': {'max_points': 10}}]}


def re0(cid, ep, price=0, **kw):
    c = {'source': 'hdhive', 'provider': '115', 'target_provider': '115',
         'slug': 's%d' % cid, 'share_url': 'https://115.com/s/%d' % cid,
         'unlock_points': price, 'season': 1, 'episode_end': ep}
    c.update(kw)
    return {'id': cid, 'subscription_id': 17, 'status': 'skipped',
            'candidate': c}


def pansou_row(ep, **kw):
    row = {'title': '嫁金钗 S01', 'provider': '115',
           'share_url': 'https://115.com/s/pansou%d' % ep,
           'season': 1, 'episode_end': ep, 'unlock_points': 0}
    row.update(kw)
    return row


class ChaseCase(unittest.TestCase):
    def run_chase(self, cands, pansou_rows, td, params=None):
        transfers = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': cands}).encode())
            if url.endswith('/resources/search'):
                rows = pansou_rows if 'pansou' in str(
                    body.get('sources')) else []
                return FakeResp(json.dumps(
                    {'data': {'items': rows, 'errors': []}}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                return FakeResp(json.dumps({'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': [sub()]}).encode())
            return FakeResp(json.dumps({'success': True}).encode())

        p = {'token': 't', 'hdhaven_enabled': False}
        p.update(params or {})
        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = plugin.chase_fix(p, {'data_dir': td})
        return msg, transfers


class FourWay(ChaseCase):
    def test_pansou_newest_wins_over_tg_free_older(self):
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(
                [re0(1, 19, price=0)], [pansou_row(20)], td)
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('pansou', transfers[0]['source'])
            self.assertIn('盘搜·《嫁金钗》', msg)
            self.assertIn('0分', msg)

    def test_pansou_zero_wins_same_episode_over_tg_paid(self):
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(
                [re0(1, 20, price=5)], [pansou_row(20)], td)
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('pansou', transfers[0]['source'])

    def test_re0_newest_wins_over_pansou_older(self):
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(
                [re0(1, 21, price=5)], [pansou_row(20)], td)
            self.assertEqual(1, len(transfers), msg)
            self.assertEqual(1, transfers[0]['candidate_item_id'])

    def test_pansou_disabled_no_search(self):
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(
                [], [pansou_row(20)], td, {'pansou_enabled': False})
            self.assertEqual([], transfers, msg)
            self.assertIn('盘搜联动已关闭', msg)

    def test_pansou_title_mismatch_skipped(self):
        row = pansou_row(20, title='别的剧 S01')
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase([], [row], td)
            self.assertEqual([], transfers, msg)
            self.assertIn('剧名不符', msg)

    def test_wash_better_quality_same_episode(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(
                json.dumps({'17|115|1': 20}))
            Path(td, 'chase_quality.json').write_text(json.dumps(
                {'17|115|1': {'episode': 20, 'res': 3, 'tag': 0,
                              'size': 100, 'source': 'Re0'}}))
            msg, transfers = self.run_chase(
                [], [pansou_row(20, resolution='2160p')], td)
            self.assertEqual(1, len(transfers), msg)
            self.assertIn('洗版', msg)

    def test_no_wash_without_quality_record(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(
                json.dumps({'17|115|1': 20}))
            msg, transfers = self.run_chase(
                [], [pansou_row(20, resolution='2160p')], td)
            self.assertEqual([], transfers, msg)

    def test_no_wash_lower_quality(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(
                json.dumps({'17|115|1': 20}))
            Path(td, 'chase_quality.json').write_text(json.dumps(
                {'17|115|1': {'episode': 20, 'res': 4, 'tag': 3,
                              'size': 100, 'source': 'Re0'}}))
            msg, transfers = self.run_chase(
                [], [pansou_row(20, resolution='1080p')], td)
            self.assertEqual([], transfers, msg)


class Quality(unittest.TestCase):
    def test_better_rules(self):
        old = {'res': 3, 'tag': 0, 'size': 100}
        self.assertTrue(plugin._quality_better(
            {'res': 4, 'tag': 0, 'size': 50}, old))
        self.assertTrue(plugin._quality_better(
            {'res': 3, 'tag': 4, 'size': 50}, old))
        self.assertTrue(plugin._quality_better(
            {'res': 3, 'tag': 0, 'size': 200}, old))
        self.assertFalse(plugin._quality_better(
            {'res': 3, 'tag': 0, 'size': 120}, old))
        self.assertFalse(plugin._quality_better(
            {'res': 2, 'tag': 5, 'size': 999}, old))
        self.assertFalse(plugin._quality_better(
            {'res': 4, 'tag': 4, 'size': 999}, None))
        self.assertFalse(plugin._quality_better(
            {'res': 4, 'tag': 4, 'size': 999},
            {'res': 0, 'tag': 0, 'size': 0}))

    def test_pool_key_quality_first_newest_first(self):
        info20 = {'season': 1, 'end': 20, 'is_complete': False}
        info21 = {'season': 1, 'end': 21, 'is_complete': False}
        q = {'res': 4, 'tag': 0}
        self.assertLess(plugin._pool_key(1, info21, 9, q),
                        plugin._pool_key(1, info20, 0, q))
        # v1.10.23：同集高画质优先于零分；同画质零分优先
        self.assertLess(plugin._pool_key(1, info20, 5, q),
                        plugin._pool_key(1, info20, 0, {'res': 2}))
        self.assertLess(plugin._pool_key(1, info20, 0, q),
                        plugin._pool_key(1, info20, 5, q))


if __name__ == '__main__':
    unittest.main()
