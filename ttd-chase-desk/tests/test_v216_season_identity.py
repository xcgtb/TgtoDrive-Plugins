"""v2.1.6：季号乱标归一化 + 四路同名串剧身份校验 + 存量自愈。

回归：①TMDB 1季 S03E110->S01E110 ②TMDB 2季 S02E05 不归一
③TMDB 1季121集 S03E10 疑似真新季跳过 ④TMDB 读不到原样
⑤同名 TMDB 不同拒 ⑥存量 S03 桶合并 S01 不丢（合并前备份）
⑦跨季包 S01全+S02E07 不受影响。另覆盖年份/动画真人冲突、
字段缺失不误杀、库存扫描记账同口径归一。
"""
import importlib.util
import json
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "chase_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

SUB = {"id": 1, "title": "某剧", "media_type": "tv",
       "tmdb_id": 12345, "enabled": True,
       "metadata": {"year": "2020"},
       "rules": [{"target_provider": "115"}]}


def detail(total, counts):
    return {"status": "Returning Series",
            "number_of_seasons": total,
            "number_of_episodes": sum(counts.values()),
            "seasons": [{"season_number": k, "episode_count": v}
                        for k, v in counts.items()]}


def info(season, end, title=""):
    return M._row_episode({"title": title, "season": season,
                           "episode_end": end})


class SeasonNormalize(unittest.TestCase):
    def test_s03e110_to_s01e110(self):
        out = M._normalize_season_info(
            info(3, 110, "某剧 S03E110"), detail(1, {1: 100}))
        self.assertEqual(out["season"], 1)
        self.assertEqual(out["end"], 110)
        self.assertEqual(
            [(s["season"], s["end"]) for s in out["segments"]],
            [(1, 110)])
        # 文案/分类用归一季号，不被标题 S03 带偏
        self.assertEqual(
            M._range_text(out, "某剧 S03E110"), "S01E110")

    def test_true_second_season_kept(self):
        out = M._normalize_season_info(
            info(2, 5, "某剧 S02E05"), detail(2, {1: 10, 2: 12}))
        self.assertEqual(out["season"], 2)
        self.assertEqual(out["end"], 5)
        self.assertNotIn("season_normalized", out)

    def test_small_episode_suspected_new_season_skipped(self):
        out = M._normalize_season_info(
            info(3, 10, "某剧 S03E10"), detail(1, {1: 121}))
        self.assertEqual(out["season"], 3)
        self.assertEqual(out["end"], 10)
        self.assertNotIn("season_normalized", out)

    def test_tmdb_unreadable_kept(self):
        out = M._normalize_season_info(info(3, 110), {})
        self.assertEqual(out["season"], 3)
        with tempfile.TemporaryDirectory() as td:
            def boom(path):
                raise RuntimeError("down")
            out = M._normalize_candidate(
                {"data_dir": td}, dict(SUB), info(3, 110), boom, {})
        self.assertEqual(out["season"], 3)

    def test_cross_season_pack_kept(self):
        pack = M._row_episode(
            {"title": "某剧 S01全 S02更新到E07",
             "season": 1, "episode_end": 7})
        out = M._normalize_season_info(
            pack, detail(2, {1: 10, 2: 12}))
        self.assertEqual(
            [s["season"] for s in out["segments"]], [1, 2])
        self.assertEqual(out["season"], 2)
        self.assertEqual(out["end"], 7)
        self.assertNotIn("season_normalized", out)

    def test_complete_unknown_normalized(self):
        raw = {"season": 3, "start": 1,
               "end": M.COMPLETE_UNKNOWN_EP, "is_complete": True,
               "segments": []}
        out = M._normalize_season_info(raw, detail(1, {1: 100}))
        self.assertEqual(out["season"], 1)
        self.assertTrue(M._is_complete_unknown(out))


class Identity(unittest.TestCase):
    def test_same_title_different_tmdb_rejected(self):
        row = {"title": "某剧 S01E01", "tmdb_id": 999}
        self.assertEqual(M._identity_ok(SUB, row),
                         (False, "TMDB不符"))
        self.assertEqual(
            M._identity_ok(SUB, row, require_title=True),
            (False, "TMDB不符"))
        # 本体候选外层带 TMDB 也拦
        self.assertFalse(M._identity_ok(
            SUB, {"title": "某剧"}, {"tmdb_id": 999})[0])

    def test_year_conflict_and_missing_fields(self):
        self.assertEqual(
            M._identity_ok(SUB, {"title": "某剧", "year": "2024"}),
            (False, "年份不符"))
        # 字段缺失不误杀（非聚影只拦明确冲突）
        self.assertTrue(M._identity_ok(SUB, {"title": "别名写法"})[0])
        self.assertTrue(M._identity_ok(
            SUB, {"title": "某剧", "year": "2021"})[0])
        # TMDB 精确命中免年份/剧名校验
        self.assertTrue(M._identity_ok(
            SUB, {"title": "某剧", "tmdb_id": 12345,
                  "year": "2024"})[0])

    def test_animation_live_action_conflict(self):
        anime = dict(SUB, metadata={"year": "2020",
                                    "genres": ["动画"]})
        self.assertEqual(
            M._identity_ok(anime, {"title": "某剧 真人版 S01E01"}),
            (False, "动画/真人版不符"))
        self.assertEqual(
            M._identity_ok(anime, {"title": "某剧 S01E01",
                                   "category": "电视剧"}),
            (False, "动画/真人版不符"))
        self.assertTrue(
            M._identity_ok(anime, {"title": "某剧 S01E01"})[0])
        live = dict(SUB, metadata={"year": "2020",
                                   "genres": ["剧情"]})
        self.assertEqual(
            M._identity_ok(live, {"title": "某剧 动画版 S01E01"}),
            (False, "动画/真人版不符"))
        self.assertTrue(
            M._identity_ok(live, {"title": "某剧 S01E01"})[0])
        # 订阅动画属性不明时不凭候选标记误杀
        self.assertTrue(M._identity_ok(
            SUB, {"title": "某剧 真人版 S01E01"})[0])


class HealAndInventory(unittest.TestCase):
    def test_heal_merges_s03_bucket_with_backup(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            progress = {(1, "115", 1): 100, (1, "115", 3): 110}
            episodes = {
                (1, "115", 1): {"eps": set(range(1, 101)),
                                "floor": 0, "baseline": True,
                                "pending": {}},
                (1, "115", 3): {"eps": {110}, "floor": 109,
                                "baseline": False,
                                "pending": {110: 123.0}}}
            complete = {(1, "115", 3): 110}
            quality = {
                (1, "115", 1): {"episode": 100, "res": 1080,
                                "tag": 0, "size": 10, "rank": [],
                                "eps": {"100": {"res": 1080}}},
                (1, "115", 3): {"episode": 110, "res": 2160,
                                "tag": 0, "size": 20, "rank": [],
                                "eps": {"110": {"res": 2160}}}}
            stopped = {(1, 3): {"ep": 110, "at": 100}}
            M._save_progress(ctx, progress)
            M._save_episodes(ctx, episodes)

            def fetch(path):
                return {"data": detail(1, {1: 100})}

            notes = M._heal_season_buckets(
                ctx, {1: dict(SUB)}, progress, episodes, complete,
                quality, stopped, fetch, {})
            self.assertEqual(progress, {(1, "115", 1): 110})
            merged = episodes[(1, "115", 1)]
            self.assertEqual(merged["eps"],
                             set(range(1, 101)) | {110})
            self.assertEqual(merged["pending"], {110: 123.0})
            self.assertTrue(merged["baseline"])
            self.assertEqual(complete, {(1, "115", 1): 110})
            self.assertEqual(quality[(1, "115", 1)]["res"], 2160)
            self.assertEqual(
                set(quality[(1, "115", 1)]["eps"]), {"100", "110"})
            self.assertEqual(stopped, {(1, 1): {"ep": 110,
                                                "at": 100}})
            self.assertTrue(any("已自愈" in n for n in notes))
            backups = list(Path(td).glob("season_heal_backup_*"))
            self.assertEqual(len(backups), 1)
            saved = json.loads(
                (backups[0] / "chase_progress.json").read_text())
            self.assertIn("1|115|3", saved)
            # 落盘账本已是合并后口径
            self.assertEqual(M._load_progress(ctx),
                             {(1, "115", 1): 110})

    def test_ledger_identity_only_prompts(self):
        ok, note = M._ledger_identity(
            SUB, {"tmdb_id": 999, "subscription_title": "别的剧"})
        self.assertFalse(ok)
        self.assertIn("疑似串剧账", note)
        ok, note = M._ledger_identity(
            SUB, {"subscription_title": "别的剧"})
        self.assertTrue(ok)  # 只提示不自动删账
        self.assertIn("疑似串剧账", note)
        self.assertEqual(
            M._ledger_identity(SUB, {"subscription_title": "某剧"}),
            (True, ""))

    def test_inventory_season_normalized(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            cached = {"tv:12345": {
                "at": int(time.time()),
                "detail": {**detail(1, {1: 100}),
                           "next_episode": None, "upcoming": [],
                           "last_episode": None,
                           "season_final_episode": {
                               "season": 1, "episode": 100}}}}
            (Path(td) / "chase_tmdb.json").write_text(
                json.dumps(cached))
            original = M._inventory_eps
            M._inventory_eps = lambda *a, **k: {
                (12345, "115"): {1: {1, 2}, 3: {110}}}
            try:
                have, episodes, progress, landed = {}, {}, {}, {}
                M._merge_inventory(ctx, [dict(SUB)], have, episodes,
                                   progress=progress, params={},
                                   landed=landed)
            finally:
                M._inventory_eps = original
            self.assertEqual(have, {(1, "115", 1): 110})
            self.assertEqual(progress, {(1, "115", 1): 110})
            self.assertEqual(landed[(1, "115", 1)], {1, 2, 110})
            self.assertNotIn((1, "115", 3), episodes)


if __name__ == "__main__":
    unittest.main()
