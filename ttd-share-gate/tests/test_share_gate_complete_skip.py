"""守门 v0.3.12：已完结/库里已集齐不再生成 strm/新分享（防重复分享违规）。

未集齐仍可放行补集。运行：python3 -m unittest discover -s ttd-share-gate/tests
不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, plugin, dir_item, file_item
from test_share_gate_g6_g7 import GateG6G7Test


class TestCompleteSkip(GateG6G7Test):
    def make_share_eps(self, name, eps, season=1, code="OWNCODE"):
        d = self.share_root / name / ("Season %d" % season)
        d.mkdir(parents=True)
        for e in eps:
            (d / ("Show.S%02dE%02d.strm" % (season, e))).write_text(
                "http://x/play115share/%s/rc/%d/%s/1000/Show.S%02dE%02d.mkv"
                % (code, e, "a" * 40, season, e), encoding="utf-8")
        return d

    def seed_own(self, code="OWNCODE"):
        self.seed_ledger({"own_share_codes": {code: {"name": "x"}}})

    def test_tv_share_complete_skips_no_move_no_trigger(self):
        self.tv_item()  # S01E01-E02，该季共2集
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1, 2))
        self.seed_own()  # 自有分享已集齐才跳过（v0.3.21 自有口径）
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])
        self.assertIn("已集齐", out["message"])
        led = self.ledger()
        actions = [r["action"] for r in led["records"]]
        # 同名但无摘要、规格未知且体积不同，不能拿跳过生成当作清理依据。
        self.assertIn("待复核", actions)
        self.assertNotIn("101", led.get("cleaned_115", {}))
        self.assertEqual(FakeCtx.deletes, [])

    def test_tv_share_partial_still_releases_to_fill(self):
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1,))  # 分享库缺E02
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_tv_share_other_season_complete_still_releases(self):
        # 分享库只有S02集齐，候选是S01集齐：不同季不拦截
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", tuple(range(1, 11)), season=2)
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_movie_already_in_share_skips(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("Movie.mkv", "1011")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        d = self.share_root / "某片 {tmdb-7}"; d.mkdir(parents=True)
        (d / "Movie.strm").write_text(
            "http://x/play115share/OWNCODE/rc/1/%s/1000/Movie.mkv"
            % ("a" * 40), encoding="utf-8")
        self.seed_own()
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("已集齐", out["message"])

    def test_movie_not_in_share_releases(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("Movie.mkv", "1011")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_two_copies_same_round_second_skips(self):
        # 同轮两份同片：第一份放行生成中，第二份不再重复生成
        for cid in ("101", "102"):
            FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", cid))
            FakeCtx.tree[cid] = [file_item("Movie.mkv", cid + "1")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_legacy_dry_run_still_skips_complete(self):
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1, 2))
        self.seed_own()
        out = self.run_gate(dry_run=True)
        self.assertEqual(FakeCtx.moves, [])
        self.assertNotIn("放行1", out["message"])
        self.assertIn("已集齐", out["message"])

    def test_share_scan_error_conservative_skip(self):
        # 分享库存在但扫描出错：判定不确定，保守不生成
        self.tv_item()
        orig = plugin.share_library_state
        plugin.share_library_state = lambda: (_ for _ in ()).throw(OSError("权限不足"))
        try:
            out = self.run_gate()
        finally:
            plugin.share_library_state = orig
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("保守", out["message"])

    def test_no_share_library_yet_releases_first(self):
        # 分享库尚不存在（首个片目）：无已有strm可重复，照常放行
        self.tv_item()
        orig = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: []
        try:
            self.run_gate()
        finally:
            plugin.share_roots = orig
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])


if __name__ == "__main__":
    unittest.main()
