import importlib.util
import pathlib
import unittest

SRC = pathlib.Path(__file__).parent.parent / 'plugin.py'
spec = importlib.util.spec_from_file_location('chase_plugin', SRC)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def info(season, end):
    return {'season': season, 'start': end, 'end': end,
            'is_complete': False, 'siblings': [], 'segments': []}


class SameEpisodeDedupTest(unittest.TestCase):
    def test_unknown_season_sees_s01_have(self):
        # 广州风云实况：盘搜 S01E30 已转（S01 桶=30），
        # Re0 同集季未知（未知桶=28）不能再判新集付费转。
        have = {(26, '115', 1): 30, (26, '115', None): 28}
        self.assertEqual(
            30, plugin._classify_have(have, 26, '115', None, 30))
        self.assertEqual(30, plugin._effective_have(have, 26, '115', 1))
        # 未知季 E01 可能是新季首集，不被 S01 旧进度挡
        self.assertEqual(
            28, plugin._classify_have(have, 26, '115', None, 1))
        # S02 不被 S01/未知桶挡
        self.assertEqual(0, plugin._effective_have(have, 26, '115', 2))

    def test_unknown_season_same_episode_classifies_skip(self):
        have = {(26, '115', 1): 30, (26, '115', None): 28}
        episodes = {
            (26, '115', 1): {'eps': {28, 29, 30}, 'floor': 28,
                             'baseline': False},
            (26, '115', None): {'eps': {28}, 'floor': 28,
                                 'baseline': False},
        }
        kind, eps, gaps = plugin._classify_segments(
            info(None, 30), '广州风云 第30集', episodes, 26, '115',
            have, {'res': 4, 'rank': [6, 1, 1, 1, 1, 0, 1, 100]},
            {(26, '115', 1): {'res': 4,
                               'rank': [6, 1, 1, 1, 5, 0, 1, 0]}},
            {})
        self.assertEqual('skip', kind)

    def test_has_complete_symmetric_s01_unknown(self):
        complete = {(26, '115', 1): 30}
        self.assertTrue(plugin._has_complete(complete, 26, '115', None))
        self.assertFalse(plugin._has_complete(complete, 26, '115', 2))

    def test_round_guard_source_present(self):
        s = SRC.read_text()
        self.assertIn('_round_eps', s)
        self.assertIn('本轮同集已转一份', s)


if __name__ == '__main__':
    unittest.main()
