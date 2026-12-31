"""时间线展示必须保留真实回执和本地日期，不把本体状态当成多笔转存。"""
import subprocess
import unittest

from test_v201_history import ROOT, view


class TestTimeline(unittest.TestCase):
    def test_shared_host_status_is_not_a_transfer_count(self):
        row = {"title": "示例", "target": "115", "result": "本体已转", "source": "本体"}
        item = {"kind": "chase", "stats": {
            "titles": ["示例"], "rows": [row, row], "timeout_titles": ["示例"]}}
        [v] = view(item)
        self.assertEqual(v["label"], "已转存")
        self.assertEqual(v["issue"], "部分来源超时")
        self.assertTrue(v["attention"])
        self.assertNotIn("笔", v["meta"])
        item["mergedBody"] = [{"details": [
            {"status": "已转存", "episode": "S01E01", "source": "Re0"},
            {"status": "已转存", "episode": "S01E02", "source": "Re0"}]}]
        [v] = view(item)
        self.assertIn("2 笔", v["meta"])
        self.assertEqual(v["episode"], "S01E01、S01E02")

    def test_no_update_keeps_source_detail(self):
        rows = [{"title": "示例", "result": "无新集", "source": s, "candidates": 3}
                for s in ["Re0", "栖影"]]
        [v] = view({"kind": "chase", "stats": {"titles": ["示例"], "rows": rows}})
        self.assertEqual(v["hint"], "6 条候选")
        self.assertIn("2 个来源", v["meta"])

    def test_date_break_year_midnight_and_missing_time(self):
        js = (ROOT / "page.js").read_text(encoding="utf-8")
        code = js[js.index("function histAt"):js.index("function histTitlesOf")]
        code += js[js.index("function historyStamp"):js.index("function renderHistory")]
        code += """
const assert = require('node:assert/strict');
const midnight = new Date(2027,0,1,0,0,0).valueOf();
for (const t of [midnight, midnight/1000, new Date(midnight).toISOString()]) {
  assert.deepEqual(historyStamp(t,2027), {day:'1月1日',clock:'00:00'});
}
assert.deepEqual(historyStamp(midnight-1000,2027), {day:'2026年12月31日',clock:'23:59'});
assert.deepEqual(historyStamp(null,2027), {day:'日期未知',clock:'—'});
"""
        subprocess.run(["node", "-e", code], check=True)
