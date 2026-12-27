"""守门第三轮复查回归：清理前逐个确认主文件归属和季集覆盖。

附录 3 项（合集只覆盖一半/混放电影同数不同名/两部剧同季集号）
先复现跑红，修复后转绿；另加正向用例防误拦：合集完整覆盖、
混放均有对应、合法别名/通用名。真实场景：监控影视媒体库，
分享确认后联动清理本地普通 STRM，任一歧义保留整目录。
运行：python3 -m unittest discover -s ttd-share-gate/tests -v
不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_recheck_abc import RecheckABCBase


class CleanupCoverage(RecheckABCBase):
    def verify(self, local, share, info):
        self.seed_files(local, share, info)
        self.run_gate()
        led = self.ledger()
        missing = [f for f in local if not (self.local_root/self.NAME/f).is_file()]
        self.assertEqual(missing, [], led["released"]["999"]["stage"])
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertNotEqual(led["released"]["999"]["stage"], "cleaned")

    def test_unrelated_movie_same_count(self):  # 附录原样
        self.verify(["E01.strm", "甲电影.strm"],
                    ["Show.S01E01.strm", "乙电影.strm"], {})

    def test_two_series_same_episode(self):  # 附录原样
        self.verify(["长夜.S01E01.strm", "远山.S01E01.strm"],
                    ["长夜.S01E01.strm"],
                    {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]})

    def test_combined_episode_partial(self):  # 附录原样
        self.verify(["Show.S01E01E02.strm"], ["Show.S01E01.strm"], {})


class CleanupCoveragePositive(RecheckABCBase):
    """正向清理不误拦。"""

    def test_combined_fully_covered_by_singles_cleans(self):
        self.check_clean(["Show.S01E01E02.strm"],
                         ["Show.S01E01.strm", "Show.S01E02.strm"], {})

    def test_combined_share_covers_singles_cleans(self):
        self.check_clean(["Show.S01E01.strm", "Show.S01E02.strm"],
                         ["Show.S01E01E02.strm"], {})

    def test_range_combined_partial_keeps(self):
        self.check_keep(["Show.S01E01-E02.strm"], ["Show.S01E01.strm"],
                        {}, "S01E02")

    def test_mixed_movie_same_title_cleans(self):
        self.check_clean(["E01.strm", "甲电影.strm"],
                         ["Show.S01E01.strm", "甲电影.strm"], {})

    def test_two_series_both_covered_cleans(self):
        self.check_clean(["长夜.S01E01.strm", "远山.S01E01.strm"],
                         ["长夜.S01E01.strm", "远山.S01E01.strm"],
                         {"type": "剧集", "tmdb_id": "5", "eps": [[1, 1]]})

    def test_generic_name_episode_cleans(self):
        # 通用名靠位置归属：本地 S01E01 与分享 Show.S01E01 对应
        self.check_clean(["S01E01.strm"], ["Show.S01E01.strm"], {})


if __name__ == "__main__":
    unittest.main()
