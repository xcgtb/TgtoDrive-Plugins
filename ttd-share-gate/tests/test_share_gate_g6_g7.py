"""守门插件 G6-G7 回归测试（分享确认/账本恢复/扫描规模）。

运行：python3 -m unittest discover -s ttd-share-gate/tests -v
不连接真实 TTD/115/Emby。
"""
import fcntl
import json
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import GateTest, FakeCtx, plugin, dir_item, file_item


class GateG6G7Test(GateTest):
    def setUp(self):
        super().setUp()
        self.share_root = Path(self.tmp.name) / "分享影视库"
        self.share_root.mkdir()
        self._orig_share_roots = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: [self.share_root]

    def tearDown(self):
        plugin.share_roots = self._orig_share_roots
        super().tearDown()

    def make_local(self, name):
        d = self.local_root / name
        d.mkdir(parents=True)
        (d / "a.strm").write_text("http://x/play115/1", encoding="utf-8")
        return d

    def make_share(self, name):
        d = self.share_root / name
        d.mkdir(parents=True)
        (d / "a.strm").write_text("http://x/play115share/1", encoding="utf-8")
        return d


class TestG6ShareConfirmation(GateG6G7Test):
    def test_trigger_success_false_not_recorded_as_triggered(self):
        self.tv_item()
        FakeCtx.trigger_result = {"success": False, "message": "拒绝"}
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertEqual(len(FakeCtx.triggers), 1)
        self.assertNotIn("已触发本体分享扫描", out["message"])
        led = self.ledger()
        self.assertEqual(led["released"]["101"].get("stage"), "moved")
        self.assertEqual(led.get("last_trigger", 0), 0)

    def test_trigger_timeout_keeps_moved_stage_and_recovers_next_round(self):
        self.tv_item()
        FakeCtx.trigger_result = TimeoutError("timed out")
        out = self.run_gate()  # 不应抛异常丢账本
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        led = self.ledger()
        self.assertEqual(led["released"]["101"].get("stage"), "moved")
        self.assertIn("触发", out["message"])
        # 下一轮：片目已在中转（模拟），超过900秒未触发则重新触发并记 submitted
        FakeCtx.tree["100"] = []
        FakeCtx.tree["200"] = [dir_item("某剧 (2024) {tmdb-11}", "101")]
        FakeCtx.trigger_result = {"success": True, "message": "ok"}
        self.run_gate()
        self.assertEqual(len(FakeCtx.triggers), 2)
        led = self.ledger()
        self.assertEqual(led["released"]["101"].get("stage"), "submitted")
        self.assertEqual(FakeCtx.moves, [FakeCtx.moves[0]])  # 不重复移动

    def test_target_empty_but_share_missing_keeps_ordinary_strm(self):
        name = "某片 {tmdb-5}"
        d = self.make_local(name)
        self.seed_ledger({"released": {"999": {
            "name": name, "path": name, "stage": "submitted",
            "time": "2026-12-27 00:00:00"}}})
        out = self.run_gate()
        self.assertTrue((d / "a.strm").exists())
        led = self.ledger()
        self.assertNotIn("999", led.get("cleaned_local", {}))
        self.assertIn("分享", out["message"])
        # 重复执行仍不删、不重复移动
        self.run_gate()
        self.assertTrue((d / "a.strm").exists())
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_share_confirmed_then_clean_local_once(self):
        name = "某片 {tmdb-5}"
        d = self.make_local(name)
        share = self.make_share(name)
        self.seed_ledger({"released": {"999": {
            "name": name, "path": name, "stage": "submitted",
            "time": "2026-12-27 00:00:00"}}})
        self.run_gate()
        self.assertFalse(d.exists())
        self.assertTrue((share / "a.strm").exists())  # 分享侧不碰
        led = self.ledger()
        self.assertIn("999", led.get("cleaned_local", {}))
        self.assertEqual(led["released"]["999"].get("stage"), "cleaned")
        self.run_gate()  # 重复执行不重复删
        self.assertTrue((share / "a.strm").exists())
        self.assertEqual(FakeCtx.deletes, [])

    def test_legacy_released_without_share_keeps_strm(self):
        # 旧账本无 stage：分享产物找不到时同样保留普通 strm
        name = "某片 {tmdb-5}"
        d = self.make_local(name)
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertTrue((d / "a.strm").exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))

    def test_legacy_released_no_local_dir_marked_cleaned(self):
        # 无本地目录可保护时直接标记已清，不每轮卡住
        name = "某片 {tmdb-5}"
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertIn("999", self.ledger().get("cleaned_local", {}))

    def test_unknown_item_in_target_warns(self):
        FakeCtx.tree["200"] = [dir_item("账本外片目 {tmdb-77}", "777")]
        self.seed_ledger({"last_trigger": int(time.time())})
        out = self.run_gate()
        self.assertIn("账本外", out["message"])
        self.assertEqual(FakeCtx.moves, [])

    def test_retrigger_success_false_not_claimed(self):
        name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["200"] = [dir_item(name, "101")]
        self.seed_ledger({
            "last_trigger": int(time.time()) - 1000,
            "released": {"101": {"name": name, "path": name, "stage": "moved"}}})
        FakeCtx.trigger_result = {"success": False, "message": "拒绝"}
        out = self.run_gate()
        self.assertEqual(len(FakeCtx.triggers), 1)
        self.assertNotIn("已重新触发", out["message"])
        led = self.ledger()
        self.assertEqual(led["released"]["101"].get("stage"), "moved")
        self.assertLess(led.get("last_trigger", 0), int(time.time()) - 900)


class TestG7Ledger(GateG6G7Test):
    def test_save_ledger_atomic_with_backup(self):
        ctx = FakeCtx(self.params(), {"data_dir": str(self.data_dir)})
        plugin.save_ledger(ctx, {"records": [{"name": "a"}], "released": {}})
        plugin.save_ledger(ctx, {"records": [{"name": "b"}], "released": {}})
        main = json.loads((self.data_dir / "ledger.json").read_text(encoding="utf-8"))
        bak = json.loads((self.data_dir / "ledger.json.bak").read_text(encoding="utf-8"))
        self.assertEqual(main["records"][0]["name"], "b")
        self.assertEqual(bak["records"][0]["name"], "a")
        leftovers = [p.name for p in self.data_dir.iterdir() if ".tmp." in p.name]
        self.assertEqual(leftovers, [])

    def test_corrupt_ledger_recovers_from_backup(self):
        name = "某片 {tmdb-5}"
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        (self.data_dir / "ledger.json.bak").write_text(
            (self.data_dir / "ledger.json").read_text(encoding="utf-8"),
            encoding="utf-8")
        (self.data_dir / "ledger.json").write_text("{损坏", encoding="utf-8")
        out = self.run_gate()
        self.assertIn("备份", out["message"])
        led = self.ledger()  # 主账本已修复为可解析
        self.assertIn("999", led.get("released", {}))

    def test_corrupt_ledger_without_backup_stops_round(self):
        self.tv_item()
        (self.data_dir / "ledger.json").write_text("{损坏", encoding="utf-8")
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertEqual(FakeCtx.triggers, [])
        self.assertIn("账本损坏", out["message"])
        # 损坏文件不被覆盖，留待人工恢复
        self.assertEqual((self.data_dir / "ledger.json").read_text(encoding="utf-8"),
                         "{损坏")

    def test_concurrent_run_skipped_by_lock(self):
        self.tv_item()
        lock_path = self.data_dir / "ledger.lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            out = self.run_gate()
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(FakeCtx.moves, [])
        self.assertIn("正在运行", out["message"])

    def test_move_intent_reconciled_when_found_in_target(self):
        # 上轮移动后中断：账本只有意图，片目已在中转 -> 补记 released，不重复移动
        name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["200"] = [dir_item(name, "101")]
        self.seed_ledger({
            "last_trigger": int(time.time()),
            "pending_moves": {"101": {"name": name, "path": name,
                                      "time": "2026-12-27 00:00:00"}}})
        self.run_gate()
        led = self.ledger()
        self.assertIn("101", led.get("released", {}))
        self.assertNotIn("101", led.get("pending_moves", {}))
        self.assertEqual(FakeCtx.moves, [])

    def test_move_intent_cleared_when_still_in_staging(self):
        # 意图在但片目还在监控目录（移动没发生）：清意图，正常判定放行一次
        self.tv_item()
        name = "某剧 (2024) {tmdb-11}"
        self.seed_ledger({"pending_moves": {"101": {
            "name": name, "path": name, "time": "2026-12-27 00:00:00"}}})
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        led = self.ledger()
        self.assertNotIn("101", led.get("pending_moves", {}))
        self.assertEqual(led["released"]["101"].get("stage"), "submitted")

    def test_move_exception_keeps_intent_no_crash(self):
        self.tv_item()
        FakeCtx.move_exc = TimeoutError("move timed out")
        out = self.run_gate()
        led = self.ledger()
        self.assertIn("101", led.get("pending_moves", {}))
        self.assertNotIn("101", led.get("released", {}))
        self.assertIn("未知", out["message"])


class TestG7ScanScale(GateG6G7Test):
    def test_collect_does_not_list_inside_tmdb_items(self):
        for i in range(100):
            cid = str(1000 + i)
            FakeCtx.tree["100"].append(dir_item("片%d {tmdb-%d}" % (i, 100 + i), cid))
            FakeCtx.tree[cid] = [file_item("Movie.mkv", cid + "1")]
        ctx = FakeCtx(self.params(), {"data_dir": str(self.data_dir)})
        units, stats = plugin.collect_units(ctx, "100", "影视媒体库",
                                            single_item=False, target_id="200")
        self.assertEqual(len(units), 100)
        # 收集阶段只列监控根目录，不逐个下钻 tmdb 片目
        self.assertEqual(ctx._list_counts, {"100": 1})

    def test_tmdb_item_with_tmdb_subdir_still_guarded_at_judge(self):
        FakeCtx.tree["100"] = [dir_item("合集 {tmdb-5}", "101")]
        FakeCtx.tree["101"] = [dir_item("子片 {tmdb-6}", "102")]
        FakeCtx.tree["102"] = [file_item("Movie.mkv", "1021")]
        FakeCtx.details[("movie", "5")] = {"title": "合集"}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])


if __name__ == "__main__":
    unittest.main()
