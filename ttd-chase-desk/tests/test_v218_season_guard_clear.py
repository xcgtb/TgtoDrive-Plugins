"""v2.1.8：长篇国漫绝对集数归一 + 卡片显示归一 + 清除记录。

回归：TMDB 1季150集 S03E110(start81)/S06E288 归一；
TMDB 1季121集 S03E10(start1) 仍疑似真新季跳过；
错桶+正确 strm+取消重加+立即检查显示 S01 无假缺口不重建；
列表未检查显示归一；清除后账本空库存重建；删订阅无孤儿。
"""
import importlib.util
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "chase_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

SUB = {"id": 1, "title": "沧元图", "media_type": "tv",
       "tmdb_id": 12345, "enabled": True,
       "metadata": {"year": "2023"},
       "rules": [{"target_provider": "115"}]}


def detail(total, counts):
    return {"status": "Returning Series",
            "number_of_seasons": total,
            "number_of_episodes": sum(counts.values()),
            "seasons": [{"season_number": k, "episode_count": v}
                        for k, v in counts.items()]}


class Guard(unittest.TestCase):
    def test_absolute_episodes_normalized(self):
        # 分段包 start81、单集 start=end=110、S06E288 都归一
        for title in ("沧元图 S03E81-E110", "沧元图 S03E110",
                      "完美世界 S06E288"):
            info = M._row_episode({"title": title})
            out = M._normalize_season_info(
                info, detail(1, {1: 150}))
            self.assertEqual(out["season"], 1, title)
            self.assertEqual(out["end"], info["end"], title)

    def test_restart_small_episode_still_skipped(self):
        info = M._row_episode({"title": "某剧 S03E01-E10"})
        out = M._normalize_season_info(info, detail(1, {1: 121}))
        self.assertEqual(out["season"], 3)
        info = M._row_episode({"title": "某剧 S03E10"})
        out = M._normalize_season_info(info, detail(1, {1: 121}))
        self.assertEqual(out["season"], 3)

    def test_inventory_absolute_normalized(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            cached = {"tv:12345": {
                "at": int(time.time()),
                "detail": {**detail(1, {1: 150}),
                           "next_episode": None, "upcoming": [],
                           "last_episode": None,
                           "season_final_episode": {
                               "season": 1, "episode": 150}}}}
            (Path(td) / "chase_tmdb.json").write_text(
                json.dumps(cached))
            original = M._inventory_eps
            M._inventory_eps = lambda *a, **k: {
                (12345, "115"): {3: set(range(81, 111))}}
            try:
                have, episodes = {}, {}
                M._merge_inventory(ctx, [dict(SUB)], have,
                                   episodes, params={})
            finally:
                M._inventory_eps = original
            self.assertEqual(have, {(1, "115", 1): 110})
            self.assertNotIn((1, "115", 3), episodes)


class DisplayAndReadd(unittest.TestCase):
    def test_display_maps_over_season_without_check(self):
        progress = {(1, "115", 1): 80, (1, "115", 3): 110}
        episodes = {
            (1, "115", 1): {"eps": set(range(1, 81)), "floor": 0,
                            "baseline": True, "pending": {}},
            (1, "115", 3): {"eps": set(range(81, 111)),
                            "floor": 80, "baseline": False,
                            "pending": {}}}
        complete = {(1, "115", 3): 110}
        stopped = {(1, 3): {"ep": 110, "at": 1}}

        def fetch(path):
            return {"data": detail(1, {1: 150})}

        with tempfile.TemporaryDirectory() as td:
            M._display_map_over_season(
                {"data_dir": td}, {1: dict(SUB)}, progress,
                episodes, complete, stopped, fetch, {})
        self.assertEqual(progress, {(1, "115", 1): 110})
        self.assertEqual(episodes[(1, "115", 1)]["eps"],
                         set(range(1, 111)))
        self.assertEqual(complete, {(1, "115", 1): 110})
        self.assertEqual(stopped, {(1, 1): {"ep": 110, "at": 1}})

    def test_cancel_readd_no_wrong_bucket_rebuild(self):
        # 取消清孤儿账 -> 重加新 id -> 候选归一 S01，
        # 正确 strm 库存 S01，不重建 S03 桶、无假缺口
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            M._save_progress(ctx, {(1, "115", 3): 110})
            M._save_episodes(ctx, {(1, "115", 3): {
                "eps": {110}, "floor": 109, "baseline": False,
                "pending": {}}})
            self.assertGreater(M._clear_sub_records(ctx, 1), 0)
            self.assertEqual(M._load_progress(ctx), {})
            self.assertEqual(M._load_episodes(ctx), {})

            def fetch(path):
                return {"data": detail(1, {1: 150})}

            new_sub = dict(SUB, id=2)
            info = M._normalize_candidate(
                ctx, new_sub,
                M._row_episode({"title": "沧元图 S03E110"}),
                fetch, {})
            self.assertEqual(info["season"], 1)
            self.assertEqual(info["end"], 110)


class ClearRecords(unittest.TestCase):
    def _seed(self, td):
        ctx = {"data_dir": td}
        M._save_progress(ctx, {(1, "115", 3): 110,
                               (2, "115", 1): 5})
        M._save_episodes(ctx, {
            (1, "115", 3): {"eps": {110}, "floor": 0,
                            "baseline": False, "pending": {}},
            (2, "115", 1): {"eps": {5}, "floor": 0,
                            "baseline": False, "pending": {}}})
        M._save_complete(ctx, {(1, "115", 3): 110,
                               (2, "115", 1): 5})
        M._save_quality(ctx, {(1, "115", 3): {"episode": 110},
                              (2, "115", 1): {"episode": 5}})
        M._save_stopped(ctx, {(1, 3): {"ep": 110},
                              (2, 1): {"ep": 5}})
        for name in ("hdhaven_ledger.json", "pansou_ledger.json",
                     "juying_ledger.json"):
            (Path(td) / name).write_text(json.dumps({
                "a": {"subscription_id": 1, "transferred": True},
                "b": {"subscription_id": 2, "transferred": True}}))
        (Path(td) / "transfer_checks.json").write_text(json.dumps({
            "a": {"sid": 1}, "b": {"sid": 2}}))
        return ctx

    def test_clear_only_this_sub_with_backup(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._seed(td)
            removed = M._clear_sub_records(ctx, 1)
            self.assertEqual(removed, 8)
            self.assertEqual(M._load_progress(ctx),
                             {(2, "115", 1): 5})
            self.assertEqual(set(M._load_episodes(ctx)),
                             {(2, "115", 1)})
            self.assertEqual(set(M._load_complete(ctx)),
                             {(2, "115", 1)})
            self.assertEqual(set(M._load_quality(ctx)),
                             {(2, "115", 1)})
            self.assertEqual(set(M._load_stopped(ctx)), {(2, 1)})
            for name in ("hdhaven_ledger.json",
                         "pansou_ledger.json",
                         "juying_ledger.json"):
                doc = json.loads((Path(td) / name).read_text())
                self.assertEqual(set(doc), {"b"}, name)
            checks = json.loads((Path(td) / "transfer_checks.json").read_text())
            self.assertEqual(set(checks), {"a", "b"})
            backups = list(Path(td).glob(
                "clear_records_backup_*"))
            self.assertEqual(len(backups), 1)
            saved = json.loads(
                (backups[0] / "chase_progress.json").read_text())
            self.assertIn("1|115|3", saved)

    def test_delete_sub_clears_orphans(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._seed(td)
            with patch.object(M, "_get_sub",
                              side_effect=[dict(SUB), None]), \
                    patch.object(M, "_page_req") as req:
                out = M.handle_page_action(
                    "delete_sub", {"id": 1}, ctx)
            req.assert_called_once()
            self.assertEqual(out["message"], "已取消订阅")
            self.assertEqual(M._load_progress(ctx),
                             {(2, "115", 1): 5})
            doc = json.loads(
                (Path(td) / "hdhaven_ledger.json").read_text())
            self.assertEqual(set(doc), {"b"})

            checks = json.loads((Path(td) / "transfer_checks.json").read_text())
            self.assertEqual(set(checks), {"b"})

    def test_clear_action(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._seed(td)
            with patch.object(M, "_get_sub",
                              return_value=dict(SUB)):
                out = M.handle_page_action(
                    "clear_records", {"id": 1}, ctx)
            self.assertGreater(out["removed"], 0)
            self.assertIn("已清除", out["message"])
            self.assertEqual(M._load_progress(ctx),
                             {(2, "115", 1): 5})

    def test_page_has_clear_button(self):
        page = (ROOT / "page.js").read_text(encoding="utf-8")
        self.assertIn("清除转存记录", page)
        self.assertIn("clear_records", page)
        self.assertIn("confirmClear", page)


if __name__ == "__main__":
    unittest.main()
