import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

SUB = {'id': 26, 'title': '广州风云', 'tmdb_id': 1, 'media_type': 'tv',
       'rules': [{'target_provider': '115'}]}
EPS = {(26, '115', 1): {'eps': set(range(1, 37))}}


def detail(air, **kw):
    d = {'status': 'Returning Series', 'number_of_seasons': 1,
         'number_of_episodes': 36,
         'seasons': [{'season_number': 1, 'episode_count': 36}],
         'last_episode': {'air_date': air, 'season': 1, 'episode': 36}}
    d.update(kw)
    return d


class Finish24h(unittest.TestCase):
    def test_23h_not_stop_pending(self):
        d = detail('2026-12-30T03:00:00')
        self.assertEqual(M._tmdb_stops(
            SUB, EPS, d, today='2026-12-31T02:00:00'), [])
        self.assertTrue(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31T02:00:00'))

    def test_25h_stop(self):
        d = detail('2026-12-30T01:00:00')
        stops = M._tmdb_stops(SUB, EPS, d, today='2026-12-31T02:00:00')
        self.assertIn((None, 36), stops)
        self.assertFalse(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31T02:00:00'))

    def test_date_only_conservative(self):
        # 只给日期：次日不能保证过24小时不停，隔两日保证过24小时停
        d = detail('2026-12-30')
        self.assertEqual(M._tmdb_stops(
            SUB, EPS, d, today='2026-12-31'), [])
        self.assertIn((None, 36), M._tmdb_stops(
            SUB, EPS, d, today='2027-01-01'))

    def test_total_grows_reactivates(self):
        stopped = {(26, None): {'ep': 36}, (26, 1): {'ep': 36}}
        d = detail('2026-12-20', number_of_episodes=37,
                   seasons=[{'season_number': 1, 'episode_count': 37}])
        self.assertTrue(M._reactivate_stopped(SUB, stopped, d))
        self.assertEqual(stopped, {})


if __name__ == '__main__':
    unittest.main()
