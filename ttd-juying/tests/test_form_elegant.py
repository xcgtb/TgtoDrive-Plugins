# -*- coding: utf-8 -*-
"""表单优雅交互静态断言：toggle/segmented/sticky 保存条/校验/plugin.json。"""
import json
import re
import subprocess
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

    def test_no_secret_fields_in_sidebar(self):
        # Key/令牌只在实用工具填，侧栏不重复映射、不造假掩码
        names = {f["name"] for f in CONFIG["fields"]}
        self.assertNotIn("api_key", names)  # v1.2.6+ Key 只在实用工具填
        self.assertNotIn("ttd_token", names)
        self.assertNotIn("data-eye", JS)
        self.assertNotIn("clear_", JS)
        self.assertNotIn("•", JS)

    def test_inline_validation(self):
        fields = {f["name"]: f for f in CONFIG["fields"]}
        inputs = {i["name"]: i for i in MANIFEST["inputs"]}
        self.assertFalse(inputs["api_key"]["required"])  # 安装可留空
        self.assertEqual(fields["checkin_time"]["validate"], "hhmm")
        self.assertIn(r"/^([01]?\d|2[0-3]):[0-5]\d$/", JS)
        self.assertIn("focusField(err.name)", JS)
        self.assertIn("e.isValidation = true", JS)

    def test_manifest_ui_no_action_field_grid(self):
        self.assertTrue(MANIFEST["version"])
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
            if f["name"].startswith("msg_"):
                continue  # 机器人/频道是本体站点设置，非插件 inputs
            self.assertEqual(f["label"], inputs[f["name"]]["label"], f["name"])
            self.assertEqual(f.get("help"), inputs[f["name"]].get("help"), f["name"])
            if f["type"] == "select":
                self.assertEqual(f["options"], inputs[f["name"]]["options"])


if __name__ == "__main__":
    unittest.main()


def test_source_chips_keep_missing_values_unknown():
    code = JS[JS.index("function chips("):JS.index("function fieldHtml(")]
    code += JS[JS.index("function renderChips("):JS.index("function renderPill(")]
    code += JS[JS.index("function syncSourceFields("):JS.index("function snapshot(")]
    code += """
const assert = require('node:assert/strict');
const elements = {}, $ = id => (elements[id] ||= {}), esc = String, MSG_FIELDS = [];
const CONFIG = {fields: [{name:'enable_115',type:'boolean'}]};
renderChips({enable_magnet:true, enable_123:false, enable_guangya:'false'});
const html = $('#sp-resources').innerHTML;
assert.equal(html.split('sp-chip on').length - 1, 1);
assert.match(html, /115<small>未知/);
assert.match(html, /123<small>关/);
assert.match($('#sp-res-note').innerHTML, /磁力.*未知/);
assert.doesNotMatch($('#sp-res-note').innerHTML, /ED2K/);
syncSourceFields({});
assert.deepEqual(collect(), {});
syncSourceFields({enable_115:false});
assert.deepEqual(collect(), {enable_115:false});
renderChips({enable_ed2k:true, ed2k_offline_target:'guangya'});
assert.match($('#sp-res-note').innerHTML, /ED2K.*光鸭/);
"""
    subprocess.run(["node", "-"], input=code.encode("utf-8"), check=True)
