"""v0.3.39 中转一项不卡整轮：已知项目扫描中继续判定放行；
账本外项目零移动零删除但判定照常；单轮时间预算到点下轮继续、账本落盘。"""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import GateTest, FakeCtx, plugin, dir_item

ROOT = Path(__file__).resolve().parents[1]


class TestTransitNonBlocking(GateTest):
    def setUp(self):
        super().setUp()
        self.share_root = Path(self.tmp.name) / "分享影视库"
        self.share_root.mkdir()
        self._orig_share_roots = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: [self.share_root]

    def tearDown(self):
        plugin.share_roots = self._orig_share_roots
        super().tearDown()

    def test_known_transit_busy_still_judges_and_releases(self):
        # 中转里已有已知项目在扫描（刚触发过），新片目照常判定+放行，不等它
        self.tv_item()
        FakeCtx.tree["200"] = [dir_item("旧剧 (2024) {tmdb-22}", "202")]
        self.seed_ledger({
            "last_trigger": int(time.time()),
            "released": {"202": {"name": "旧剧 (2024) {tmdb-22}",
                                 "path": "旧剧 (2024) {tmdb-22}",
                                 "stage": "submitted"}}})
        out = self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertIn("继续判定放行", out["message"])
        self.assertIn("101", self.ledger().get("released", {}))

    def test_unknown_transit_holds_moves_but_judges(self):
        # 账本外项目：零移动零删除，但判定进缓存；清掉后下轮直接放行
        self.tv_item()
        FakeCtx.tree["200"] = [dir_item("账本外片目 {tmdb-77}", "777")]
        self.seed_ledger({"last_trigger": int(time.time())})
        out = self.run_gate()
        self.assertIn("账本外", out["message"])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        cache = self.ledger().get("judge_cache", {})
        self.assertEqual(cache.get("101", {}).get("result"), "ok")
        FakeCtx.tree["200"] = []
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_round_budget_exhausted_saves_and_defers(self):
        # 时间预算已到：不移动不删除，账本落盘（last_check 更新），下轮再试
        self.tv_item()
        orig = plugin.ROUND_BUDGET_SECONDS
        plugin.ROUND_BUDGET_SECONDS = -1
        try:
            out = self.run_gate()
        finally:
            plugin.ROUND_BUDGET_SECONDS = orig
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertIn("时间预算", out["message"])
        self.assertGreater(self.ledger().get("last_check", 0), 0)

    def test_version_aligned(self):
        meta = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertRegex(meta["version"], r"^\d+\.\d+\.\d+$")
        self.assertIn(f'v{meta["version"]}', readme.splitlines()[0])
        self.assertIn("- v0.3.39 中转一项不卡整轮", readme)
        src = (ROOT / "plugin.py").read_text(encoding="utf-8")
        self.assertIn(f'__version__ = "{meta["version"]}"', src)


if __name__ == "__main__":
    unittest.main()
