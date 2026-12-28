"""v1.10.25 回归：完结卡片自动显示全集字样。"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11025',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def sub(sid=27, season=None):
    return {'id': sid, 'metadata': {'season': season}}


class CardComplete(unittest.TestCase):
    def test_tmdb_stopped_shows_complete(self):
        # 九门：包没完结标记，TMDB 验证整停（季未知账本）
        stopped = {(27, None): {'ep': 30}}
        self.assertTrue(plugin._card_complete(
            False, sub(), stopped, 1, True))

    def test_package_marked_shows_complete(self):
        # 嫁金钗：包带标记
        self.assertTrue(plugin._card_complete(
            30, sub(17), {}, None, True))

    def test_season_stopped_shows_complete(self):
        stopped = {(27, 1): {'ep': 30}}
        self.assertTrue(plugin._card_complete(
            False, sub(), stopped, 1, True))
        self.assertFalse(plugin._card_complete(
            False, sub(), stopped, 2, True))

    def test_tracking_no_complete(self):
        self.assertFalse(plugin._card_complete(
            False, sub(26), {(27, None): {'ep': 30}}, 1, True))

    def test_auto_stop_off_only_package(self):
        stopped = {(27, None): {'ep': 30}}
        self.assertFalse(plugin._card_complete(
            False, sub(), stopped, 1, False))
        self.assertTrue(plugin._card_complete(
            30, sub(), stopped, 1, False))


if __name__ == '__main__':
    unittest.main()
