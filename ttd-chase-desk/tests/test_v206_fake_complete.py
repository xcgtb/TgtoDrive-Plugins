"""v2.0.6 回归：假全集包（标全集实际未集齐）不误停。

牧神记样本：S01 共125集、库存E01-E115、E116已排期，
Re0候选带全集标记转存后被记已完结停止，ep=null永不恢复。
"""
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

SUB = {'id': 61, 'title': '样例长剧', 'tmdb_id': 236534,
       'media_type': 'tv', 'rules': [{'target_provider': '115'}],
       'metadata': {}}
NEXT = (date.today() + timedelta(days=2)).isoformat()


def detail(status='Returning Series', count=125, nxt=True):
    d = {'status': status, 'number_of_seasons': 1,
         'number_of_episodes': count,
         'seasons': [{'season_number': 1, 'episode_count': count}]}
    if nxt:
        d['next_episode_to_air'] = {
            'air_date': NEXT, 'season_number': 1,
            'episode_number': 116}
    return d


def fetch_of(d):
    return lambda p: {'data': d}


def eps(n):
    return {(61, '115', 1): {'eps': set(range(1, n + 1)),
                             'floor': 0, 'baseline': True}}


class FakeComplete(unittest.TestCase):
    def stop(self, info, text, episodes, d):
        with tempfile.TemporaryDirectory() as td:
            stopped = {}
            changed = M._stop_segments(
                {'data_dir': td}, stopped, 61, SUB, info, text,
                episodes, '115', {(61, '115', 1): 115},
                fetch=fetch_of(d))
            return changed, stopped

    def test_fake_complete_known_end_below_tmdb_count(self):
        info = {'season': 1, 'start': 1, 'end': 115,
                'is_complete': True}
        changed, stopped = self.stop(
            info, 'S01E01-E115 全集', eps(115), detail())
        self.assertFalse(changed)
        self.assertEqual({}, stopped)

    def test_fake_complete_unknown_end_not_covered(self):
        info = {'season': 1, 'start': 1,
                'end': M.COMPLETE_UNKNOWN_EP, 'is_complete': True}
        changed, stopped = self.stop(
            info, 'S01 全集', eps(115), detail())
        self.assertFalse(changed)
        self.assertEqual({}, stopped)

    def test_true_complete_still_stops(self):
        info = {'season': 1, 'start': 1, 'end': 125,
                'is_complete': True}
        changed, stopped = self.stop(
            info, 'S01E01-E125 全集', eps(125),
            detail(status='Ended', nxt=False))
        self.assertTrue(changed)
        self.assertIn((61, 1), stopped)

    def test_ep_null_stock_reactivates_with_next_episode(self):
        stopped = {(61, 1): {'ep': None, 'at': 1}}
        self.assertTrue(M._reactivate_stopped(SUB, stopped, detail()))
        self.assertEqual({}, stopped)

    def test_ep_null_ended_not_reactivated(self):
        stopped = {(61, 1): {'ep': None, 'at': 1}}
        self.assertFalse(M._reactivate_stopped(
            SUB, stopped, detail(status='Ended', nxt=False)))
        self.assertIn((61, 1), stopped)


if __name__ == '__main__':
    unittest.main()
