"""守门 v0.3.21 审查回归（自有分享口径三条）。

1 第三方全集不挡自有生成；自有全集跳过；混合/旧账本/自有码消失/
  关开关各场景。2 自有清单超时不清本地普通 strm+新字幕，下轮重试，
  恢复后换自有并清理。3 旧备份保留天数接入 run 入口。
全部本地模拟，不连接真实 TTD/115/Emby。
"""
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, plugin, dir_item, file_item
from test_share_gate_g6_g7 import GateG6G7Test

NAME = "某剧 (2024) {tmdb-11}"


def share_url(code, e):
    return ("http://x/play115share/%s/rc/%d/%s/1000/Show.S01E%02d.mkv"
            % (code, 100 + e, "a" * 40, e))


class OwnShareComplete(GateG6G7Test):
    def make_eps(self, code_by_ep):
        d = self.share_root / NAME / "Season 1"
        d.mkdir(parents=True, exist_ok=True)
        for e, code in code_by_ep.items():
            (d / ("Show.S01E%02d.strm" % e)).write_text(
                share_url(code, e), encoding="utf-8")
        return d

    def test_third_party_complete_releases_once(self):
        self.tv_item()
        self.make_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"], out)
        self.assertEqual(len(FakeCtx.triggers), 1)
        led = self.ledger()
        before = led["released"]["101"].get("share_before") or []
        self.assertEqual({b["code"] for b in before}, {"EXTERNAL"})

    def test_own_complete_skips(self):
        self.tv_item()
        self.make_eps({1: "OWNCODE", 2: "OWNCODE"})
        self.seed_ledger({"own_share_codes": {"OWNCODE": {"name": NAME}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])

    def test_mixed_own_partial_releases(self):
        self.tv_item()
        self.make_eps({1: "OWNCODE", 2: "EXTERNAL"})
        self.seed_ledger({"own_share_codes": {"OWNCODE": {"name": NAME}}})
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_legacy_confirmed_record_complete_skips(self):
        # 旧账本无自有码记录，但有确认生成记录且分享库全集：防重复违规跳过
        self.tv_item()
        self.make_eps({1: "WHATEVER", 2: "WHATEVER"})
        self.seed_ledger({"released": {"999": {
            "name": NAME, "path": NAME, "stage": "cleaned",
            "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                     "tmdb_id": "11"}}},
            "cleaned_local": {"999": {"name": NAME}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_own_code_gone_releases_again(self):
        # 自有码已不在库（被取消/换成第三方）：重新生成自有
        self.tv_item()
        self.make_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        self.seed_ledger({"released": {"999": {
            "name": NAME, "path": NAME, "stage": "cleaned",
            "own_codes": ["OWNCODE"],
            "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                     "tmdb_id": "11"}}},
            "cleaned_local": {"999": {"name": NAME}}})
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_self_priority_off_third_party_complete_skips(self):
        self.tv_item()
        self.make_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        self.run_gate(self_share_priority=False)
        self.assertEqual(FakeCtx.moves, [])


class SnapTimeoutKeepsLocal(GateG6G7Test):
    def setUp(self):
        super().setUp()
        self._orig_snap = plugin._share_snap_files
        self.snap_calls = 0
        self.snap_fail = True

        def snap(ctx, code, rc):
            self.snap_calls += 1
            if self.snap_fail:
                raise TimeoutError("清单超时")
            return [{"fid": 200 + e, "sha": "b" * 40, "s": 2000,
                     "n": "Show.S01E%02d.mkv" % e} for e in (1, 2)]
        plugin._share_snap_files = snap
        # 分享侧：E01 第三方旧引用，E02 新自有
        season = self.share_root / NAME / "Season 1"
        season.mkdir(parents=True)
        (season / "Show.S01E01.strm").write_text(
            share_url("EXTERNAL", 1), encoding="utf-8")
        (season / "Show.S01E02.strm").write_text(
            share_url("OWNCODE", 2), encoding="utf-8")
        # 本地普通 strm 两集 + 新字幕
        local = self.local_root / NAME / "Season 1"
        local.mkdir(parents=True)
        for e in (1, 2):
            (local / ("Show.S01E%02d.strm" % e)).write_text(
                "http://x/play115/%d" % e, encoding="utf-8")
            (local / ("Show.S01E%02d.zh.srt" % e)).write_text(
                "new sub %d" % e, encoding="utf-8")
        self.local = local
        self.seed_ledger({"released": {"999": {
            "name": NAME, "path": NAME, "stage": "submitted",
            "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                     "tmdb_id": "11"},
            "share_before": [{"eps": [[1, 1]], "movie": False,
                              "code": "EXTERNAL", "path": ""}]}}})

    def tearDown(self):
        plugin._share_snap_files = self._orig_snap
        super().tearDown()

    def test_timeout_keeps_local_and_retries_then_recovers(self):
        self.run_gate()
        self.run_gate()
        self.assertEqual(self.snap_calls, 2)  # 每轮都重试，不被 cleaned 挡
        for e in (1, 2):
            self.assertTrue(
                (self.local / ("Show.S01E%02d.strm" % e)).exists())
            self.assertTrue(
                (self.local / ("Show.S01E%02d.zh.srt" % e)).exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))
        # 恢复：换自有 E01、字幕对齐、本地才清理、自有码入注册表
        self.snap_fail = False
        self.run_gate()
        season = self.share_root / NAME / "Season 1"
        self.assertIn("/play115share/OWNCODE/",
                      (season / "Show.S01E01.strm").read_text())
        self.assertEqual(
            (season / "Show.S01E01.zh.srt").read_text(), "new sub 1")
        self.assertIn("999", self.ledger().get("cleaned_local", {}))
        self.assertIn("OWNCODE", self.ledger().get("own_share_codes", {}))


class BackupRetentionRunEntry(GateG6G7Test):
    def setUp(self):
        super().setUp()
        root = self.data_dir / "backup-self-share"
        self.old = root / "20260101000000-old"
        self.old.mkdir(parents=True)
        (self.old / "a.strm").write_text("x")
        old_t = time.time() - 40 * 86400
        os.utime(self.old, (old_t, old_t))
        self.fresh = root / "20261229000000-new"
        self.fresh.mkdir(parents=True)
        self.other = root / "manual-keep"
        self.other.mkdir(parents=True)
        os.utime(self.other, (old_t, old_t))

    def test_run_entry_removes_expired_keeps_fresh_and_foreign(self):
        out = self.run_gate()
        self.assertFalse(self.old.exists(), out["message"])
        self.assertTrue(self.fresh.exists())
        self.assertTrue(self.other.exists())  # 非插件自建目录不动
        self.assertIn("旧strm备份", out["message"])

    def test_dry_only_reports(self):
        out = self.run_gate(dry_run=True)
        self.assertTrue(self.old.exists())
        self.assertIn("将清理旧strm备份", out["message"])

    def test_zero_disables(self):
        self.run_gate(backup_retention_days=0)
        self.assertTrue(self.old.exists())

    def test_cleanup_off_disables(self):
        self.run_gate(cleanup_enabled=False)
        self.assertTrue(self.old.exists())


if __name__ == "__main__":
    unittest.main()
