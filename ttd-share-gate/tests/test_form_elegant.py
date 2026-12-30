# -*- coding: utf-8 -*-
"""侧栏前端优雅化静态断言：toggle/sticky 操作条/令牌胶囊，功能语义不变。"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "page.js").read_text(encoding="utf-8")
CSS = (ROOT / "page.css").read_text(encoding="utf-8")
HTML = (ROOT / "page.html").read_text(encoding="utf-8")
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
CONFIG = json.loads(re.search(r"const CONFIG = (\{.*?\});\nconst root",
                              JS, re.S).group(1))


class TestFormElegant(unittest.TestCase):
    def test_toggle_keeps_checkbox_semantics(self):
        self.assertIn('class="sp-toggle"><input type="checkbox" id="f-', JS)
        self.assertIn("out[f.name] = el.checked", JS)
        self.assertIn(".sp-toggle input:checked + .sp-track{background:#34c759}", CSS)
        self.assertIn("translateX(20px)", CSS)
        self.assertIn("prefers-reduced-motion", CSS)

    def test_sticky_action_bar_and_focus(self):
        self.assertRegex(CSS, r"\.sp-btns\{position:sticky;bottom:12px")
        self.assertIn("backdrop-filter:blur(14px)", CSS)
        self.assertIn(".sp-btn:focus-visible", CSS)
        # 按钮与动作不变：保存 + 立即检查(saveFirst) + 查看记录
        self.assertIn('id="sp-save"', HTML)
        self.assertEqual([(b["action"], b.get("saveFirst", False))
                          for b in CONFIG["buttons"]],
                         [("run_now", True), ("records", False)])

    def test_token_only_annotated_in_sidebar(self):
        self.assertNotIn("token", [f["name"] for f in CONFIG["fields"]])
        self.assertIn("sp-pill", JS)
        self.assertIn("只在实用工具填，侧栏不改。", JS)
        token = [i for i in MANIFEST["inputs"] if i["name"] == "token"][0]
        self.assertEqual(token["type"], "password")
        self.assertEqual(token["default"], "")

    def test_name_version_fullscreen_unchanged(self):
        self.assertRegex(MANIFEST["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(MANIFEST["sidebar"]["label"], "守门分享")
        self.assertIn("<h1>守门分享</h1>", HTML)
        self.assertIn("max-width:none", CSS)
        self.assertIn("min-height:100dvh", CSS)


if __name__ == "__main__":
    unittest.main()
