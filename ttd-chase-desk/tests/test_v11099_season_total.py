"""v1.10.99 回归：法警小队 S02 共10集已到E9，卡片显示
S02E9/10，不再误显全集（集数未知）。"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11099',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class SeasonTotal(unittest.TestCase):
    def test_counts_from_seasons(self):
        detail = {'seasons': [
            {'season_number': 1, 'episode_count': 13},
            {'season_number': 2, 'episode_count': 10}]}
        self.assertEqual(plugin._tmdb_season_counts(detail),
                         {1: 13, 2: 10})

    def test_e9_of_10_not_covered_e10_covered(self):
        sid = 32
        eps = {(sid, '115', 2): {'eps': set(range(1, 10))}}
        self.assertFalse(plugin._tmdb_covered(
            eps, sid, 2, 10, ['115']))
        eps[(sid, '115', 2)]['eps'].add(10)
        self.assertTrue(plugin._tmdb_covered(
            eps, sid, 2, 10, ['115']))

    def test_display_target_keeps_total(self):
        current = {'provider': '115', 'have_season': 2, 'have_ep': 9,
                   'have_complete': True,
                   'have_complete_unknown': True, 'max_points': 10}
        previous = {'provider': '115', 'have_season': 2, 'have_ep': 9,
                    'season_total': 10, 'have_complete': False,
                    'have_complete_ep': 10,
                    'have_complete_unknown': False, 'max_points': 10}
        got = plugin._display_target(current, previous, None)
        self.assertEqual(got['season_total'], 10)
        self.assertFalse(got['have_complete'])
        self.assertFalse(got['have_complete_unknown'])

    def test_page_shows_total(self):
        js = (ROOT / 'page.js').read_text(encoding='utf-8')
        self.assertIn("t.season_total ? '/' + t.season_total", js)
        self.assertIn('have_complete_unknown && !t.season_total', js)


if __name__ == '__main__':
    unittest.main()
