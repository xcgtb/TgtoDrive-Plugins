# -*- coding: utf-8 -*-
"""表单优雅交互静态断言：toggle/segmented/sticky 保存条/校验/plugin.json。"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "page.js").read_text(encoding="utf-8")
CSS = (ROOT / "page.css").read_text(encoding="utf-8")
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
CONFIG = json.loads(re.search(r"const CONFIG = (\{.*?\});\nconst root",
                              JS, re.S).group(1))


def ui_components(comps=None):
    out = []
    for c in (MANIFEST.get("ui") or {}).get("components", []) if comps is None else comps:
        out.append(c)
        out += ui_components(c.get("children") or [])
    return out


class TestFormElegant(unittest.TestCase):
    def test_toggle_keeps_checkbox_semantics(self):
        self.assertIn('class="sp-toggle"><input type="checkbox" id="f-', JS)
        self.assertIn("out[f.name] = el.checked", JS)
        self.assertIn(".sp-toggle input:checked + .sp-track{background:#34c759}", CSS)
        self.assertIn("translateX(20px)", CSS)

    def test_segmented_keeps_hidden_value(self):
        self.assertIn("f.options.length <= 3", JS)
        self.assertIn('<input type="hidden" id="f-', JS)
        self.assertIn('role="radiogroup"', JS)
        self.assertIn("out[f.name] = el.value", JS)  # collect() 读值不变
        self.assertIn(".sp-seg-btn.active", CSS)
        seg = [f for f in CONFIG["fields"] if f["type"] == "select"]
        self.assertTrue(seg and all(len(f["options"]) <= 3 for f in seg))

    def test_sticky_save_bar_dirty_only(self):
        self.assertRegex(CSS, r"\.sp-btns\{position:sticky;bottom:12px")
        self.assertIn("'已保存'", JS)
        self.assertIn("'保存改动'", JS)
        self.assertIn("btn.disabled = busyFlag || !loaded || loadFailed", JS)
        self.assertIn("banner(r.message || '设置已保存', 'ok', true)", JS)  # 短提示

    def test_sidebar_key_is_write_only(self):
        fields = {f["name"]: f for f in CONFIG["fields"]}
        self.assertEqual(fields["api_key"]["type"], "password")
        self.assertFalse(fields["api_key"].get("required"))
        self.assertIn('<input type="password"', JS)
        self.assertIn("keyInput.value = ''", JS)
        self.assertNotIn("ttd_token", fields)
        self.assertNotIn("data-eye", JS)
        self.assertNotIn("clear_", JS)
        self.assertNotIn("•", JS)

    def test_inline_validation(self):
        fields = {f["name"]: f for f in CONFIG["fields"]}
        self.assertEqual(fields["checkin_time"]["validate"], "hhmm")
        self.assertIn(r"/^([01]?\d|2[0-3]):[0-5]\d$/", JS)
        self.assertIn("focusField(err.name)", JS)
        self.assertIn("e.isValidation = true", JS)

    def test_manifest_ui_no_action_field_grid(self):
        self.assertRegex(MANIFEST["version"], r"^\d+\.\d+\.\d+$")
        comps = ui_components()
        field_names = [c["name"] for c in comps if c.get("type") == "field"]
        self.assertNotIn("action", field_names)  # 按钮已覆盖
        self.assertIn("action", {i["name"] for i in MANIFEST["inputs"]})  # 定义保留
        self.assertTrue(any(c.get("type") == "grid" and c.get("columns") == 2
                            for c in comps))
        for c in comps:
            if c.get("type") in ("alert", "text"):
                self.assertLessEqual(len(c["text"]), 40, c["text"])
                self.assertLessEqual(c["text"].count("。"), 1, c["text"])

    def test_labels_help_short_and_synced(self):
        inputs = {i["name"]: i for i in MANIFEST["inputs"]}
        for i in MANIFEST["inputs"]:
            self.assertLessEqual(len(i.get("help") or ""), 24, i["name"])
        for f in CONFIG["fields"]:
            self.assertEqual(f["label"], inputs[f["name"]]["label"], f["name"])
            self.assertEqual(f.get("help"), inputs[f["name"]].get("help"), f["name"])
            if f["type"] == "select":
                self.assertEqual(f["options"], inputs[f["name"]]["options"])


if __name__ == "__main__":
    unittest.main()
