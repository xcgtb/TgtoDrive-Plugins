# -*- coding: utf-8 -*-
"""守门 v0.3.32 画质洗版放行：电影按个判、剧集按原子季整季判。

自有分享已集齐时先比新旧规格：SHA1 相同=完全重复跳过；明显更好
（升分辨率/动态范围升档/来源升档/同规格体积>=1.5倍）才放行生成新
自有分享；同档/更差跳过；规格看不准或整季有集更差记待复核整部
不放行，不拆集替换。开关关恢复旧行为；第三方全集照常生成自有。
运行：python3 -m unittest discover -s ttd-share-gate/tests
不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, plugin, dir_item, file_item
from test_share_gate_g6_g7 import GateG6G7Test

GB = 1000 ** 3


def cand(name, fid, size, sha=""):
    it = file_item(name, fid, size=size)
    if sha:
        it["sha"] = sha
    return it


class QualityWashTest(GateG6G7Test):
    def seed_own(self, code="OWNCODE"):
        self.seed_ledger({"own_share_codes": {code: {"name": "x"}}})

    def share_movie(self, fname, size, sha="b" * 40, code="OWNCODE",
                    item="某片 {tmdb-7}"):
        d = self.share_root / item
        d.mkdir(parents=True, exist_ok=True)
        (d / (fname.rsplit(".", 1)[0] + ".strm")).write_text(
            "http://x/play115share/%s/rc/1/%s/%d/%s"
            % (code, sha, size, quote(fname)), encoding="utf-8")

    def movie_item(self, fname, size, sha=""):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [cand(fname, "1011", size, sha)]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}

    def share_eps(self, specs, code="OWNCODE"):
        """specs: {集号: (文件名, 大小, sha)}"""
        d = self.share_root / "某剧 (2024) {tmdb-11}" / "Season 1"
        d.mkdir(parents=True, exist_ok=True)
        for e, (fname, size, sha) in specs.items():
            (d / (fname.rsplit(".", 1)[0] + ".strm")).write_text(
                "http://x/play115share/%s/rc/%d/%s/%d/%s"
                % (code, e, sha, size, quote(fname)), encoding="utf-8")

    def tv_files(self, specs):
        FakeCtx.tree["100"].append(dir_item("某剧 (2024) {tmdb-11}", "101"))
        FakeCtx.tree["101"] = [cand(fname, "101%d" % e, size, sha)
                               for e, (fname, size, sha) in specs.items()]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Returning Series",
            "number_of_episodes": 12, "number_of_seasons": 2,
            "seasons": [{"season_number": 1, "episode_count": 2},
                        {"season_number": 2, "episode_count": 10}],
            "next_episode_to_air": {"season_number": 2,
                                    "episode_number": 1}}

    # ---- 电影按个判 ----
    def test_movie_1080_sdr_to_2160_dovi_releases(self):
        # 《挖掘者》同款：旧自有 1080p SDR，新存 2160p DoVi P5
        self.movie_item(
            "Movie.2026.2160p.WEB-DL.DoVi.P5.H.265.mkv", 25 * GB, "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.H.264.mkv", 7 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertEqual(len(FakeCtx.triggers), 1)
        self.assertIn("画质洗版放行", out["message"])

    def test_movie_same_sha1_skips(self):
        self.movie_item("Movie.2026.2160p.WEB-DL.DoVi.P5.mkv", 25 * GB,
                        "c" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.mkv", 25 * GB,
                         sha="c" * 40)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("SHA1相同", out["message"])

    def test_movie_same_quality_diff_sha_skips(self):
        self.movie_item("Movie.2026.1080p.WEB-DL.SDR.H.265.mkv", 7 * GB,
                        "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.H.264.mkv", 7 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("画质未升级", out["message"])

    def test_movie_worse_skips(self):
        self.movie_item("Movie.2026.720p.WEB-DL.SDR.mkv", 2 * GB, "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.mkv", 7 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("画质未升级", out["message"])

    def test_movie_unknown_dynamic_range_review(self):
        # 2160p 未标注动态范围不猜：待复核不放行
        self.movie_item("Movie.2026.2160p.WEB-DL.H.265.mkv", 25 * GB,
                        "a" * 40)
        self.share_movie("Movie.2026.2160p.WEB-DL.SDR.H.265.mkv", 20 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("待复核", out["message"])
        actions = [r["action"] for r in self.ledger()["records"]]
        self.assertIn("待复核", actions)

    def test_movie_bigger_size_same_spec_releases(self):
        self.movie_item("Movie.2026.1080p.WEB-DL.SDR.mkv", 12 * GB,
                        "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.mkv", 7 * GB)
        self.seed_own()
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_movie_same_name_without_digest_still_compares_known_sizes(self):
        name = "Movie.2026.1080p.WEB-DL.SDR.mkv"
        self.movie_item(name, 12 * GB, "")
        self.share_movie(name, 7 * GB)
        self.seed_own()
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_season_same_names_no_digest_compares_each_size(self):
        names = {i: "Show.S01E%02d.1080p.WEB-DL.SDR.mkv" % i for i in (1, 2)}
        self.tv_files({i: (n, 8 * GB, "") for i, n in names.items()})
        self.share_eps({i: (n, 3 * GB, "b" * 40) for i, n in names.items()})
        self.seed_own()
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertIn("S01整季2集升级", out["message"])

    def test_unknown_source_never_upgrades_by_size_alone(self):
        name = "Movie.2026.1080p.SDR.mkv"
        self.movie_item(name, 12 * GB)
        self.share_movie(name, 7 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("来源未确认", out["message"])

    def test_fresh_old_skip_cache_rejudged_without_waiting(self):
        name = "Movie.2026.1080p.WEB-DL.SDR.mkv"
        self.movie_item(name, 12 * GB)
        self.share_movie(name, 12 * GB)
        self.seed_own()
        self.run_gate(cleanup_enabled=False)
        ledger = self.ledger()
        entry = ledger["judge_cache"]["101"]
        self.assertIn(entry["result"], ("stay", "guard"))
        self.share_movie(name, 7 * GB)
        self.run_gate(cleanup_enabled=False)
        self.assertEqual(FakeCtx.moves, [])  # 相同版本命中缓存
        entry["logic_version"] = "0.3.32-quality-wash"
        self.seed_ledger(ledger)
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_switch_off_restores_old_skip(self):
        self.movie_item(
            "Movie.2026.2160p.WEB-DL.DoVi.P5.mkv", 25 * GB, "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.mkv", 7 * GB)
        self.seed_own()
        out = self.run_gate(quality_wash=False)
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("自有分享已集齐", out["message"])
        self.assertNotIn("画质洗版放行", out["message"])

    def test_third_party_full_still_releases_own(self):
        # 第三方全集不算自有集齐：哪怕候选同画质也照常生成自有
        self.movie_item("Movie.2026.1080p.WEB-DL.SDR.mkv", 7 * GB,
                        "a" * 40)
        self.share_movie("Movie.2026.2160p.WEB-DL.DoVi.P5.mkv", 25 * GB,
                         code="EXTERNAL")
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    # ---- 剧集按原子季判 ----
    def test_season_all_better_releases_whole_season(self):
        self.tv_files({
            1: ("Show.S01E01.2160p.WEB-DL.HDR10.mkv", 8 * GB, "a" * 40),
            2: ("Show.S01E02.2160p.WEB-DL.HDR10.mkv", 8 * GB, "d" * 40)})
        self.share_eps({
            1: ("Show.S01E01.1080p.WEB-DL.SDR.mkv", 3 * GB, "b" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.seed_own()
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertIn("S01整季2集升级", out["message"])

    def test_season_one_ep_worse_blocks_whole_season(self):
        # E01 升级、E02 更差：整季不放行，不拆集只换 E01
        self.tv_files({
            1: ("Show.S01E01.2160p.WEB-DL.HDR10.mkv", 8 * GB, "a" * 40),
            2: ("Show.S01E02.720p.WEB-DL.SDR.mkv", 1 * GB, "d" * 40)})
        self.share_eps({
            1: ("Show.S01E01.1080p.WEB-DL.SDR.mkv", 3 * GB, "b" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("不拆集替换", out["message"])
        self.assertIn("待复核", out["message"])

    def test_season_one_better_rest_equal_releases(self):
        self.tv_files({
            1: ("Show.S01E01.2160p.WEB-DL.HDR10.mkv", 8 * GB, "a" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.share_eps({
            1: ("Show.S01E01.1080p.WEB-DL.SDR.mkv", 3 * GB, "b" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.seed_own()
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_season_unknown_spec_blocks(self):
        self.tv_files({
            1: ("Show.S01E01.2160p.WEB-DL.mkv", 8 * GB, "a" * 40),
            2: ("Show.S01E02.2160p.WEB-DL.HDR10.mkv", 8 * GB, "d" * 40)})
        self.share_eps({
            1: ("Show.S01E01.2160p.WEB-DL.SDR.mkv", 3 * GB, "b" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("待复核", out["message"])


    # ---- 同档冗余清理 v0.3.41 ----
    def test_same_name_missing_digest_unknown_quality_kept(self):
        name = "Movie.2026.mkv"
        self.movie_item(name, 30 * GB)
        self.share_movie(name, 3 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertIn("待复核", out["message"])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertEqual(FakeCtx.moves, [])

    def test_unknown_extra_movie_prevents_directory_cleanup(self):
        name = "Movie.2026.1080p.WEB-DL.SDR.mkv"
        self.movie_item(name, 3 * GB)
        FakeCtx.tree["101"].append(cand("Movie.2026.mkv", "1012", 30 * GB))
        self.share_movie(name, 3 * GB)
        self.seed_own()
        self.run_gate()
        self.assertEqual(FakeCtx.deletes, [])

    def test_same_quality_movie_redundant_cleaned(self):
        self.movie_item("Movie.2026.1080p.WEB-DL.SDR.H.265.mkv", 7 * GB,
                        "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.H.264.mkv", 7 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual([d["fid[]"] for d in FakeCtx.deletes], ["101"])
        self.assertIn("同档冗余版已清理", out["message"])

    def test_worse_season_redundant_cleaned(self):
        self.tv_files({
            1: ("Show.S01E01.720p.WEB-DL.SDR.mkv", 1 * GB, "a" * 40),
            2: ("Show.S01E02.720p.WEB-DL.SDR.mkv", 1 * GB, "d" * 40)})
        self.share_eps({
            1: ("Show.S01E01.1080p.WEB-DL.SDR.mkv", 3 * GB, "b" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.seed_own()
        out = self.run_gate()
        self.assertEqual([d["fid[]"] for d in FakeCtx.deletes], ["101"])
        self.assertIn("同档冗余版已清理", out["message"])

    def test_mixed_better_worse_not_cleaned(self):
        self.tv_files({
            1: ("Show.S01E01.2160p.WEB-DL.HDR10.mkv", 8 * GB, "a" * 40),
            2: ("Show.S01E02.720p.WEB-DL.SDR.mkv", 1 * GB, "d" * 40)})
        self.share_eps({
            1: ("Show.S01E01.1080p.WEB-DL.SDR.mkv", 3 * GB, "b" * 40),
            2: ("Show.S01E02.1080p.WEB-DL.SDR.mkv", 3 * GB, "e" * 40)})
        self.seed_own()
        self.run_gate()
        self.assertEqual(FakeCtx.deletes, [])
        self.assertEqual(FakeCtx.moves, [])

    def test_redundant_cleanup_off_keeps(self):
        self.movie_item("Movie.2026.1080p.WEB-DL.SDR.mkv", 7 * GB, "a" * 40)
        self.share_movie("Movie.2026.1080p.WEB-DL.SDR.mkv", 7 * GB)
        self.seed_own()
        self.run_gate(cleanup_enabled=False)
        self.assertEqual(FakeCtx.deletes, [])

    def test_best_version_still_washes_after_medium(self):
        # 第二版中等已是自有，第三版最优来了仍洗版放行、不清理
        self.movie_item("Movie.2026.2160p.WEB-DL.DoVi.P7.mkv", 30 * GB,
                        "a" * 40)
        self.share_movie("Movie.2026.2160p.WEB-DL.DoVi.P5.mkv", 25 * GB)
        self.seed_own()
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertIn("画质洗版放行", out["message"])

class QualityParseUnit(unittest.TestCase):
    def cmp(self, new, old):
        return plugin._quality_compare(
            plugin._parse_quality(*new), plugin._parse_quality(*old))[0]

    def test_ladder(self):
        self.assertEqual(self.cmp(
            ("M.2160p.WEB-DL.DoVi.P7.mkv", 30 * GB),
            ("M.2160p.WEB-DL.DoVi.P5.mkv", 30 * GB)), "better")
        self.assertEqual(self.cmp(
            ("M.2160p.WEB-DL.HDR10+.mkv", 30 * GB),
            ("M.2160p.WEB-DL.HDR10.mkv", 30 * GB)), "better")
        self.assertEqual(self.cmp(
            ("M.1080p.BluRay.REMUX.mkv", 30 * GB),
            ("M.1080p.WEB-DL.SDR.mkv", 8 * GB)), "better")
        self.assertEqual(self.cmp(
            ("M.1080p.WEB-DL.SDR.mkv", 9 * GB),
            ("M.1080p.WEB-DL.SDR.mkv", 7 * GB)), "equal")
        self.assertEqual(self.cmp(
            ("M.Movie.mkv", 9 * GB),
            ("M.1080p.WEB-DL.SDR.mkv", 7 * GB)), "unknown")


if __name__ == "__main__":
    unittest.main()

