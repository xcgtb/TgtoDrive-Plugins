"""守门 v0.3.16 第四轮复查 A/B/C/D 回归测试。

A 画质后缀不扩展集号、B 合集重复季号完整解析、C 通用产物对应
多冲突片名拒清理、D 监控与清理共用完整季集解析账本记全集。
附录四项先复现跑红，修复后转绿；正向用例防误拦；已集齐跳过
不被画质标记误跳。运行：python3 -m unittest discover -s ttd-share-gate/tests
不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, file_item, plugin
from test_share_gate_recheck_abc import RecheckABCBase


class CleanupSafety(RecheckABCBase):
    def verify_keep(self, local, share, info):
        self.seed_files(local, share, info)
        self.run_gate()
        led = self.ledger()
        missing = [f for f in local
                   if not (self.local_root / self.NAME / f).is_file()]
        self.assertEqual(missing, [], led["released"]["999"]["stage"])
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertNotEqual(led["released"]["999"]["stage"], "cleaned")

    def test_quality_suffix(self):  # 附录 A 原样
        self.verify_keep(["Show.S01E02.strm"], ["Show.S01E01-10bit.strm"],
                         {"type": "剧集", "tmdb_id": "5", "eps": [[1, 2]]})

    def test_quality_suffix_4k_1080p_not_range(self):
        for suffix in ("4K", "1080p", "2160p"):
            with self.subTest(suffix=suffix):
                self.assertEqual(
                    plugin.eps_set_of("Show.S01E01-%s.strm" % suffix),
                    {(1, 1)})

    def test_legal_range_still_expands(self):
        self.assertEqual(plugin.eps_set_of("Show.S01E01-02.strm"),
                         {(1, 1), (1, 2)})
        self.assertEqual(plugin.eps_set_of("Show.S01E01-E02.strm"),
                         {(1, 1), (1, 2)})

    def test_repeated_marker(self):  # 附录 B 原样
        self.verify_keep(["Show.S01E01-S01E02.strm"], ["Show.S01E01.strm"], {})

    def test_repeated_marker_full_coverage_cleans(self):
        self.check_clean(["Show.S01E01-S01E02.strm"],
                         ["Show.S01E01.strm", "Show.S01E02.strm"], {})

    def test_cross_season_marker_invalid(self):
        self.assertEqual(plugin.eps_set_of("Show.S01E01-S02E02.strm"),
                         "invalid")

    def test_generic_for_two_titles(self):  # 附录 C 原样
        self.verify_keep(["长夜.S01E01.strm", "远山.S01E01.strm"],
                         ["Season 1/01.strm"],
                         {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]})

    def test_generic_single_title_cleans(self):
        self.check_clean(["长夜.S01E01.strm"], ["Season 1/01.strm"],
                         {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]})

    def test_two_titles_named_plus_generic_cleans(self):
        # 一份同名产物 + 一份通用产物，分配得开，正常清理
        self.check_clean(["长夜.S01E01.strm", "远山.S01E01.strm"],
                         ["长夜.S01E01.strm", "Season 1/01.strm"],
                         {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]})

    def test_monitor_combined(self):  # 附录 D 原样
        self.tv_item()
        FakeCtx.tree["101"] = [file_item("Show.S01E01E02.mkv", "1011")]
        self.run_gate(check_completeness=True)
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertEqual(self.ledger()["released"]["101"]["info"]["eps"],
                         [[1, 1], [1, 2]])

    def test_monitor_combined_no_check_ledger_full_eps(self):
        # 关闭完整性检查时账本 eps 同样记全集
        self.tv_item()
        FakeCtx.tree["101"] = [file_item("Show.S01E01E02.mkv", "1011")]
        self.run_gate(check_completeness=False)
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertEqual(self.ledger()["released"]["101"]["info"]["eps"],
                         [[1, 1], [1, 2]])

    def test_complete_skip_not_fooled_by_quality_suffix(self):
        # 已集齐跳过：分享侧只有 S01E01-10bit，候选缺 E02 不得误跳
        self.tv_item()  # S01 共2集，候选 E01+E02
        d = self.share_root / "某剧 (2024) {tmdb-11}"
        d.mkdir(parents=True)
        (d / "Show.S01E01-10bit.strm").write_text(
            "http://x/play115share/1", encoding="utf-8")
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
