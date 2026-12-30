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

    def test_long_receipt_does_not_enter_episode_or_price(self):
        msg = ("栖影·《广州风云》→115 网盘：来源栖影，候选4条，最新S01第33集"
               "（广州风云 (2026) 第1季 · E33 1080p SDR）1080p 2分 分享者小满"
               " 已有S01第30集、第30集 上限10分 已解锁转存：115转存成功：目录 123456789")
        st = plugin._run_stats(msg)
        row = st["rows"][0]
        self.assertEqual(st["summary"], "《广州风云》转存 S01E33 · 2分")
        self.assertEqual((row["have"], row["latest"], row["sharer"]), ("S01E30","S01E33","小满"))
        self.assertIn("123456789", row["receipt"])
        ended = plugin._run_stats(msg + "；已完结，自动停止追更")
        self.assertEqual(ended["rows"][0], row)
        self.assertEqual(ended["summary"], st["summary"])

    def test_combined_history_renders_one_row_and_pages_candidates(self):
        js = (root / "page.js").read_text(encoding="utf-8")
        code = js[js.index("const esc ="):js.index("const READ_ACTIONS")]
        code += js[js.index("function histAt"):js.index("function resourceLedgerHtml")]
        code += """
const assert = require('node:assert/strict');
const data = {subs:[{title:'甲', id:17}]}, histSub=null, histCandExpanded=new Set();
const it = {kind:'chase',at:1000,stats:{titles:['甲'], rows:[
  {title:'甲', source:'栖影', target:'115 网盘', result:'转存 S01E33', candidates:4, points:5,
   receipt:'目录 12345', latest:'S01E33'}]}};
const body = {kind:'body',id:3,subscription_id:'17',at:999,title:'本体检查',
  details:Array(40).fill({source:'Re0',status:'已跳过',title:'<img>'})};
const ledger = {kind:'ledger',at:1001,title:'订阅 #17',ledger:{subscription_id:17,
  target:'115',season:1,episode:33,transferred:true,charge:'实扣 2 分',quality:'1080p'}};
const rounds = expandHistByTitle(mergeHistRounds([it,body,ledger]));
assert.equal(rounds.length,1);
assert.equal(rounds[0]._onlyTitle,'甲');
const html = histDetail(rounds[0],{}, {}, 'key');
assert(!html.includes('待转存') && !html.includes('<img>'));
assert(html.includes('实扣 2 分') && html.includes('1080p'));
assert.equal((html.match(/<tr hidden>/g)||[]).length,35);
assert(html.includes('1 / 8') && html.includes('回执与备注'));
assert.deepEqual(histTitlesOf({kind:'body',title:'订阅 #29',subscription_id:29}),[]);
"""
        subprocess.run(["node", "-"], input=code, encoding="utf-8", check=True)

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
