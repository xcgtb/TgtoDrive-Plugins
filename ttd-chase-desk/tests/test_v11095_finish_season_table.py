import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

SUB = {'id': 26, 'title': '广州风云', 'tmdb_id': 1, 'media_type': 'tv',
       'interval_minutes': 360,
       'rules': [{'target_provider': '115'}]}
EPS = {(26, '115', 1): {'eps': set(range(1, 37))}}


def lagging(final_air, **kw):
    # TMDB 总集36但 last_episode 滞后停在 E30，季集表末集 E36
    d = {'status': 'Returning Series', 'number_of_seasons': 1,
         'number_of_episodes': 36,
         'seasons': [{'season_number': 1, 'episode_count': 36}],
         'last_episode': {'air_date': '2026-12-29', 'season': 1,
                          'episode': 30},
         'season_final_episode': {'air_date': final_air, 'season': 1,
                                  'episode': 36}}
    d.update(kw)
    return d


class SeasonTableFinish(unittest.TestCase):
    def test_lagging_last_episode_stops_by_season_table(self):
        d = lagging('2026-12-28')
        self.assertIn((None, 36), M._tmdb_stops(
            SUB, EPS, d, today='2026-12-31'))
        self.assertFalse(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31'))

    def test_final_within_24h_pending_not_stop(self):
        d = lagging('2026-12-30')
        self.assertEqual(M._tmdb_stops(SUB, EPS, d, today='2026-12-31'), [])
        self.assertTrue(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31'))

    def test_next_episode_blocks_stop(self):
        d = lagging('2026-12-20', next_episode={
            'air_date': '2027-01-05', 'season': 1, 'episode': 37})
        self.assertEqual(M._tmdb_stops(SUB, EPS, d, today='2026-12-31'), [])
        self.assertFalse(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31'))

    def test_no_season_table_lagging_still_not_stop(self):
        d = lagging('2026-12-20')
        del d['season_final_episode']
        self.assertEqual(M._tmdb_stops(SUB, EPS, d, today='2026-12-31'), [])
        # pending 统一带总集数：集齐未判停要明示待标完结
        self.assertTrue(M._tmdb_pending_finish(
            SUB, EPS, d, today='2026-12-31'))


class NextCheckDisplay(unittest.TestCase):
    def test_own_clock_future(self):
        at, due = M._next_check_display(
            SUB, {'26': 1000000}, now=1000000 + 3600)
        self.assertFalse(due)
        self.assertTrue(at)

    def test_own_clock_overdue_is_due_not_past_time(self):
        at, due = M._next_check_display(
            SUB, {'26': 1000000}, now=1000000 + 7 * 3600)
        self.assertIsNone(at)
        self.assertTrue(due)

    def test_host_time_overdue_is_due(self):
        sub = dict(SUB, next_check_at='2026-12-31T08:11:00+08:00')
        at, due = M._next_check_display(sub, {}, now=1798761600)
        self.assertIsNone(at)
        self.assertTrue(due)


if __name__ == '__main__':
    unittest.main()
