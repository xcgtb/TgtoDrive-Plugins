"""v1.10.26 回归：跨季合包分段解析 + TMDB 每季集数对账。

截图真实写法：人生复本「全2季」「S01全 S02更新到E07」
「S02E01-E10 全10集」「第1季已完结」「S01全」「S02全」、
闪电侠「全剧 S01-S09」。
"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11026',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def sub(sid=27, season=None):
    return {'id': sid, 'title': '人生复本', 'enabled': True,
            'tmdb_id': 1, 'media_type': 'tv',
            'metadata': {'season': season}}


def eps_map(sid, seasons):
    out = {}
    for season, v in seasons.items():
        eps = set(v) if isinstance(v, (set, list)) \
            else set(range(1, v + 1))
        out[(sid, '115', season)] = {
            'eps': eps, 'floor': 0, 'baseline': 1 in eps}
    return out


def seg_tuples(text):
    return [(s['season'], s['start'], s['end'], s['is_complete'])
            for s in plugin._parse_season_segments(text)]


class Parse(unittest.TestCase):
    def test_all_two_seasons(self):
        self.assertEqual(
            [(1, 1, 999, True), (2, 1, 999, True)],
            seg_tuples('【人.生.复.本 全2季】 4K.HDR&杜比视界'))

    def test_s01_full_s02_up_to_e07(self):
        self.assertEqual(
            [(1, 1, 999, True), (2, 1, 7, False)],
            seg_tuples('S01全 S02更新到E07 2160P WEBDL ATVP DV'))

    def test_s02_range_full10(self):
        self.assertEqual(
            [(2, 1, 10, True)],
            seg_tuples('人生复本 第二季 4K 全10集 S02E01-E10'))

    def test_season_ended_cn(self):
        self.assertEqual([(1, 1, 999, True)],
                         seg_tuples('第1季 已完结'))
        self.assertEqual([(2, 1, 999, True)],
                         seg_tuples('第2季 已完结'))
        self.assertEqual([(2, 1, 999, True)],
                         seg_tuples('【第二季·全】 4K 杜比视界'))

    def test_s01_full_s02_full(self):
        self.assertEqual([(1, 1, 999, True)],
                         seg_tuples('4K流媒体 [S01全] [DV.P8]'))
        self.assertEqual([(2, 1, 999, True)],
                         seg_tuples('4K流媒体 [S02全] [DV.P5]'))

    def test_whole_series_s01_s09(self):
        segs = seg_tuples('全剧 S01-S09')
        self.assertEqual(9, len(segs))
        self.assertEqual((1, 1, 999, True), segs[0])
        self.assertEqual((9, 1, 999, True), segs[-1])

    def test_single_range_and_episode(self):
        self.assertEqual([(2, 1, 5, False)],
                         seg_tuples('S02E01-E05'))
        self.assertEqual([(2, 1, 1, False)], seg_tuples('S02E01'))

    def test_body_mislabel_corrected(self):
        # 本体把跨季包标 S01E07+is_complete：主季纠正为 S02，
        # S02 分段不继承完结，S01 终点不被记成 7
        info = plugin._cand_episode({'candidate': {
            'season': 1, 'episode_end': 7, 'is_complete': True,
            'remark': 'S01全 S02更新到E07'}})
        self.assertEqual(2, info['season'])
        self.assertEqual(7, info['end'])
        self.assertFalse(info['is_complete'])
        self.assertEqual(999, info['segments'][0]['end'])

    def test_single_full_fills_known_end(self):
        info = plugin._cand_episode({'candidate': {
            'season': 1, 'episode_start': 1, 'episode_end': 30,
            'is_complete': False, 'remark': '[S01全]'}})
        self.assertEqual(30, info['end'])
        self.assertTrue(info['is_complete'])


class ClassifyRecordStop(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ctx = {'data_dir': self.td.name}

    def tearDown(self):
        self.td.cleanup()

    def classify(self, info, text, episodes=None, have=None,
                 stopped=None):
        return plugin._classify_segments(
            info, text, episodes or {}, 27, '115', have or {},
            None, {}, {}, stopped=stopped or {}, auto_stop=True,
            sub=sub())

    def test_cross_pack_new_s02_despite_s01_stopped(self):
        info = plugin._cand_episode({'candidate': {
            'season': 1, 'episode_end': 7, 'is_complete': True,
            'remark': 'S01全 S02更新到E07'}})
        kind, by_season, _ = self.classify(
            info, 'S01全 S02更新到E07',
            episodes=eps_map(27, {1: 9}),
            have={(27, '115', 1): 9},
            stopped={(27, 1): {'ep': 9}})
        self.assertEqual('new', kind)
        self.assertEqual(set(range(1, 8)), by_season[2])

    def test_cross_pack_gap_in_s02(self):
        info = plugin._row_episode({
            'season': 2, 'episode_start': 1, 'episode_end': 10,
            'remark': 'S02E01-E10 全10集'})
        kind, by_season, gaps = self.classify(
            info, 'S02E01-E10 全10集',
            episodes=eps_map(27, {2: {1, 2, 4, 5, 6, 7, 8, 9, 10}}),
            have={(27, '115', 2): 10})
        self.assertEqual('gap', kind)
        self.assertIn(3, gaps)

    def test_record_and_stop_per_segment(self):
        # 全2季转存：两季分别记完结标记+停止，不串账
        info = plugin._cand_episode({'candidate': {
            'season': 2, 'is_complete': True,
            'remark': '【人生复本 全2季】'}})
        have, progress, complete, episodes = {}, {}, {}, {}
        plugin._record_segments(
            self.ctx, episodes, have, progress, complete, {},
            27, '115', info, '全2季', {1: set(), 2: set()})
        self.assertIn((27, '115', 1), complete)
        self.assertIn((27, '115', 2), complete)
        stopped = {}
        changed = plugin._stop_segments(
            self.ctx, stopped, 27, sub(), info, '全2季',
            episodes, '115', have)
        self.assertTrue(changed)
        self.assertEqual({1, 2},
                         plugin._stopped_seasons(stopped, 27))
        self.assertFalse(plugin._stop_whole(sub(), stopped))

    def test_cross_pack_stop_only_s01_not_s02(self):
        info = plugin._cand_episode({'candidate': {
            'season': 1, 'episode_end': 7, 'is_complete': True,
            'remark': 'S01全 S02更新到E07'}})
        have, progress, complete, episodes = {}, {}, {}, {}
        kind, by_season, _ = self.classify(
            info, 'S01全 S02更新到E07')
        plugin._record_segments(
            self.ctx, episodes, have, progress, complete, {},
            27, '115', info, 'S01全 S02更新到E07', by_season)
        self.assertEqual(7, have[(27, '115', 2)])
        stopped = {}
        plugin._stop_segments(
            self.ctx, stopped, 27, sub(), info,
            'S01全 S02更新到E07', episodes, '115', have)
        self.assertEqual({1}, plugin._stopped_seasons(stopped, 27))

    def test_unknown_season_no_whole_stop_multi_tmdb(self):
        info = plugin._cand_episode({'candidate': {
            'is_complete': True, 'remark': '全集'}})
        stopped = {}
        fetch = lambda p: {'data': {
            'status': 'Returning Series', 'number_of_seasons': 2,
            'number_of_episodes': 19,
            'seasons': [{'season_number': 1, 'episode_count': 9},
                        {'season_number': 2, 'episode_count': 10}]}}
        plugin._stop_segments(
            self.ctx, stopped, 27, sub(), info, '全集',
            {}, '115', {}, fetch=fetch)
        self.assertEqual({}, stopped)


class TmdbSeasons(unittest.TestCase):
    DETAIL = {'status': 'Returning Series',
              'number_of_seasons': 2, 'number_of_episodes': 19,
              'seasons': [
                  {'season_number': 0, 'episode_count': 2},
                  {'season_number': 1, 'episode_count': 9},
                  {'season_number': 2, 'episode_count': 10}]}

    def test_counts_skip_specials(self):
        self.assertEqual({1: 9, 2: 10},
                         plugin._tmdb_season_counts(self.DETAIL))

    def test_past_season_stops_latest_not(self):
        # S01 齐 9 集停 S01；S02 是最新季未完结，齐 10 也不停
        stops = plugin._tmdb_stops(
            sub(), eps_map(27, {1: 9, 2: 10}), self.DETAIL)
        self.assertEqual([(1, 9)], stops)

    def test_ended_all_seasons_whole_stop(self):
        detail = {**self.DETAIL, 'status': 'Ended'}
        stops = plugin._tmdb_stops(
            sub(), eps_map(27, {1: 9, 2: 10}), detail)
        self.assertIn((None, 19), stops)
        self.assertEqual(
            19, plugin._tmdb_ended_ep(
                sub(), eps_map(27, {1: 9, 2: 10}), detail))

    def test_gap_no_stop(self):
        stops = plugin._tmdb_stops(
            sub(), eps_map(27, {1: {1, 2, 3, 4, 5, 6, 7, 8}}),
            self.DETAIL)
        self.assertEqual([], stops)

    def test_want_season_stops_that_season(self):
        stops = plugin._tmdb_stops(
            sub(season=1), eps_map(27, {1: 9}), self.DETAIL)
        self.assertEqual([(1, 9)], stops)


if __name__ == '__main__':
    unittest.main()
