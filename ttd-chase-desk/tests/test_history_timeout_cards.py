"""Use the page's JS with actual per-run statistics, including multi-title runs."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest


root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("chase", root / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def summaries(message):
    stats = plugin._run_stats(message)
    js = (root / "page.js").read_text(encoding="utf-8")
    functions = js[js.index("function histAt"):js.index("function histTable")]
    script = "const data = {subs:[]}; let histSub=null;\n" + functions + """
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const cards = expandHistByTitle(mergeHistRounds([input]));
console.log(JSON.stringify(Object.fromEntries(cards.map(c => [c._onlyTitle, histSummary(c)]))));
"""
    item = {"kind": "chase", "at": 1000, "stats": stats,
            "status": plugin._history_status(message), "message": message}
    result = subprocess.run(["node", "-e", script], check=True,
                            input=json.dumps(item), capture_output=True, encoding="utf-8")
    return json.loads(result.stdout)


class TestTimeoutCards(unittest.TestCase):
    row = "Re0·《甲》→115网盘：来源Re0，候选3条；无新集，跳过"

    def test_per_title_filter_and_points(self):
        js = (root / "page.js").read_text(encoding="utf-8")
        code = js[js.index("function histAt"):js.index("function histTable")]
        code += """
const assert = require('node:assert/strict');
const data = {subs:[]};
let histSub = null;
const it = {kind:'chase', changed:true, stats:{titles:['甲','乙'], rows:[
  {title:'甲', result:'转存 S01E03'}, {title:'乙', result:'无新集'}]}};
assert.deepEqual(expandHistByTitle([it]).map(c => c.changed), [true, false]);
histSub = {title:'乙'};
assert.equal(expandHistByTitle([it])[0].changed, false);
const done = {status:'已转存', actual_points:2};
assert.equal(receiptSummary([done, {status:'已跳过', points_num:9}]), '实扣 2 分');
assert.equal(receiptSummary([done, {status:'已转存'}]), '实扣 2 分 · 部分未确认');
assert.equal(receiptSummary([{status:'已转存', actual_points:0}]), '实扣 0 分');
"""
        subprocess.run(["node", "-"], input=code, encoding="utf-8", check=True)

    def test_same_episode_on_two_disks_show_once(self):
        row = self.row.replace('无新集，跳过', '已转存第3集，0分')
        card = summaries(row + '\n' + row.replace('115网盘', '光鸭网盘'))['甲']
        self.assertEqual(card.count('转存'), 1, card)

    def test_only_affected_title_marked(self):
        for note in ("盘搜·《甲》跳过：查询超时，已跳过该路",
                     "《甲》Re0查询超时，已跳过该路",
                     "栖影·甲 跳过：查询超时，已跳过该路"):
            with self.subTest(note=note):
                result = summaries("\n".join([
                    self.row, self.row.replace("甲", "乙"), note,
                    "盘搜查询超时，已跳过该路"]))
                self.assertIn("未查全", result["甲"])
                self.assertNotIn("无新集", result["甲"])
                self.assertEqual(result["乙"], "无新集 · 候选3 · 0分")

    def test_legacy_summary_and_timeout_without_candidate_row(self):
        self.assertIn("未查全", summaries(self.row + "\n盘搜查询超时，已跳过该路")["甲"])
        result = summaries(self.row + "\n聚影·《乙》跳过：查询超时，已跳过该路")
        self.assertIn("未查全", result["乙"])
        self.assertNotIn("未查全", result["甲"])

    def test_timeout_does_not_hide_success_or_failure(self):
        for line, label in [("已转存第3集，0分", "转存"), ("转存失败", "检查失败")]:
            card = summaries(self.row.replace("无新集，跳过", line)
                             + "\n盘搜·《甲》跳过：查询超时，已跳过该路")["甲"]
            self.assertIn(label, card)
            self.assertIn("未查全", card)
