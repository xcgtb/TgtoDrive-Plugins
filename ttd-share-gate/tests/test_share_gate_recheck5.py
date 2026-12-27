"""守门 v0.3.17 第五轮复查 A/B/C/D 回归测试。

附录 4 项（确认后新增文件/无季号通用产物双作品/区间后残留集号/
异常跨季文件混入集齐目录）先复现跑红，修复后转绿；另补同名替换、
新增字幕、分享产物变化、无季号正向、区间合并与完整性关的同类用例。
运行：python3 -m unittest discover -s ttd-share-gate/tests
不连接真实 TTD/115/Emby。
"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, file_item, plugin
from test_share_gate_recheck_abc import RecheckABCBase


class Review5(RecheckABCBase):
    def verify_keep(self, local):
        led = self.ledger()
        missing = [f for f in local
                   if not (self.local_root / self.NAME / f).is_file()]
        self.assertEqual(missing, [], led["released"]["999"]["stage"])
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertNotEqual(led["released"]["999"].get("stage"), "cleaned")

    def run_with_after_confirm(self, mutate):
        original = plugin.share_confirm_detail

        def confirm(*a, **kw):
            result = original(*a, **kw)
            if result[0]:
                mutate()
            return result

        with patch.object(plugin, "share_confirm_detail",
                          side_effect=confirm):
            self.run_gate()

    # A 附录原样：确认后新增普通 STRM，整目录保留不写 cleaned_local
    def test_new_file_after_confirmation(self):
        ep1, ep2 = "Show.S01E01.strm", "Show.S01E02.strm"
        self.seed_files([ep1], [ep1], {"type": "剧集", "eps": [[1, 1]]})

        def add():
            (self.local_root / self.NAME / ep2).write_text(
                "http://x/play115/2", encoding="utf-8")

        self.run_with_after_confirm(add)
        self.verify_keep([ep2, ep1])

    def test_replaced_file_after_confirmation(self):
        ep1 = "Show.S01E01.strm"
        self.seed_files([ep1], [ep1], {"type": "剧集", "eps": [[1, 1]]})

        def replace():
            p = self.local_root / self.NAME / ep1
            tmp = p.with_suffix(".tmp")
            tmp.write_text("http://x/play115/999", encoding="utf-8")
            os.replace(tmp, p)

        self.run_with_after_confirm(replace)
        self.verify_keep([ep1])
        self.assertIn("999", (self.local_root / self.NAME / ep1)
                      .read_text(encoding="utf-8"))

    def test_new_subtitle_after_confirmation(self):
        ep1 = "Show.S01E01.strm"
        self.seed_files([ep1], [ep1], {"type": "剧集", "eps": [[1, 1]]})

        def add_sub():
            (self.local_root / self.NAME / "Show.S01E01.srt").write_text(
                "字幕", encoding="utf-8")

        self.run_with_after_confirm(add_sub)
        self.verify_keep([ep1, "Show.S01E01.srt"])

    def test_share_product_changed_after_confirmation(self):
        ep1 = "Show.S01E01.strm"
        self.seed_files([ep1], [ep1], {"type": "剧集", "eps": [[1, 1]]})

        def change_share():
            (self.share_root / self.NAME / ep1).write_text(
                "http://x/play115share/changed", encoding="utf-8")

        self.run_with_after_confirm(change_share)
        self.verify_keep([ep1])

    def test_share_product_added_after_confirmation(self):
        ep1 = "Show.S01E01.strm"
        self.seed_files([ep1], [ep1], {"type": "剧集", "eps": [[1, 1]]})

        def add_share():
            (self.share_root / self.NAME / "Show.S01E02.strm").write_text(
                "http://x/play115share/2", encoding="utf-8")

        self.run_with_after_confirm(add_share)
        self.verify_keep([ep1])

    def test_unchanged_after_confirmation_still_cleans(self):
        # 清单未变时正向清理不被误拦，字幕附属随清单一起清
        self.seed_files(["Show.S01E01.strm", "Show.S01E01.srt"],
                        ["Show.S01E01.strm"],
                        {"type": "剧集", "eps": [[1, 1]]})
        self.run_gate()
        self.assertFalse((self.local_root / self.NAME).exists())
        self.assertEqual(self.ledger()["released"]["999"]["stage"],
                         "cleaned")

    # B 附录原样：无季号两部作品只一份通用产物不得双删
    def test_ambiguous_without_season(self):
        local = ["长夜.E01.strm", "远山.E01.strm"]
        self.seed_files(local, ["Season 1/01.strm"], {})
        self.run_gate()
        self.verify_keep(local)

    def test_ambiguous_without_season_share_unknown_generic(self):
        local = ["长夜.E01.strm", "远山.E01.strm"]
        self.seed_files(local, ["E01.strm"], {})
        self.run_gate()
        self.verify_keep(local)

    def test_single_title_without_season_generic_cleans(self):
        # 单作品通用名正向保留
        self.check_clean(["长夜.E01.strm"], ["Season 1/01.strm"], {})

    def test_single_title_combined_without_season_cleans(self):
        # 同一作品合集覆盖多集正向保留
        self.check_clean(["长夜.E01E02.strm"],
                         ["Season 1/01.strm", "Season 1/02.strm"], {})

    def test_two_titles_without_season_named_plus_generic_cleans(self):
        self.check_clean(["长夜.E01.strm", "远山.E01.strm"],
                         ["长夜.S01E01.strm", "Season 1/01.strm"], {})

    # C 附录原样：区间后残留集号不丢弃
    def test_trailing_episode(self):
        local = ["Show.S01E01-E02.S01E03.strm"]
        self.seed_files(local, ["Show.S01E01.strm", "Show.S01E02.strm"],
                        {})
        self.run_gate()
        self.verify_keep(local)

    def test_trailing_episode_full_coverage_cleans(self):
        self.check_clean(
            ["Show.S01E01-E02.S01E03.strm"],
            ["Show.S01E01.strm", "Show.S01E02.strm", "Show.S01E03.strm"],
            {})

    def test_eps_set_residual_variants(self):
        cases = {
            "Show.S01E01-E02.S01E03.strm": {(1, 1), (1, 2), (1, 3)},
            "Show.S01E01E02.S01E03.strm": {(1, 1), (1, 2), (1, 3)},
            "Show.S01E01-02.S01E03.strm": {(1, 1), (1, 2), (1, 3)},
            "Show.S01E01-S01E02.S01E03.strm": {(1, 1), (1, 2), (1, 3)},
            "Show.E01-E02.E03.strm": {(None, 1), (None, 2), (None, 3)},
            "Show.第1-2集第3集.strm": {(None, 1), (None, 2), (None, 3)},
            "Show.S01E01-10bit.strm": {(1, 1)},
            "Show.S01E01.第1集.strm": {(1, 1)},
            "Show.S01E01E02.第1集第2集.strm": {(1, 1), (1, 2)},
        }
        for name, want in cases.items():
            with self.subTest(name=name):
                self.assertEqual(plugin.eps_set_of(name), want)
        # 跨季残留/混排无法完整解析待复核，不缩集
        for name in ("Show.S01E01-E02.S02E01.strm",
                     "Show.S01E01.第2集.strm",
                     "Show.E01.S01E02.strm"):
            with self.subTest(name=name):
                self.assertEqual(plugin.eps_set_of(name), "invalid")

    # D 附录原样：异常跨季文件目录级拦截，零移动零触发
    def test_invalid_range_in_complete_folder(self):
        self.tv_item()
        FakeCtx.tree["101"].append(
            file_item("Show.S01E03-S02E01.mkv", "1013"))
        self.run_gate(check_completeness=True)
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])
        details = [r["detail"] for r in self.ledger()["records"]]
        self.assertTrue(
            any("Show.S01E03-S02E01.mkv" in d for d in details), details)

    def test_invalid_range_no_check_also_blocked(self):
        self.tv_item()
        FakeCtx.tree["101"].append(
            file_item("Show.S01E03-S02E01.mkv", "1013"))
        self.run_gate(check_completeness=False)
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])
        details = [r["detail"] for r in self.ledger()["records"]]
        self.assertTrue(
            any("Show.S01E03-S02E01.mkv" in d for d in details), details)


if __name__ == "__main__":
    unittest.main(verbosity=2)
