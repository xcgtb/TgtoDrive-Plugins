"""v1.10.23 回归：缺口补集、同集高画质优先、完结不误停。"""
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11023',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sub(**kw):
    s = {'id': 26, 'title': '广州风云', 'enabled': True,
         'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
         'interval_minutes': 360, 'metadata': {'season': None},
         'preferences': {'max_points': 10},
         'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                    'max_points': 10,
                    'preferences': {'max_points': 10}}]}
    s.update(kw)
    return s


def re0(cid, start, end, price=0, status='skipped', **kw):
    c = {'source': 'hdhive', 'provider': '115', 'target_provider': '115',
         'slug': 's%d' % cid, 'share_url': 'https://115.com/s/%d' % cid,
         'unlock_points': price, 'season': 1,
         'episode_start': start, 'episode_end': end}
    c.update(kw)
    return {'id': cid, 'subscription_id': 26, 'status': status,
            'candidate': c}


class Parse(unittest.TestCase):
    def test_haven_interval_not_misrecord_15(self):
        # 栖影包本体只给终点24（start=16），备注区间记账不误记15
        info = {'season': 1, 'start': 16, 'end': 24,
                'is_complete': False, 'siblings': []}
        eps = plugin._candidate_episodes(
            info, '广州风云 第1季 · 第1-14、16-24集 2160p')
        self.assertEqual(set(range(1, 15)) | set(range(16, 25)), eps)
        self.assertNotIn(15, eps)

    def test_only_end_conservative(self):
        info = {'season': 1, 'start': None, 'end': 24,
                'is_complete': False, 'siblings': []}
        self.assertEqual({24}, plugin._candidate_episodes(info, '4K'))
        self.assertEqual({28}, plugin._candidate_episodes(
            {**info, 'end': 28}, '更至28集·缺15'))

    def test_missing_text_subtracted(self):
        eps = plugin._parse_episode_text('第1-28集 缺15')
        self.assertNotIn(15, eps)
        self.assertIn(28, eps)


class Chase(unittest.TestCase):
    def run_chase(self, cands, td, params=None):
        transfers = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': cands}).encode())
            if url.endswith('/resources/search'):
                return FakeResp(json.dumps(
                    {'data': {'items': [], 'errors': []}}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                return FakeResp(json.dumps({'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': [sub()]}).encode())
            return FakeResp(json.dumps({'success': True}).encode())

        p = {'token': 't', 'hdhaven_enabled': False,
             'pansou_enabled': False}
        p.update(params or {})
        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = plugin.chase_fix(p, {'data_dir': td})
        return msg, transfers

    def seed_gap(self, td):
        # 已转栖影包 1-14、16-24 + 27-28，进度终点28，缺15/25/26
        Path(td, 'chase_progress.json').write_text(
            json.dumps({'26|115|1': 28}))
        Path(td, 'hdhaven_ledger.json').write_text(json.dumps({
            'k1': {'subscription_id': 26, 'target': '115', 'season': 1,
                   'episode': 24, 'transferred': True,
                   'episodes': sorted(set(range(1, 15))
                                      | set(range(16, 25)))}}))
        return [re0(1, 27, 28, status='transferred', remark='27-28集')]

    def test_gap_fill_below_have_end(self):
        with tempfile.TemporaryDirectory() as td:
            cands = self.seed_gap(td) + [
                re0(136, 15, 15, price=4, remark='第15集',
                    resolution='2160p'),
                re0(148, 25, 26, price=4, remark='最近剧集E25-26',
                    resolution='2160p')]
            msg, transfers = self.run_chase(cands, td)
            ids = [t['candidate_item_id'] for t in transfers]
            self.assertEqual({136, 148}, set(ids), msg)
            self.assertIn('补缺口', msg)
            eps = plugin._load_episodes({'data_dir': td})
            self.assertEqual(
                set(), plugin._gap_eps(eps, 26, '115', 1, 28))

    def test_gap_priority_over_new_and_quality_first(self):
        with tempfile.TemporaryDirectory() as td:
            cands = self.seed_gap(td) + [
                re0(2, 29, 29, price=0, remark='第29集',
                    resolution='1080p'),
                re0(3, 15, 15, price=4, remark='第15集',
                    resolution='1080p'),
                re0(4, 15, 15, price=8, remark='第15集',
                    resolution='2160p')]
            msg, transfers = self.run_chase(cands, td)
            ids = [t['candidate_item_id'] for t in transfers]
            # 缺口先于追新；同缺口集高画质(2160p,8分)优先低画质零分外
            self.assertEqual(4, ids[0], msg)
            self.assertIn(2, ids, msg)
            self.assertNotIn(3, ids, msg)

    def test_same_latest_high_quality_before_points(self):
        info = {'season': 1, 'end': 29, 'is_complete': False}
        self.assertLess(
            plugin._pool_key(1, info, 8, {'res': 4, 'tag': 4}),
            plugin._pool_key(1, info, 0, {'res': 3, 'tag': 0}))
        # 同画质才比积分零分优先
        self.assertLess(
            plugin._pool_key(1, info, 0, {'res': 4, 'tag': 0}),
            plugin._pool_key(1, info, 5, {'res': 4, 'tag': 0}))

    def test_complete_with_gap_not_stop(self):
        with tempfile.TemporaryDirectory() as td:
            cands = self.seed_gap(td) + [
                re0(9, 1, 28, price=0, is_complete=True,
                    remark='1-28集全集 缺15', resolution='2160p')]
            # 全集包备注缺15：覆盖25/26缺口可转，但15仍缺不停止
            msg, transfers = self.run_chase(cands, td)
            self.assertEqual(1, len(transfers), msg)
            stopped = Path(td, 'chase_stopped.json')
            self.assertFalse(
                stopped.exists() and '26|' in stopped.read_text(),
                msg)

    def test_stock_only_end_no_false_gap_spend(self):
        # 存量只有终点28、无集数集合：不把1-27误判缺口花分
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(
                json.dumps({'26|115|1': 28}))
            cands = [re0(5, 15, 15, price=4, remark='第15集',
                         resolution='2160p')]
            msg, transfers = self.run_chase(cands, td)
            self.assertEqual([], transfers, msg)


if __name__ == '__main__':
    unittest.main()


class QualityLadder(unittest.TestCase):
    """定版口径：追新第一不漏集；同最新集画质阶梯
    杜比4K > 4K HDR > 4K普通 > 1080p；高画质落后集数不选。"""

    def key(self, end, res, tag, pts=5, gap=False):
        info = {'season': 1, 'end': end, 'is_complete': False}
        return plugin._pool_key(1, info, pts,
                                {'res': res, 'tag': tag}, gap=gap)

    def test_ladder_same_episode(self):
        dv4k = self.key(29, 4, 4)
        hdr4k = self.key(29, 4, 3)
        plain4k = self.key(29, 4, 0)
        p1080 = self.key(29, 3, 3)
        self.assertLess(dv4k, hdr4k)
        self.assertLess(hdr4k, plain4k)
        self.assertLess(plain4k, p1080)

    def test_episode_beats_quality(self):
        # 最新集普通画质 > 落后很多集的杜比4K，画质不压集数
        self.assertLess(self.key(29, 3, 0), self.key(24, 4, 4))
        self.assertLess(self.key(29, 4, 0), self.key(28, 4, 4))

    def test_gap_beats_new(self):
        self.assertLess(self.key(15, 3, 0, gap=True),
                        self.key(29, 4, 4))


class WashStrategyReuse(unittest.TestCase):
    """复用本体115整理洗版设置：实际设置经 /api/env 读取，
    兜底照抄用户当前115设置阶梯。"""

    def rank(self, remark, strategy=None):
        return plugin._quality_of(
            {'remark': remark, 'resolution': '2160p'},
            strategy)['rank']

    def test_dynamic_ladder_115(self):
        # 用户115设置：dovi_p7>p5>p8>dovi>hdr10_plus>hdr_vivid
        # >hdr10>hdr>sdr
        order = ['2160p DoVi P7', '2160p DoVi P5', '2160p DoVi P8',
                 '2160p Dolby Vision', '2160p HDR10+',
                 '2160p HDR Vivid', '2160p HDR10', '2160p HDR',
                 '2160p SDR']
        ranks = [self.rank(x) for x in order]
        self.assertEqual(sorted(ranks, reverse=True), ranks)

    def test_resolution_before_dynamic(self):
        # 本体 order 分辨率在动态范围前：4K SDR > 1080p DoVi
        self.assertGreater(self.rank('2160p SDR'),
                           plugin._quality_of(
                               {'remark': '1080p Dolby Vision',
                                'resolution': '1080p'})['rank'])

    def test_fetch_and_per_provider(self):
        strat115 = {'order': ['dynamic_range'], 'rules': {
            'dynamic_range': {'enabled': True, 'priorities': [
                'dovi', 'sdr', 'other']}}}
        strat_gy = {'order': ['dynamic_range'], 'rules': {
            'dynamic_range': {'enabled': True, 'priorities': [
                'sdr', 'dovi', 'other']}}}
        env = {'data': {'sections': [{'items': [
            {'key': 'ENV_115_ORGANIZE_WASH_STRATEGY_JSON',
             'value': json.dumps(strat115)},
            {'key': 'ENV_GUANGYA_ORGANIZE_WASH_STRATEGY_JSON',
             'value': json.dumps(strat_gy)}]}]}}
        got = plugin._fetch_wash_strategies(lambda path: env)
        self.assertEqual(strat115, got['115'])
        # 光鸭实际设置动态范围反序，照用户设置复用不自创
        self.assertGreater(
            self.rank('2160p SDR', got['guangya']),
            self.rank('2160p Dolby Vision', got['guangya']))
        self.assertEqual({}, plugin._fetch_wash_strategies(
            lambda path: (_ for _ in ()).throw(RuntimeError('x'))))
