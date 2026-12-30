# -*- coding: utf-8 -*-
"""v1.2.11：/juying 菜单同步靠站点机器人开关（默认关），提示写清路径。"""
import json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
class T(unittest.TestCase):
    def test_hint_in_sidebar_and_utility(self):
        html=(ROOT/"page.html").read_text(encoding="utf-8")
        self.assertIn("sp-bot-hint", html)
        self.assertIn("消息识别", html); self.assertIn("开启机器人并保存", html)
        m=json.loads((ROOT/"plugin.json").read_text(encoding="utf-8"))
        texts=[c.get("text","") for c in m["ui"]["components"]]
        self.assertTrue(any("/juying 默认关" in x and "消息识别开机器人保存同步" in x for x in texts))
        ms=m["media_sources"][0]
        self.assertEqual(ms["commands"],[{"command":"juying","label":"聚影搜索"}])
    def test_version_aligned(self):
        m=json.loads((ROOT/"plugin.json").read_text(encoding="utf-8"))
        self.assertIn("v"+m["version"], (ROOT/"README.md").read_text(encoding="utf-8").splitlines()[0])
if __name__=="__main__": unittest.main()
