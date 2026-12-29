"""v1.10.29 回归：确认/编辑页季下拉读 TMDB、画质读 115 洗版、
4K/1080P 优先真生效排序。"""
import importlib.util, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'ttd_chase_v11028', ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def cand(res, remark=''):
    return {'title': '剧 S01E05', 'resolution': res, 'remark': remark,
            'season': 1, 'episode_end': 5}


def key_of(row, pref):
    info = plugin._row_episode(row)
    return plugin._pool_key(info['season'], info, 4,
                            plugin._quality_of(row),
                            plugin._pref_rank(row, pref))


class SeasonOptions(unittest.TestCase):
    def test_counts(self):
        detail = {'number_of_seasons': 2, 'seasons': [
            {'season_number': 0, 'episode_count': 3},
            {'season_number': 1, 'episode_count': 9},
            {'season_number': 2, 'episode_count': 10}]}
        self.assertEqual(plugin._season_options(detail), [
            {'season': 1, 'episode_count': 9},
            {'season': 2, 'episode_count': 10}])

    def test_total_only_and_empty(self):
        self.assertEqual(
            plugin._season_options({'number_of_seasons': 9}),
            [{'season': n, 'episode_count': None}
             for n in range(1, 10)])
        self.assertEqual(plugin._season_options({}), [])
        self.assertEqual(plugin._season_options(None), [])


class WashSummary(unittest.TestCase):
    def test_fallback_summary(self):
        text = plugin._wash_summary(None)
        self.assertIn('分辨率 4320p>2160p>1440p>1080p', text)
        self.assertIn('动态范围 杜比P7', text)
        self.assertIn('编码 AV1>H.265>H.264', text)

    def test_actual_strategy(self):
        strat = {'order': ['dynamic_range', 'resolution'], 'rules': {
            'resolution': {'enabled': True,
                           'priorities': ['1080p', '2160p']},
            'dynamic_range': {'enabled': False,
                              'priorities': ['dovi']}}}
        self.assertEqual(plugin._wash_summary(strat),
                         '分辨率 1080p>2160p')


class EditMeta(unittest.TestCase):
    def test_meta_reads_tmdb_and_wash(self):
        detail = {'status': 'Returning Series',
                  'number_of_seasons': 2, 'number_of_episodes': 19,
                  'seasons': [
                      {'season_number': 1, 'episode_count': 9},
                      {'season_number': 2, 'episode_count': 10}]}
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            with mock.patch.object(
                    plugin, '_page_req',
                    side_effect=lambda params, path, **kw: (
                        {'data': detail} if 'details' in path
                        else {'data': {'items': []}})):
                meta = plugin._edit_meta(
                    {}, {'tmdb_id': 123, 'media_type': 'tv'}, ctx)
        self.assertEqual([s['season'] for s in meta['seasons']],
                         [1, 2])
        self.assertEqual(meta['seasons'][1]['episode_count'], 10)
        self.assertIn('分辨率', meta['wash_summary'])
        self.assertEqual(meta['wash_source'], 'fallback')

    def test_movie_no_seasons(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(
                    plugin, '_page_req',
                    return_value={'data': {'items': []}}):
                meta = plugin._edit_meta(
                    {}, {'tmdb_id': 1, 'media_type': 'movie'},
                    {'data_dir': td})
        self.assertEqual(meta['seasons'], [])


class PrefSort(unittest.TestCase):
    def test_1080_pref_beats_2160(self):
        pref = {'resolutions': ['1080p', '2160p']}
        rows = [cand('2160p', '杜比视界'), cand('1080p')]
        rows.sort(key=lambda r: key_of(r, pref))
        self.assertEqual(rows[0]['resolution'], '1080p')

    def test_4k_pref_beats_1080_and_4320_counts(self):
        pref = {'resolutions': ['2160p', '1080p']}
        rows = [cand('1080p'), cand('4320p')]
        rows.sort(key=lambda r: key_of(r, pref))
        self.assertEqual(rows[0]['resolution'], '4320p')
        self.assertEqual(plugin._pref_rank(cand('2160p'), pref), 0)

    def test_keep_no_interference(self):
        rows = [cand('1080p'), cand('2160p', '杜比视界')]
        rows.sort(key=lambda r: key_of(r, {}))
        self.assertEqual(rows[0]['resolution'], '2160p')
        self.assertEqual(plugin._pref_rank(cand('1080p'), {}), 0)

    def test_pref_from_remark_spec(self):
        # 备注规格透传识别：无 resolution 字段靠备注 2160p
        row = {'title': '剧', 'remark': 'S01E05 2160p 杜比视界',
               'season': 1, 'episode_end': 5}
        self.assertEqual(plugin._pref_rank(
            row, {'resolutions': ['2160p', '1080p']}), 0)


if __name__ == '__main__':
    unittest.main()


class ManifestActions(unittest.TestCase):
    def test_edit_meta_declared(self):
        import json
        meta = json.loads((ROOT / 'plugin.json').read_text())
        self.assertIn('edit_meta', meta['sidebar'][0]['actions'])


class SeasonFallback(unittest.TestCase):
    def test_single_season_episode_fallback(self):
        detail = {'number_of_seasons': 1, 'number_of_episodes': 30}
        self.assertEqual(plugin._season_options(detail),
                         [{'season': 1, 'episode_count': 30}])
