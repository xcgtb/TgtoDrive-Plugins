"""使用真实追更结果格式和页面函数校验每剧、每轮的分类。"""
import json
import subprocess
import unittest

from test_v200_history_rounds import ROOT, plugin


def view(item):
    js = (ROOT / "page.js").read_text(encoding="utf-8")
    code = js[js.index("const esc ="):js.index("const READ_ACTIONS")]
    code += js[js.index("function histAt"):js.index("function histTable")]
    code += js[js.index("function historyOutcome"):js.index("function renderHistory")]
    code += """
const histSub = null, data = {subs: []};
const item = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(expandHistByTitle([item]).map(historyOutcome)));
"""
    result = subprocess.run(["node", "-e", code], check=True,
                            input=json.dumps(item), text=True,
                            capture_output=True, encoding="utf-8")
    return json.loads(result.stdout)


class TestHistory(unittest.TestCase):
    def test_pending_receipt_is_not_a_success_or_quiet_round(self):
        msg = ("Re0·《甲》→115 网盘：候选1条；盘搜S01E20转存待核对，请查看资源账本\n"
               "盘搜·《甲》→115 网盘：候选2条；盘搜S01E20转存待核对，请查看资源账本")
        stats = plugin._run_stats(msg)
        self.assertEqual(stats["transferred"], 0)
        self.assertEqual([r["source"] for r in stats["rows"]
                          if r["result"] == "待核对"], ["盘搜"])
        [result] = view({"kind": "chase", "stats": stats})
        self.assertTrue(result["attention"])
        self.assertFalse(result["done"])
        self.assertFalse(result["quiet"])
        self.assertEqual(result["label"], "转存待核对")

    def test_shared_receipt_preserves_all_actions_without_double_count(self):
        result = ("聚影已转存S01E02（补缺口第2集），2分（实扣，报价3分）：成功；"
                  "盘搜已离线提交到115S01E08，0分：已提交")
        msg = f"""Re0·《甲》→115 网盘：候选4条；{result}
聚影·《甲》→115 网盘：候选3条；{result}
盘搜·《甲》→115 网盘：候选1条；无新集，跳过"""
        st = plugin._run_stats(msg)
        self.assertEqual((st["transferred"], st["points_spent"], st["candidates"]), (2, 2, 8))
        a, b, other = st["rows"]
        self.assertEqual((a["source"], a["result"], a["actual"], a["gap_fill"]),
                         ("聚影", "转存 S01E02", True, True))
        self.assertEqual((b["source"], b["result"], b["offline"]),
                         ("盘搜", "转存 S01E08", True))
        self.assertEqual(other["points"], 0)
        [v] = view({"kind": "chase", "stats": st})
        self.assertEqual(v["episode"], "S01E02、S01E08")
        self.assertNotIn("Re0", v["meta"])

    def test_partial_success_only_flags_affected_title(self):
        st = plugin._run_stats("""Re0·《甲》→115 网盘：候选4条；无新集，跳过
顺位兜底·《乙》→115 网盘：聚影已转存S01E04（补缺口第4集），2分（实扣，报价3分）：成功
栖影·《乙》查询超时""")
        a, b = view({"kind": "chase", "status": "partial", "stats": st})
        self.assertTrue(a["quiet"])
        self.assertFalse(a["attention"])
        self.assertTrue(b["done"] and b["attention"])
        self.assertEqual(b["label"], "已补集")
        self.assertIn("实扣 2 分", b["meta"])

    def test_pending_and_old_receipts(self):
        [v] = view({"kind": "chase", "stats": {"titles": ["甲"], "rows": [
            {"title": "甲", "result": "本体处理中", "source": "本体"}]}})
        self.assertTrue(v["attention"])
        self.assertFalse(v["done"] or v["quiet"])
        [v] = view({"kind": "body", "title": "甲", "details": [
            {"status": "已转存（其他轮次）", "source": "Re0"}]})
        self.assertFalse(v["done"])

    def test_offline_target_is_not_part_of_episode(self):
        st = plugin._run_stats("聚影·《甲》→光鸭云盘：候选1条；聚影已离线提交到guangyaS02E08，1分（报价，实扣未确认）：已提交")
        [v] = view({"kind": "chase", "stats": st})
        self.assertEqual((v["label"], v["episode"]), ("已提交离线", "S02E08"))
        self.assertIn("预计 1 分", v["meta"])
