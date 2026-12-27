"""守门 v0.3.14 第二轮复查 A/B/C+路径兼容回归测试。

附录 A（跨季纯数字文件名）/B（无季号集与无集号主片混放）/
C（本地季目录与文件名季号冲突）先在此复现跑红，修复后转绿。
真实场景：用户监控影视媒体库，分享库已集齐不再生成、未集齐补集；
本文件只验「分享确认后联动清理本地普通 STRM」这一段不误删，
及完整覆盖时正常清理的正向路径不被误拦。
运行：python3 -m unittest discover -s ttd-share-gate/tests -v
不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import plugin
from test_share_gate_r1_r2_r4_r8 import RBase


class RecheckABCBase(RBase):
    NAME = "测试剧 {tmdb-5}"

    def seed_files(self, local, share, info, stage="submitted"):
        for root, files, route in (
            (self.local_root, local, "play115"),
            (self.share_root, share, "play115share"),
        ):
            for i, f in enumerate(files):
                p = root / self.NAME / f
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("http://x/%s/%d" % (route, i + 1), encoding="utf-8")
        self.seed_released(self.NAME, info, stage=stage)

    def unconfirmed_details(self):
        return [r["detail"] for r in self.ledger().get("records", [])
                if r.get("action") == "分享未确认"]

    def check_keep(self, local, share, info, reason_part):
        self.seed_files(local, share, info)
        self.run_gate()
        missing = [f for f in local
                   if not (self.local_root / self.NAME / f).is_file()]
        self.assertEqual(missing, [], "本地普通STRM被误删")
        led = self.ledger()
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertNotEqual(led["released"]["999"].get("stage"), "cleaned")
        details = self.unconfirmed_details()
        self.assertTrue(any(reason_part in d for d in details),
                        "未记录无法确认原因（期望含 %r）：%s" % (reason_part, details))

    def check_clean(self, local, share, info):
        self.seed_files(local, share, info)
        self.run_gate()
        self.assertFalse((self.local_root / self.NAME).exists(),
                         "完整覆盖应正常清理本地普通STRM")
        for f in share:
            self.assertTrue((self.share_root / self.NAME / f).is_file(),
                            "分享库永不碰")
        self.assertEqual(self.ledger()["released"]["999"].get("stage"), "cleaned")


class TestA_NumericEpisodeInSeasonDir(RecheckABCBase):
    """A：明确季目录内纯数字文件名是集号（Season 2/01.strm = S02E01）。"""

    def test_a_cross_season_numeric_keeps_local(self):  # 附录 A 原样
        self.check_keep(["Season 2/01.strm"], ["Season 1/01.strm"], {},
                        "S02E01")

    def test_a_same_season_numeric_full_coverage_cleans(self):
        self.check_clean(["Season 2/01.strm", "Season 2/02.strm"],
                         ["Season 2/01.strm", "Season 2/02.strm"], {})

    def test_a_numeric_local_vs_sxxexx_share_same_ep_cleans(self):
        # 两侧命名不同但季集相同：本地纯数字、分享 S02E01，算覆盖
        self.check_clean(["Season 2/01.strm"], ["Show.S02E01.strm"],
                         {"type": "剧集", "tmdb_id": "5", "eps": [[2, 1]]})

    def test_a_unrecognized_main_in_season_dir_blocks_cleanup(self):
        # 季内主文件认不出集号：阻止自动清理，不退回电影计数
        # （两侧同名同数，旧逻辑按电影计数会误删）
        self.check_keep(["Season 2/Show.strm"], ["Season 2/Show.strm"], {},
                        "无法识别")

    def test_a_year_in_season_dir_not_episode_blocks(self):
        # 季目录内 2024 不是集号（年份不误判），且属无法识别主文件
        self.check_keep(["Season 2/2024.strm"], ["Season 1/2024.strm"], {},
                        "无法识别")

    def test_a_movie_year_name_not_episode_cleans(self):
        # 普通电影名年份不误判集号：无季目录时仍按电影覆盖清理
        self.check_clean(["Movie.2024.strm"], ["Movie.2024.strm"],
                         {"type": "电影", "tmdb_id": "5", "eps": []})

    def test_a_pure_year_movie_name_cleans(self):
        self.check_clean(["2024.strm"], ["2024.strm"],
                         {"type": "电影", "tmdb_id": "5", "eps": []})


class TestB_MixedUnknownAndMovie(RecheckABCBase):
    """B：先核对所有主文件再成功；混放无法归属主文件保留整目录。"""

    def test_b_unknown_ep_plus_movie_keeps_both(self):  # 附录 B 原样
        self.check_keep(["E01.strm", "另一部电影.strm"],
                        ["Show.S01E01.strm"], {}, "无集号主")

    def test_b_unknown_ep_plus_movie_both_covered_cleans(self):
        # 分享侧集号与无集号主片都覆盖时正常清理，不误拦
        self.check_clean(["E01.strm", "另一部电影.strm"],
                         ["Show.S01E01.strm", "另一部电影.strm"], {})

    def test_b_known_ep_plus_movie_share_ep_only_keeps(self):
        self.check_keep(["Show.S01E01.strm", "另一部电影.strm"],
                        ["Show.S01E01.strm"],
                        {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]},
                        "无集号主")

    def test_b_unknown_ep_alone_unique_season_cleans(self):
        # 只有无季号集、分享侧唯一对应时原有正向路径保留
        self.check_clean(["E01.strm"], ["Show.S01E01.strm"], {})


class TestC_LocalSeasonConflict(RecheckABCBase):
    """C：本地/分享共用解析，季目录与文件名季号冲突停清理记原因。"""

    def test_c_local_conflict_keeps(self):  # 附录 C 原样
        self.check_keep(["Season 2/Show.S01E01.strm"], ["Show.S01E01.strm"],
                        {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]},
                        "冲突")

    def test_c_local_conflict_legacy_ledger_keeps(self):
        self.check_keep(["Season 2/Show.S01E01.strm"], ["Show.S02E01.strm"],
                        {}, "冲突")

    def test_c_share_conflict_not_counted_keeps(self):
        # 分享侧冲突文件不计覆盖（与本地同一解析口径）
        self.check_keep(["Show.S01E01.strm"], ["Season 2/Show.S01E01.strm"],
                        {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]},
                        "冲突")


class TestPathSeparators(RecheckABCBase):
    """season_of_path 双分隔符：Windows 反斜杠与正斜杠同等识别。"""

    def test_season_of_path_both_separators(self):
        self.assertEqual(plugin.season_of_path("Season 2/01.strm"), 2)
        self.assertEqual(plugin.season_of_path(r"Season 2\01.strm"), 2)
        self.assertEqual(
            plugin.season_of_path(r"剧集\Season 1\Show.S01E01.strm"), 1)
        self.assertEqual(plugin.season_of_path(r"Specials\OVA.strm"), 0)
        self.assertEqual(plugin.season_of_path("第2季/01.strm"), 2)
        self.assertEqual(plugin.season_of_path(r"第2季\01.strm"), 2)
        self.assertIsNone(plugin.season_of_path(r"Movie.2024.strm"))


class TestReconcileSharesConfirm(RecheckABCBase):
    """中断对账（pending_moves）与正式清理共用确认函数：B/C 同样不确认。"""

    def seed_pending(self, local, share, info):
        for root, files, route in (
            (self.local_root, local, "play115"),
            (self.share_root, share, "play115share"),
        ):
            for i, f in enumerate(files):
                p = root / self.NAME / f
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("http://x/%s/%d" % (route, i + 1), encoding="utf-8")
        self.seed_ledger({"pending_moves": {"999": {
            "name": self.NAME, "path": self.NAME, "info": info}}})

    def test_pending_mixed_b_keeps_intent_and_local(self):
        self.seed_pending(["E01.strm", "另一部电影.strm"],
                          ["Show.S01E01.strm"], {})
        self.run_gate()
        led = self.ledger()
        self.assertIn("999", led.get("pending_moves", {}))
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertTrue((self.local_root / self.NAME / "另一部电影.strm").is_file())
        details = self.unconfirmed_details()
        self.assertTrue(any("无集号主" in d for d in details), details)

    def test_pending_numeric_same_season_confirmed(self):
        self.seed_pending(["Season 2/01.strm"], ["Season 2/01.strm"],
                          {"type": "剧集", "tmdb_id": "5", "eps": [[2, 1]]})
        self.run_gate()
        led = self.ledger()
        self.assertNotIn("999", led.get("pending_moves", {}))
        # 对账确认后同轮正式清理走同一确认：完整覆盖正常清本地
        self.assertFalse((self.local_root / self.NAME).exists())
        self.assertEqual(led["released"]["999"].get("stage"), "cleaned")


if __name__ == "__main__":
    unittest.main()
