import datetime, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

TODAY = datetime.date.fromisoformat(M._today_cst())
def dstr(off): return (TODAY + datetime.timedelta(days=off)).isoformat()

class NextDirect(unittest.TestCase):
    def test_stale_next_falls_back_to_season_table(self):
        detail = {'status': 'Returning Series', 'number_of_seasons': 1,
                  'number_of_episodes': 36,
                  'next_episode_to_air': {'air_date': dstr(-1),
                      'season_number': 1, 'episode_number': 29},
                  'last_episode_to_air': {'season_number': 1},
                  'seasons': [{'season_number': 1, 'episode_count': 36}]}
        season = {'episodes': [
            {'air_date': dstr(-1), 'season_number': 1, 'episode_number': 30},
            {'air_date': dstr(0), 'season_number': 1, 'episode_number': 32},
            {'air_date': dstr(0), 'season_number': 1, 'episode_number': 31},
            {'air_date': dstr(1), 'season_number': 1, 'episode_number': 33}]}
        calls = []
        def fake_urlopen(req, timeout=0):
            calls.append(req.full_url)
            body = season if '/season/' in req.full_url else detail
            class R:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self): return json.dumps(body).encode()
            return R()
        with mock.patch.object(M, '_host_env',
                               side_effect=lambda k: 'k' if 'KEY' in k else ''), \
             mock.patch('urllib.request.urlopen', fake_urlopen):
            out = M._tmdb_direct(233970)
        self.assertEqual(out['next_episode'],
                         {'air_date': dstr(0), 'season': 1, 'episode': 31})
        self.assertTrue(out['direct'])

    def test_old_cache_without_direct_refetched(self):
        with tempfile.TemporaryDirectory() as td:
            cache = {'tv:1': {'at': 9999999999, 'detail': {
                'status': 'Returning Series', 'next_episode': None,
                'seasons': []}}}
            Path(td, 'chase_tmdb.json').write_text(json.dumps(cache))
            host = {'data': {'status': 'Returning Series',
                             'number_of_seasons': 1,
                             'number_of_episodes': 36}}
            direct = {'status': 'Returning Series', 'number_of_seasons': 1,
                      'number_of_episodes': 36,
                      'next_episode': {'air_date': dstr(0), 'season': 1,
                                       'episode': 31},
                      'seasons': [{'season_number': 1, 'episode_count': 36}],
                      'direct': True}
            with mock.patch.object(M, '_tmdb_direct', return_value=direct):
                out = M._tmdb_detail({'data_dir': td},
                                     {'tmdb_id': 1, 'media_type': 'tv'},
                                     lambda p: host)
            self.assertEqual(out['next_episode']['episode'], 31)

    def test_no_key_no_direct(self):
        with mock.patch.object(M, '_host_env', return_value=''):
            self.assertIsNone(M._tmdb_direct(1))

if __name__ == '__main__':
    unittest.main()
