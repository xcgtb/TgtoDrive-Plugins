import datetime, json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

TODAY = datetime.date.fromisoformat(M._today_cst())  # 与插件CST口径一致，UTC运行器午夜边界不 flake
def dstr(off): return (TODAY + datetime.timedelta(days=off)).isoformat()

# 《广州风云》实况：TMDB E31/E32=今天、E33/E34=明天、E35/E36=后天
UPCOMING = [
    {'air_date': dstr(0), 'season': 1, 'episode': 31},
    {'air_date': dstr(0), 'season': 1, 'episode': 32},
    {'air_date': dstr(1), 'season': 1, 'episode': 33},
    {'air_date': dstr(1), 'season': 1, 'episode': 34},
    {'air_date': dstr(2), 'season': 1, 'episode': 35},
    {'air_date': dstr(2), 'season': 1, 'episode': 36},
]

class PickNext(unittest.TestCase):
    def test_have33_tmdb_lag_hides(self):
        # E33 已入库但 TMDB 写明天播：排期滞后，不显示误导日期
        have = {1: set(range(1, 31)) | {33}}
        self.assertIsNone(M._pick_next_episode(UPCOMING, have, dstr(0)))

    def test_have32_shows_same_day_pair(self):
        # 已入库到32、排期可信：下次 E33-E34 同日合并
        have = {1: set(range(1, 33))}
        out = M._pick_next_episode(UPCOMING, have, dstr(0))
        self.assertEqual(out, {'air_date': dstr(1), 'season': 1,
                               'episode': 33, 'episode_end': 34})

    def test_have30_shows_today_pair_not_single(self):
        have = {1: set(range(1, 31))}
        out = M._pick_next_episode(UPCOMING, have, dstr(0))
        self.assertEqual((out['episode'], out['episode_end']), (31, 32))

    def test_gap_episode_not_next(self):
        # 缺口31（今天播、未入库）且33已入库：排期滞后隐藏，
        # 不把缺口当下次更新
        have = {1: set(range(1, 31)) | {32, 33}}
        self.assertIsNone(M._pick_next_episode(UPCOMING, have, dstr(0)))

    def test_no_upcoming_none(self):
        self.assertIsNone(M._pick_next_episode([], {1: {1}}, dstr(0)))
        self.assertIsNone(M._pick_next_episode(
            [{'air_date': dstr(-1), 'season': 1, 'episode': 9}],
            {1: set()}, dstr(0)))

    def test_progress_change_immediate(self):
        # 同一份 upcoming，进度涨了判定立刻变（无下次更新缓存）
        self.assertEqual(M._pick_next_episode(
            UPCOMING, {1: set(range(1, 31))}, dstr(0))['episode'], 31)
        self.assertEqual(M._pick_next_episode(
            UPCOMING, {1: set(range(1, 33))}, dstr(0))['episode'], 33)


def _make_inventory(td):
    base = Path(td) / '115网盘'
    title = (base / '影视媒体库' / '剧集' / '国产剧集'
             / '广州风云 (2026) {tmdb-233970}' / 'Season 1')
    title.mkdir(parents=True)
    for ep in list(range(1, 31)) + [33]:
        (title / ('广州风云.2026.S01E%02d.strm' % ep)).write_text('x')
    share = (base / '分享影视库' / '剧集' / '国产剧集'
             / '别的剧 (2026) {tmdb-999}' / 'Season 1')
    share.mkdir(parents=True)
    (share / '别的剧.S01E05.strm').write_text('x')
    return td

SUB = {'id': 26, 'title': '广州风云', 'tmdb_id': 233970,
       'media_type': 'tv',
       'rules': [{'target_provider': '115'}]}

class Inventory(unittest.TestCase):
    def test_scan_share_and_disk(self):
        with tempfile.TemporaryDirectory() as td:
            _make_inventory(td)
            inv = M._inventory_eps(
                [SUB, {'id': 9, 'tmdb_id': 999, 'media_type': 'tv',
                       'rules': [{'target_provider': '115'}]}],
                bases=[td])
            self.assertEqual(inv[(233970, '115')][1],
                             set(range(1, 31)) | {33})
            self.assertEqual(inv[(999, '115')][1], {5})

    def test_movie_sub_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            _make_inventory(td)
            inv = M._inventory_eps(
                [{'id': 1, 'tmdb_id': 233970, 'media_type': 'movie'}],
                bases=[td])
            self.assertEqual(inv, {})

    def test_reconcile_false_claimed_pack(self):
        # 实况复现：账本记31-36（季未知桶进度36）、S1集数含33，
        # 库存只有1-30+33。合并后31/32撤销记账挂缺口，
        # 进度显示33，34-36保留记账（未播/整理中不误杀）。
        with tempfile.TemporaryDirectory() as td:
            _make_inventory(td)
            ctx = {'data_dir': td}
            have = {(26, '115', 1): 30, (26, '115', None): 36}
            episodes = {
                (26, '115', 1): {'eps': set(range(19, 31)) | {33},
                                 'floor': 28, 'baseline': False},
                (26, '115', None): {
                    'eps': {15, 25, 26, 27, 28, 30, 31, 32, 33, 34, 35, 36},
                    'floor': 28, 'baseline': False},
            }
            progress = dict(have)
            with mock.patch.object(M, '_STRM_BASES', (td,)):
                M._merge_inventory(ctx, [SUB], have, episodes,
                                   progress=progress)
            self.assertEqual(have[(26, '115', 1)], 33)
            self.assertEqual(progress[(26, '115', 1)], 33)
            eff, _floor, _base = M._effective_episodes(
                episodes, 26, '115', 1)
            self.assertNotIn(31, eff)
            self.assertNotIn(32, eff)
            self.assertIn(33, eff)
            self.assertIn(34, eff)  # 高于库存最新集，保留记账
            gaps = M._gap_eps(episodes, 26, '115', 1,
                              M._effective_have(have, 26, '115', 1))
            self.assertTrue({31, 32} <= gaps)
            # 候选覆盖31/32必须判 gap 优先补，不静默漏
            info = {'season': 1, 'start': 31, 'end': 32,
                    'is_complete': False, 'siblings': []}
            kind, _eps, _g = M._classify_episode(
                info, '广州风云 第31-32集', episodes, 26, '115',
                M._effective_have(have, 26, '115', 1),
                None, None, False)
            self.assertEqual(kind, 'gap')

    def test_no_inventory_no_reconcile(self):
        # 库存扫不到片目（布局不同）不撤销账本，防误杀
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            have = {(26, '115', None): 36}
            episodes = {(26, '115', None): {
                'eps': {31, 32, 33}, 'floor': 30, 'baseline': False}}
            with mock.patch.object(M, '_STRM_BASES', (td,)):
                M._merge_inventory(ctx, [SUB], have, episodes)
            self.assertEqual(episodes[(26, '115', None)]['eps'],
                             {31, 32, 33})


class CacheInvalidation(unittest.TestCase):
    def test_old_cache_without_upcoming_refetched(self):
        with tempfile.TemporaryDirectory() as td:
            cache = {'tv:233970': {'at': 9999999999, 'detail': {
                'status': 'Returning Series', 'direct': True,
                'next_episode': {'air_date': dstr(0), 'season': 1,
                                 'episode': 31},
                'seasons': [{'season_number': 1,
                             'episode_count': 36}]}}}
            Path(td, 'chase_tmdb.json').write_text(json.dumps(cache))
            direct = {'status': 'Returning Series',
                      'number_of_seasons': 1, 'number_of_episodes': 36,
                      'next_episode': UPCOMING[0], 'upcoming': UPCOMING,
                      'seasons': [{'season_number': 1,
                                   'episode_count': 36}],
                      'direct': True}
            host = {'data': {'status': 'Returning Series',
                             'number_of_seasons': 1,
                             'number_of_episodes': 36}}
            with mock.patch.object(M, '_tmdb_direct',
                                   return_value=direct):
                out = M._tmdb_detail(
                    {'data_dir': td},
                    {'tmdb_id': 233970, 'media_type': 'tv'},
                    lambda p: host)
            self.assertEqual(len(out['upcoming']), 6)

    def test_direct_always_season_table(self):
        # next 未过期也要查季集表拿 upcoming 全表
        detail = {'status': 'Returning Series', 'number_of_seasons': 1,
                  'number_of_episodes': 36,
                  'next_episode_to_air': {'air_date': dstr(0),
                      'season_number': 1, 'episode_number': 31},
                  'last_episode_to_air': {'season_number': 1},
                  'seasons': [{'season_number': 1, 'episode_count': 36}]}
        season = {'episodes': [
            {'air_date': e['air_date'], 'season_number': 1,
             'episode_number': e['episode']} for e in UPCOMING]}
        def fake_urlopen(req, timeout=0):
            body = season if '/season/' in req.full_url else detail
            class R:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self): return json.dumps(body).encode()
            return R()
        with mock.patch.object(
                M, '_host_env',
                side_effect=lambda k: 'k' if 'KEY' in k else ''), \
             mock.patch('urllib.request.urlopen', fake_urlopen):
            out = M._tmdb_direct(233970)
        self.assertEqual([e['episode'] for e in out['upcoming']],
                         [31, 32, 33, 34, 35, 36])


if __name__ == '__main__':
    unittest.main()
