"""复核第1节：归属未知不清理/不写 confirmed·cleaned/待核对/防重复。

缺快照、双码冲突、旧账本未知归属（自有优先开、目标集由可解析
分享码覆盖但未核实为自有时）：普通 STRM 保留，stage 不推进到
confirmed/cleaned，不写 cleaned_local，记录待核对；同片目候选
不重复放行生成。合并集等待期（自有清单缺集）第三方旧文件先做
库外备份（插件数据目录），移出已确认的第三方合并集，备份不重复堆。
全部本地模拟，不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, plugin
from test_share_gate_g6_g7 import GateG6G7Test
from test_own_share_review import NAME, share_url


class UnknownAttributionBase(GateG6G7Test):
    def make_share_eps(self, code_by_ep):
        d = self.share_root / NAME / "Season 1"
        d.mkdir(parents=True, exist_ok=True)
        for e, code in code_by_ep.items():
            (d / ("Show.S01E%02d.strm" % e)).write_text(
                share_url(code, e), encoding="utf-8")
        return d

    def make_local_eps(self, eps=(1, 2)):
        d = self.local_root / NAME / "Season 1"
        d.mkdir(parents=True, exist_ok=True)
        for e in eps:
            (d / ("Show.S01E%02d.strm" % e)).write_text(
                "http://x/play115/%d" % e, encoding="utf-8")
        return d

    def seed_released(self, stage="submitted", **extra):
        rec = {"name": NAME, "path": NAME, "stage": stage,
               "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                        "tmdb_id": "11"}}
        rec.update(extra)
        if stage is None:
            rec.pop("stage")
        self.seed_ledger({"released": {"999": rec}})

    def assert_kept_pending(self, local, stage="submitted"):
        led = self.ledger()
        for e in (1, 2):
            self.assertTrue(
                (local / ("Show.S01E%02d.strm" % e)).exists(),
                "普通STRM被清理")
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertEqual(led["released"]["999"].get("stage"), stage)
        self.assertNotIn(led["released"]["999"].get("stage"),
                         ("confirmed", "cleaned"))


class MissingSnapshotPending(UnknownAttributionBase):
    def test_missing_snapshot_keeps_local_no_confirm_no_dup(self):
        self.make_share_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        local = self.make_local_eps()
        self.seed_released()  # 缺 share_before/可信标记
        self.tv_item()  # 同片目候选：不得重复放行生成
        out = self.run_gate()
        self.assert_kept_pending(local)
        self.assertNotIn("EXTERNAL",
                         self.ledger().get("own_share_codes", {}))
        self.assertIn("待核对", out["message"])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])
        # 第二轮仍保留、不推进、不重复生成
        out2 = self.run_gate()
        self.assert_kept_pending(local)
        self.assertIn("待核对", out2["message"])
        self.assertEqual(FakeCtx.moves, [])

    def test_untrusted_snapshot_keeps_local_no_confirm(self):
        self.make_share_eps({1: "EXTERNAL", 2: "OWNCODE"})
        local = self.make_local_eps()
        self.seed_released(
            share_before=[{"eps": [[1, 1]], "movie": False,
                           "code": "EXTERNAL", "path": ""}],
            share_snapshot_ok=False)
        out = self.run_gate()
        self.assert_kept_pending(local)
        self.assertIn("待核对", out["message"])
        self.assertNotIn("OWNCODE",
                         self.ledger().get("own_share_codes", {}))

    def test_missing_snapshot_no_local_no_cleaned_write(self):
        self.make_share_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        self.seed_released()
        self.tv_item()
        out = self.run_gate()
        led = self.ledger()
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertEqual(led["released"]["999"].get("stage"), "submitted")
        self.assertIn("待核对", out["message"])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])

    def test_pending_move_missing_snapshot_intent_kept_no_dup(self):
        self.make_share_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        local = self.make_local_eps()
        self.seed_ledger({"pending_moves": {"999": {
            "name": NAME, "path": NAME,
            "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                     "tmdb_id": "11"}}}})
        self.tv_item()
        out = self.run_gate()
        led = self.ledger()
        self.assertIn("999", led.get("pending_moves", {}))
        self.assertNotIn("999", led.get("released", {}))
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertTrue((local / "Show.S01E01.strm").exists())
        self.assertIn("待核对", out["message"])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])


class DualCodeConflictPending(UnknownAttributionBase):
    def test_two_new_codes_trusted_before_keeps_and_no_dup(self):
        season = self.make_share_eps({1: "EXTERNAL"})
        (season / "Show.S01E02.HDR.strm").write_text(
            share_url("NEWONE", 2), encoding="utf-8")
        (season / "Show.S01E02.DV.strm").write_text(
            share_url("NEWTWO", 2), encoding="utf-8")
        local = self.make_local_eps()
        self.seed_released(
            share_before=[{"eps": [[1, 1]], "movie": False,
                           "code": "EXTERNAL", "path": ""}],
            share_snapshot_ok=True)
        self.tv_item()
        out = self.run_gate()
        self.assert_kept_pending(local)
        self.assertIn("待核对", out["message"])
        led = self.ledger()
        self.assertNotIn("NEWONE", led.get("own_share_codes", {}))
        self.assertNotIn("NEWTWO", led.get("own_share_codes", {}))
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])

    def test_two_new_codes_trusted_empty_before_not_own(self):
        season = self.make_share_eps({1: "NEWONE", 2: "NEWONE"})
        (season / "Show.S01E01.DV.strm").write_text(
            share_url("NEWTWO", 1), encoding="utf-8")
        (season / "Show.S01E02.DV.strm").write_text(
            share_url("NEWTWO", 2), encoding="utf-8")
        local = self.make_local_eps()
        self.seed_released(share_before=[], share_snapshot_ok=True)
        self.tv_item()
        out = self.run_gate()
        self.assert_kept_pending(local)
        self.assertIn("待核对", out["message"])
        led = self.ledger()
        self.assertNotIn("NEWONE", led.get("own_share_codes", {}))
        self.assertNotIn("NEWTWO", led.get("own_share_codes", {}))
        self.assertEqual(FakeCtx.moves, [])


class LegacyUnknownPending(UnknownAttributionBase):
    def test_legacy_no_stage_unknown_code_keeps_no_dup(self):
        self.make_share_eps({1: "WHATEVER", 2: "WHATEVER"})
        local = self.make_local_eps()
        self.seed_released(stage=None)  # 旧账本无 stage/无快照/无自有码
        self.tv_item()
        out = self.run_gate()
        self.assert_kept_pending(local, stage=None)
        self.assertIn("待核对", out["message"])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])

    def test_legacy_confirmed_unknown_code_not_cleaned(self):
        # 历史已写 confirmed 的旧账本：不清理、不再推进 cleaned
        self.make_share_eps({1: "WHATEVER", 2: "WHATEVER"})
        local = self.make_local_eps()
        self.seed_released(stage="confirmed")
        out = self.run_gate()
        led = self.ledger()
        self.assertTrue((local / "Show.S01E01.strm").exists())
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertEqual(led["released"]["999"].get("stage"), "confirmed")
        self.assertIn("待核对", out["message"])

    def test_verified_own_full_still_cleans_despite_missing_snapshot(self):
        # 已核实自有码全覆盖：归属已知，不误拦
        self.make_share_eps({1: "OWNCODE", 2: "OWNCODE"})
        local = self.make_local_eps()
        rec = {"name": NAME, "path": NAME, "stage": "submitted",
               "own_codes": ["OWNCODE"],
               "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                        "tmdb_id": "11"}}
        self.seed_ledger({"released": {"999": rec},
                          "own_share_codes": {"OWNCODE": {
                              "name": NAME, "tmdb_id": "11"}}})
        self.run_gate()
        self.assertFalse(local.exists())
        self.assertIn("999", self.ledger().get("cleaned_local", {}))

    def test_self_priority_off_legacy_coverage_still_cleans(self):
        # 关自有优先=旧口径按覆盖清理，不被未知归属拦
        self.make_share_eps({1: "EXTERNAL", 2: "EXTERNAL"})
        local = self.make_local_eps()
        self.seed_released()
        self.run_gate(self_share_priority=False)
        self.assertFalse(local.exists())
        self.assertIn("999", self.ledger().get("cleaned_local", {}))


class CombinedWaitingExternalBackup(UnknownAttributionBase):
    def setUp(self):
        super().setUp()
        self._orig_snap = plugin._share_snap_files
        self.snap_eps = (1, 2)  # 自有清单缺 E03，合并集等待期
        plugin._share_snap_files = lambda ctx, code, rc: [
            {"fid": 200 + e, "sha": "b" * 40, "s": 2000,
             "n": "Show.S01E%02d.mkv" % e} for e in self.snap_eps]
        self.season = self.share_root / NAME / "Season 1"
        self.season.mkdir(parents=True)
        (self.season / "Show.S01E01-E03.strm").write_text(
            share_url("EXTERNAL", 1), encoding="utf-8")
        (self.season / "Show.S01E01-E03.zh.srt").write_text(
            "third sub", encoding="utf-8")
        (self.season / "Show.S01E01.HDR.strm").write_text(
            share_url("OWNCODE", 1), encoding="utf-8")
        self.local = self.make_local_eps((1, 2, 3))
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

    def backups(self, name):
        root = self.data_dir / "backup-self-share"
        return sorted(root.rglob(name)) if root.exists() else []

    def test_waiting_combined_backed_up_outside_library_once(self):
        out = self.run_gate()
        self.assertFalse((self.season / "Show.S01E01-E03.strm").exists())
        self.assertTrue((self.season / "Show.S01E01.HDR.strm").exists())
        self.assertTrue((self.season / "Show.S01E01-E03.zh.srt").exists())
        self.assertTrue(self.local.exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))
        self.assertEqual(
            self.ledger()["released"]["999"].get("stage"), "submitted")
        # 库外备份：合并集 strm+专属字幕已备到插件数据目录
        bk = self.backups("Show.S01E01-E03.strm")
        self.assertEqual(len(bk), 1, bk)
        self.assertIn("/play115share/EXTERNAL/", bk[0].read_text())
        self.assertEqual(len(self.backups("Show.S01E01-E03.zh.srt")), 1)
        self.assertIn("库外备份", out["message"])
        # 等待期第二轮不重复堆备份
        self.run_gate()
        self.assertEqual(len(self.backups("Show.S01E01-E03.strm")), 1)
        self.assertEqual(len(self.backups("Show.S01E01-E03.zh.srt")), 1)
        # 清单补齐后拆集完成，本地才清理
        self.snap_eps = (1, 2, 3)
        self.run_gate()
        self.assertFalse((self.season / "Show.S01E01-E03.strm").exists())
        self.assertIn("999", self.ledger().get("cleaned_local", {}))

    def test_bad_backup_keeps_link_and_local(self):
        old = self.season / "Show.S01E01-E03.strm"
        with patch.object(plugin.shutil, "copy2",
                          side_effect=lambda src, dst: dst.write_bytes(b"bad copy")):
            out = self.run_gate()
        self.assertIn("备份校验失败", out["message"])
        self.assertIn("/EXTERNAL/", old.read_text())
        self.assertTrue(self.local.exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))
        self.run_gate()
        self.assertFalse(old.exists())

    def test_changed_during_backup_keeps_replacement(self):
        old = self.season / "Show.S01E01-E03.strm"
        backup = plugin._backup_files_outside
        def replace(*args):
            result = backup(*args)
            old.write_text(share_url("OWNCODE", 11), encoding="utf-8")
            return result
        with patch.object(plugin, "_backup_files_outside", side_effect=replace):
            self.run_gate()
        self.assertIn("/OWNCODE/", old.read_text())
        self.assertTrue(self.local.exists())

    def test_timeout_preserves_pending_episodes_until_next_check(self):
        with patch.object(plugin, "_share_snap_files", side_effect=TimeoutError):
            self.run_gate()
        self.assertFalse((self.season / "Show.S01E01-E03.strm").exists())
        self.assertTrue(self.local.exists())
        self.snap_eps = (1, 2, 3)
        self.run_gate()
        for e in self.snap_eps:
            self.assertIn("/OWNCODE/", (self.season / ("Show.S01E%02d.strm" % e)).read_text())
        self.assertNotIn("pending_rebuild_eps", self.ledger()["released"]["999"])


class Review1Edges(UnknownAttributionBase):
    def test_dual_codes_unequal_coverage_still_conflict(self):
        # 双码覆盖多寡不作归属依据：一个全集一个单集同样待核对
        season = self.make_share_eps({1: "EXTERNAL"})
        (season / "Show.S01E01.HDR.strm").write_text(
            share_url("NEWONE", 1), encoding="utf-8")
        (season / "Show.S01E02.HDR.strm").write_text(
            share_url("NEWONE", 2), encoding="utf-8")
        (season / "Show.S01E02.DV.strm").write_text(
            share_url("NEWTWO", 2), encoding="utf-8")
        local = self.make_local_eps()
        self.seed_released(
            share_before=[{"eps": [[1, 1]], "movie": False,
                           "code": "EXTERNAL", "path": ""}],
            share_snapshot_ok=True)
        out = self.run_gate()
        self.assert_kept_pending(local)
        self.assertIn("双码冲突待核对", out["message"])
        led = self.ledger()
        self.assertNotIn("NEWONE", led.get("own_share_codes", {}))
        self.assertNotIn("NEWTWO", led.get("own_share_codes", {}))

    def test_missing_snapshot_movie_keeps_local(self):
        share = self.share_root / NAME
        share.mkdir(parents=True)
        (share / "Movie.strm").write_text(
            "http://x/play115share/EXTERNAL/rc/1/%s/1000/Movie.mkv"
            % ("a" * 40), encoding="utf-8")
        local = self.local_root / NAME
        local.mkdir(parents=True)
        (local / "Movie.strm").write_text(
            "http://x/play115/1", encoding="utf-8")
        self.seed_ledger({"released": {"999": {
            "name": NAME, "path": NAME, "stage": "submitted",
            "info": {"eps": [], "type": "电影", "tmdb_id": "11"}}}})
        out = self.run_gate()
        self.assertTrue((local / "Movie.strm").exists())
        led = self.ledger()
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertEqual(led["released"]["999"].get("stage"), "submitted")
        self.assertIn("待核对", out["message"])

    def test_legacy_no_info_unknown_code_keeps_local(self):
        # 旧账本无 info/季集：以本地集号为目标仍判归属未知
        self.make_share_eps({1: "WHATEVER", 2: "WHATEVER"})
        local = self.make_local_eps()
        self.seed_ledger({"released": {"999": {
            "name": NAME, "path": NAME}}})
        out = self.run_gate()
        self.assertTrue((local / "Show.S01E01.strm").exists())
        led = self.ledger()
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertNotIn(led["released"]["999"].get("stage"),
                         ("confirmed", "cleaned"))
        self.assertIn("待核对", out["message"])

    def test_missing_snapshot_combined_backed_up_outside(self):
        season = self.share_root / NAME / "Season 1"
        season.mkdir(parents=True)
        (season / "Show.S01E01-E02.strm").write_text(
            share_url("EXTERNAL", 1), encoding="utf-8")
        (season / "Show.S01E01-E02.zh.srt").write_text(
            "third sub", encoding="utf-8")
        local = self.make_local_eps()
        self.seed_released()  # 缺快照，合并集归属未知等待核对
        out = self.run_gate()
        self.assert_kept_pending(local)
        self.assertTrue((season / "Show.S01E01-E02.strm").exists())
        bk = list((self.data_dir / "backup-self-share").rglob(
            "Show.S01E01-E02.strm"))
        self.assertEqual(len(bk), 1, bk)
        self.assertIn("库外备份", out["message"])

    def test_own_partial_before_new_generation_not_blocked(self):
        # 补集正常路径：快照前自有E01+第三方E02，本体生成新码全集，
        # 不因已有自有码误判双码，替换后本地清理、新码登记
        orig = plugin._share_snap_files
        plugin._share_snap_files = lambda ctx, code, rc: [
            {"fid": 200 + e, "sha": "b" * 40, "s": 2000,
             "n": "Show.S01E%02d.mkv" % e} for e in (1, 2)]
        try:
            season = self.make_share_eps({1: "OWNCODE", 2: "EXTERNAL"})
            (season / "Show.S01E01.HDR.strm").write_text(
                share_url("NEWCODE", 1), encoding="utf-8")
            (season / "Show.S01E02.HDR.strm").write_text(
                share_url("NEWCODE", 2), encoding="utf-8")
            local = self.make_local_eps()
            self.seed_ledger({
                "released": {"999": {
                    "name": NAME, "path": NAME, "stage": "submitted",
                    "info": {"eps": [[1, 1], [1, 2]], "type": "剧集",
                             "tmdb_id": "11"},
                    "share_before": [
                        {"eps": [[1, 1]], "movie": False,
                         "code": "OWNCODE", "path": ""},
                        {"eps": [[1, 2]], "movie": False,
                         "code": "EXTERNAL", "path": ""}],
                    "share_snapshot_ok": True}},
                "own_share_codes": {"OWNCODE": {
                    "name": NAME, "tmdb_id": "11"}}})
            self.run_gate()
        finally:
            plugin._share_snap_files = orig
        self.assertFalse(local.exists())
        self.assertIn("999", self.ledger().get("cleaned_local", {}))
        self.assertIn("NEWCODE",
                      self.ledger().get("own_share_codes", {}))


if __name__ == "__main__":
    unittest.main()
