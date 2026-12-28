"""v1.10.24 回归：TMDB 完结交叉验证、画质读本体结构化规格。"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11024',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

GB = 1024 ** 3


def sub(sid=27, season=None):
    return {'id': sid, 'title': '九门', 'enabled': True,
            'tmdb_id': 271016, 'media_type': 'tv',
            'metadata': {'season': season}}


def eps_map(sid, seasons):
    """seasons: {season: max_ep} 或 {season: set}"""
    out = {}
    for season, v in seasons.items():
        eps = set(v) if isinstance(v, (set, list)) \
            else set(range(1, v + 1))
        out[(sid, '115', season)] = {
            'eps': eps, 'floor': 0, 'baseline': 1 in eps}
    return out


ENDED_1_30 = {'status': 'Ended', 'number_of_seasons': 1,
              'number_of_episodes': 30}


class TmdbEnded(unittest.TestCase):
    def test_jiumen_stock_stops(self):
        # 九门：转存包本体漏标完结，1-30 齐 + TMDB Ended 对上
        self.assertEqual(30, plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 30}), ENDED_1_30))

    def test_returning_not_stop(self):
        d = {**ENDED_1_30, 'status': 'Returning Series',
             'number_of_episodes': 36}
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 30}), d))

    def test_gap_not_stop(self):
        eps = eps_map(27, {1: set(range(1, 31)) - {15}})
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(), eps, ENDED_1_30))

    def test_short_not_stop(self):
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 28}), ENDED_1_30))

    def test_no_detail_not_stop(self):
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 30}), {}))

    def test_multi_season_sum_matches(self):
        d = {'status': 'Ended', 'number_of_seasons': 2,
             'number_of_episodes': 20}
        self.assertEqual(20, plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 10, 2: 10}), d))
        # 只齐第一季不整停
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 10}), d))
        # 第二季有缺口不整停
        eps = eps_map(27, {1: 10, 2: set(range(1, 11)) - {3}})
        self.assertIsNone(plugin._tmdb_ended_ep(sub(), eps, d))
        # 总数对不上不整停
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(), eps_map(27, {1: 10, 2: 9}), d))

    def test_specified_season_multi_not_stop(self):
        d = {'status': 'Ended', 'number_of_seasons': 2,
             'number_of_episodes': 20}
        self.assertIsNone(plugin._tmdb_ended_ep(
            sub(season=1), eps_map(27, {1: 10, 2: 10}), d))
        # 指定季单季可停
        self.assertEqual(30, plugin._tmdb_ended_ep(
            sub(season=1), eps_map(27, {1: 30}), ENDED_1_30))

    def test_derive_marks_and_caches(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            stopped = {}
            calls = []

            def fetch(path):
                calls.append(path)
                return {'data': dict(ENDED_1_30)}

            changed = plugin._derive_stopped_tmdb(
                ctx, {27: sub()}, stopped, eps_map(27, {1: 30}),
                fetch)
            self.assertTrue(changed)
            self.assertTrue(plugin._stop_whole(sub(), stopped))
            self.assertEqual({'ep': 30},
                             {k: v for k, v in
                              stopped[(27, None)].items()
                              if k == 'ep'})
            # 已整停不再打 TMDB
            plugin._derive_stopped_tmdb(
                ctx, {27: sub()}, stopped, eps_map(27, {1: 30}),
                fetch)
            self.assertEqual(1, len(calls))
            # 缓存落盘，读不到接口也能用旧缓存判定
            detail = plugin._tmdb_detail(
                ctx, sub(),
                lambda p: (_ for _ in ()).throw(RuntimeError()))
            self.assertEqual('Ended', detail['status'])


class SpecQuality(unittest.TestCase):
    def attrs(self, obj):
        return plugin._quality_attrs(obj)

    def test_structured_spec_priority(self):
        # 本体规格透传：备注泛写也认得出
        a = self.attrs({
            'remark': '最近剧集E25-26', 'resolution': '2160p',
            'technical_tags': ['Dolby Vision', 'HEVC', '10-bit'],
            'resource_spec_tags': ['2160p', 'WEB-DL', 'DoVi HQ',
                                   'DTS 5.1'],
            'resource_specs': {'resource_pix': '2160p',
                               'resource_type': 'WEB-DL',
                               'resource_effect': 'DoVi HQ',
                               'audio_encode': 'DTS 5.1'}})
        self.assertEqual('2160p', a['resolution'])
        self.assertEqual('dovi', a['dynamic_range'])
        self.assertEqual('10bit', a['bit_depth'])
        self.assertEqual('dts', a['audio'])
        self.assertEqual('web_dl', a['source_type'])

    def test_spec_resolution_beats_remark(self):
        a = self.attrs({'remark': '4K对比版另售 1080p',
                        'resource_specs': {'resource_pix': '1080p'}})
        self.assertEqual('1080p', a['resolution'])

    def test_remark_fills_profile(self):
        a = self.attrs({
            'remark': '[杜比视界P8+HDR][英语全景声]',
            'resource_spec_tags': ['2160p', 'REMUX', '杜比视界 HDR',
                                   'H.265', 'DDP 5.1 Atmos']})
        self.assertEqual('dovi_p8', a['dynamic_range'])
        self.assertEqual('ddp_atmos', a['audio'])
        self.assertEqual('h265', a['video_codec'])

    def test_dolby_spellings(self):
        for text in ('杜比', 'DV', '4K DV 60fps', '杜比视界HDR',
                     '杜比世界HDR', 'Dolby Vision', 'DoVi',
                     '杜比HDR'):
            a = self.attrs({'remark': '2160p ' + text})
            self.assertEqual('dovi', a['dynamic_range'], text)
        for text, want in (('DV P7', 'dovi_p7'),
                           ('杜比视界P5', 'dovi_p5'),
                           ('杜比P8', 'dovi_p8')):
            a = self.attrs({'remark': '2160p ' + text})
            self.assertEqual(want, a['dynamic_range'], text)

    def test_dolby_audio_not_dynamic(self):
        a = self.attrs({'remark': '2160p HDR 杜比数字+5.1'})
        self.assertEqual('hdr', a['dynamic_range'])
        self.assertEqual('ddp', a['audio'])
        a = self.attrs({'remark': '2160p 杜比全景声'})
        self.assertEqual('other', a['dynamic_range'])
        self.assertEqual('ddp_atmos', a['audio'])
        a = self.attrs({'remark': '2160p 杜比数字5.1'})
        self.assertEqual('other', a['dynamic_range'])
        self.assertEqual('ac3', a['audio'])

    def test_hdr_vivid_dot_and_frame(self):
        a = self.attrs({'remark': '2160p HDR.Vivid.H.265.10bit'
                                  '.DDP5.1 60帧'})
        self.assertEqual('hdr_vivid', a['dynamic_range'])
        self.assertEqual('60', a['frame_rate'])
        self.assertEqual('ddp', a['audio'])
        # 菁彩声是音频，不误判 HDR Vivid
        a = self.attrs({'remark': '2160p SDR 菁彩声'})
        self.assertEqual('sdr', a['dynamic_range'])
        self.assertEqual('audio_vivid', a['audio'])

    def test_size_formats(self):
        cases = {'128.08G': 128.08, '165.9': 165.9, '34': 34,
                 '5G': 5, '1.11 GB': 1.11, '165.46GB': 165.46,
                 '512MB': 0.5}
        for raw, gb in cases.items():
            self.assertAlmostEqual(
                gb * GB, plugin._size_bytes({'size': raw}),
                delta=GB * 0.01, msg=raw)
        self.assertEqual(0, plugin._size_bytes({'size': ''}))
        self.assertEqual(0, plugin._size_bytes({}))

    def test_jiumen170_vs168_rank(self):
        # 九门170 杜比包 > 168 HDR10 包（结构化规格判定）
        q170 = plugin._quality_of({
            'remark': '九门.S01E01-E30 4K WEB-DL HQ DV DTS5.1',
            'size': '128.08G', 'dolby_vision': True,
            'technical_tags': ['Dolby Vision'],
            'resource_specs': {'resource_pix': '2160p',
                               'resource_effect': 'DoVi HQ',
                               'audio_encode': 'DTS 5.1'}})
        q168 = plugin._quality_of({
            'remark': 'S01 E01-E30 4K HDR10 H.265 10-bit 60fps',
            'size': '157.72 GB',
            'technical_tags': ['HDR10', 'HEVC', '10-bit', 'DTS'],
            'resource_specs': {'resource_pix': '2160p',
                               'resource_effect': 'HDR10'}})
        self.assertGreater(q170['rank'], q168['rank'])
        self.assertGreater(q170['size'], 100 * GB)


if __name__ == '__main__':
    unittest.main()
