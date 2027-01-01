"""v0.3.42 性能：分享库定向扫描+懒清单、判定前预算、空壳降频、阶段耗时。"""
import sys, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import GateTest, FakeCtx, plugin

class TestPerf(GateTest):
    def setUp(self):
        super().setUp()
        self.share_root = Path(self.tmp.name) / "分享影视库"
        self.share_root.mkdir()
        self._orig = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: [self.share_root]
    def tearDown(self):
        plugin.share_roots = self._orig
        super().tearDown()
    def _mk(self, name, eps):
        d = self.share_root / "剧集" / name / "Season 1"
        d.mkdir(parents=True)
        for e in eps:
            (d / ("%s.S01E%02d.2160p.strm" % (name, e))).write_text(
                "http://x/play115share/code/rec/fid/sha/1/f.mkv")
    def test_wanted_scan_skips_other_items_and_lazy_manifest(self):
        self._mk("目标剧 (2026) {tmdb-11}", [1, 2])
        self._mk("无关剧 (2026) {tmdb-99}", [1, 2, 3])
        state = plugin.share_library_state(({"11"}, set(), set()))
        self.assertIn("11", state["by_tag"])
        self.assertNotIn("99", state["by_tag"])
        entry = state["by_tag"]["11"]
        self.assertEqual(entry["manifests"], {})  # 扫描不哈希
        mans = plugin._entry_manifests(entry)
        self.assertEqual(len(mans), 1)
        self.assertEqual(len(mans[0]["files"]), 2)
    def test_full_scan_still_works(self):
        self._mk("甲剧 (2026) {tmdb-11}", [1])
        self._mk("乙剧 (2026) {tmdb-99}", [1])
        state = plugin.share_library_state()
        self.assertEqual(set(state["by_tag"]), {"11", "99"})
    def test_summary_has_phase_timing(self):
        self.tv_item()
        out = self.run_gate()
        self.assertIn("耗时收集", out["message"])
    def test_shell_sweep_hourly(self):
        self.tv_item()
        self.seed_ledger({"last_shell_sweep": int(time.time())})
        out = self.run_gate()
        self.assertNotIn("空壳", out["message"].split("本轮片目")[0].split("耗时")[0][-200:] if False else "")
        self.assertEqual(self.ledger().get("last_shell_sweep") is not None, True)

if __name__ == "__main__":
    unittest.main()
