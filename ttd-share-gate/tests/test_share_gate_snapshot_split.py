"""守门审查回归：P0 缺快照误认自有清理、P1 拆分重试漏集。

P0：放行前快照缺失/不完整时，现存分享码归属不明，绝不记为自有，
更不据此清理其他旧引用；合法空快照（扫描完整、无该片目）仍可认。
P1：可信快照中的合并集旧引用备份移出，持久化待补集号，缺集不报完成。
全部本地模拟，不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, plugin
from test_share_gate_g6_g7 import GateG6G7Test
from test_own_share_review import NAME, share_url


class MissingSnapshotNotOwn(GateG6G7Test):
    def make_eps(self, code_by_ep):
        d = self.share_root / NAME / "Season 1"
        d.mkdir(parents=True, exist_ok=True)
        for e, code in code_by_ep.items():
            (d / ("Show.S01E%02d.strm" % e)).write_text(
                share_url(code, e), encoding="utf-8")
        return d

    def make_local_eps(self, eps=(1, 2)):
        local = self.local_root / NAME / "Season 1"
        local.mkdir(parents=True, exist_ok=True)
        for e in eps:
            (local / ("Show.S01E%02d.strm" % e)).write_text(
                "http://x/play115/%d" % e, encoding="utf-8")
        return local

    def seed_released(self, **extra):
        rec = {"name": NAME, "path": NAME, "stage": "submitted",
               "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                        "tmdb_id": "11"}}
        rec.update(extra)
        self.seed_ledger({"released": {"999": rec}})

    def test_missing_snapshot_external_not_registered_own(self):
        season = self.make_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        self.make_local_eps()
        self.seed_released()  # 无 share_before：旧账本缺快照
        out = self.run_gate()
        led = self.ledger()
        self.assertNotIn("EXTERNAL", led.get("own_share_codes", {}))
        self.assertFalse(led["released"]["999"].get("own_codes"))
        self.assertIn("未认作自有", out["message"])
        # 后续不得凭误认的自有清理其他旧引用
        (season / "Show.S01E01.DV.strm").write_text(share_url("OTHER", 1))
        self.tv_item()
        out2 = self.run_gate()
        self.assertTrue((season / "Show.S01E01.DV.strm").exists())
        self.assertNotIn("第三方旧引用已备份移出", out2["message"])

    def test_empty_snapshot_without_flag_not_own(self):
        self.make_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        self.make_local_eps()
        self.seed_released(share_before=[])  # 空列表无可信标记=没拍过
        self.run_gate()
        self.assertNotIn("EXTERNAL",
                         self.ledger().get("own_share_codes", {}))

    def test_trusted_empty_snapshot_registers_new_own(self):
        # 扫描完整且分享侧原为空：生成后新码确为自有，照常登记
        self.make_eps({1: "OWNCODE", 2: "OWNCODE"})
        self.make_local_eps()
        self.seed_released(share_before=[], share_snapshot_ok=True)
        self.run_gate()
        led = self.ledger()
        self.assertIn("OWNCODE", led.get("own_share_codes", {}))
        self.assertEqual(led["released"]["999"].get("own_codes"),
                         ["OWNCODE"])

    def test_untrusted_snapshot_skips_replacement(self):
        # 快照不完整（标记 False）哪怕有旧码记录，也不换旧引用
        season = self.make_eps({1: "EXTERNAL", 2: "OWNCODE"})
        self.make_local_eps()
        self.seed_released(
            share_before=[{"eps": [[1, 1]], "movie": False,
                           "code": "EXTERNAL", "path": ""}],
            share_snapshot_ok=False)
        self.run_gate()
        self.assertIn("/play115share/EXTERNAL/",
                      (season / "Show.S01E01.strm").read_text())
        self.assertNotIn("OWNCODE",
                         self.ledger().get("own_share_codes", {}))

    def test_snapshot_state_trust_rules(self):
        # 分享库未定位：不可信；已定位无该片目：空快照可信；
        # 该片有不可读 strm：快照不完整不可信
        before, ok = plugin._share_snapshot_state(
            NAME, {"tmdb_id": "11"}, {"roots": []})
        self.assertEqual((before, ok), ([], False))
        state = plugin.share_library_state()
        before, ok = plugin._share_snapshot_state(
            NAME, {"tmdb_id": "11"}, state)
        self.assertEqual((before, ok), ([], True))
        season = self.make_eps({1: "EXTERNAL"})
        (season / "Show.S01E02.strm").write_bytes(b"\xff\xfe\x00bad")
        state = plugin.share_library_state()
        before, ok = plugin._share_snapshot_state(
            NAME, {"tmdb_id": "11"}, state)
        self.assertFalse(ok)
        self.assertEqual({b["code"] for b in before}, {"EXTERNAL"})

    def test_release_always_snapshots_with_flag(self):
        self.tv_item()
        self.make_eps({1: "EXTERNAL"})  # 未集齐，关开关也照常放行
        self.run_gate(self_share_priority=False)
        rec = self.ledger()["released"]["101"]
        self.assertEqual({b["code"] for b in rec["share_before"]},
                         {"EXTERNAL"})
        self.assertIs(rec["share_snapshot_ok"], True)


class SplitRetryKeepsMissingEp(GateG6G7Test):
    def setUp(self):
        super().setUp()
        self._orig_snap = plugin._share_snap_files
        self.snap_eps = (1, 2)  # 清单缺 E03
        plugin._share_snap_files = lambda ctx, code, rc: [
            {"fid": 200 + e, "sha": "b" * 40, "s": 2000,
             "n": "Show.S01E%02d.mkv" % e} for e in self.snap_eps]
        self.season = self.share_root / NAME / "Season 1"
        self.season.mkdir(parents=True)
        self.local = self.local_root / NAME / "Season 1"
        self.local.mkdir(parents=True)
        for e in (1, 2, 3):
            (self.local / ("Show.S01E%02d.strm" % e)).write_text(
                "http://x/play115/%d" % e, encoding="utf-8")
        self.seed_ledger({"released": {"999": {
            "name": NAME, "path": NAME, "stage": "submitted",
            "info": {"eps": [[1, 1], [1, 2], [1, 3]], "type": "剧集",
                     "tmdb_id": "11"},
            "share_before": [{"eps": [[1, 1], [1, 2], [1, 3]],
                              "movie": False, "code": "EXTERNAL",
                              "path": ""}],
            "share_snapshot_ok": True}}})

    def tearDown(self):
        plugin._share_snap_files = self._orig_snap
        super().tearDown()

    def test_combined_old_archived_until_snap_complete_then_splits(self):
        (self.season / "Show.S01E01-E03.strm").write_text(
            share_url("EXTERNAL", 1), encoding="utf-8")
        (self.season / "Show.S01E01.HDR.strm").write_text(
            share_url("OWNCODE", 1), encoding="utf-8")
        self.run_gate()
        # 缺 E03：移出第三方链接，保留普通库，下一轮从账本恢复。
        self.assertFalse((self.season / "Show.S01E01-E03.strm").exists())
        self.assertEqual(self.ledger()["released"]["999"]["pending_rebuild_eps"],
                         [[1, 1], [1, 2], [1, 3]])
        self.assertFalse((self.season / "Show.S01E02.strm").exists())
        self.assertTrue(self.local.exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))
        self.assertFalse(
            self.ledger()["released"]["999"].get("self_share_done"))
        # 清单补齐后重试：合集拆成三集自有，本地才清理
        self.snap_eps = (1, 2, 3)
        self.run_gate()
        self.assertFalse((self.season / "Show.S01E01-E03.strm").exists())
        for e in (1, 2, 3):
            txt = (self.season / ("Show.S01E%02d.strm" % e)).read_text()
            self.assertIn("/play115share/OWNCODE/", txt)
        self.assertIn("999", self.ledger().get("cleaned_local", {}))
        self.assertNotIn("pending_rebuild_eps", self.ledger()["released"]["999"])

    def test_leaked_ep_rebuilt_from_own_snap(self):
        # 已漏集：E03 既无自有引用又无旧引用，从自有清单补建
        (self.season / "Show.S01E01.HDR.strm").write_text(
            share_url("OWNCODE", 1), encoding="utf-8")
        (self.season / "Show.S01E02.strm").write_text(
            share_url("OWNCODE", 2), encoding="utf-8")
        self.snap_eps = (1, 2, 3)
        out = self.run_gate()
        txt = (self.season / "Show.S01E03.strm").read_text()
        self.assertIn("/play115share/OWNCODE/", txt)
        self.assertIn("补建漏集", out["message"])
        self.assertIn("999", self.ledger().get("cleaned_local", {}))

    def test_leaked_ep_snap_missing_not_done(self):
        (self.season / "Show.S01E01.HDR.strm").write_text(
            share_url("OWNCODE", 1), encoding="utf-8")
        (self.season / "Show.S01E02.strm").write_text(
            share_url("OWNCODE", 2), encoding="utf-8")
        out = self.run_gate()  # 清单仍缺 E03
        self.assertFalse((self.season / "Show.S01E03.strm").exists())
        self.assertTrue(self.local.exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))
        self.assertFalse(
            self.ledger()["released"]["999"].get("self_share_done"))
        self.assertNotIn("已全指自有", out["message"])


class AmbiguousNewCodes(GateG6G7Test):
    def test_two_new_codes_same_coverage_not_own(self):
        season = self.share_root / NAME / "Season 1"
        season.mkdir(parents=True)
        (season / "Show.S01E01.strm").write_text(
            share_url("EXTERNAL", 1), encoding="utf-8")
        (season / "Show.S01E02.HDR.strm").write_text(
            share_url("NEWONE", 2), encoding="utf-8")
        (season / "Show.S01E02.DV.strm").write_text(
            share_url("NEWTWO", 2), encoding="utf-8")
        state = plugin.share_library_state()
        own_out = []
        done, detail = plugin.apply_self_share_priority(
            FakeCtx(self.params(), {"data_dir": str(self.data_dir)}),
            NAME, {"eps": [[1, 1], [1, 2]], "type": "剧集",
                   "tmdb_id": "11"},
            [{"eps": [[1, 1]], "movie": False, "code": "EXTERNAL",
              "path": ""}],
            state, None, False, own_out=own_out)
        self.assertFalse(done)
        self.assertIn("无法确认自有", detail)
        self.assertEqual(own_out, [])
        self.assertIn("/play115share/EXTERNAL/",
                      (season / "Show.S01E01.strm").read_text())


if __name__ == "__main__":
    unittest.main()
