# -*- coding: utf-8 -*-
"""v1.2.6：Key 侧栏隐藏只实用工具填；/juying 指令声明同步。"""
import json, re, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT/"page.js").read_text(encoding="utf-8")
MANIFEST = json.loads((ROOT/"plugin.json").read_text(encoding="utf-8"))
CONFIG = json.loads(re.search(r"const CONFIG = (\{.*?\});\nconst root", JS, re.S).group(1))
class T(unittest.TestCase):
    def test_no_key_field_sidebar(self):
        names={f["name"] for f in CONFIG["fields"]}
        self.assertNotIn("api_key", names); self.assertNotIn("ttd_token", names)
        self.assertNotIn("f-api_key", JS)
        self.assertIn("实用工具填写聚影 API Key", JS)
    def test_key_only_utility_input(self):
        inputs={i["name"]:i for i in MANIFEST["inputs"]}
        self.assertEqual(inputs["api_key"]["type"],"password")
        self.assertFalse(inputs["api_key"]["required"])
        self.assertEqual(inputs["api_key"]["default"],"")
        self.assertNotIn("api_key", MANIFEST["settings_section"]["fields"])
    def test_juying_command_declared(self):
        ms=MANIFEST["media_sources"][0]
        self.assertEqual(ms["commands"],[{"command":"juying","label":"聚影搜索"}])
        self.assertTrue(ms["resolve"]); self.assertTrue(ms["search"])
if __name__=="__main__": unittest.main()
