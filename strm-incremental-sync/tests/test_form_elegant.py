# -*- coding: utf-8 -*-
"""表单优雅交互静态断言：toggle/segmented/sticky 保存条/校验/plugin.json。"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "page.js").read_text(encoding="utf-8")
HTML = (ROOT / "page.html").read_text(encoding="utf-8")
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
        provider = [f for f in CONFIG["fields"] if f["name"] == "provider"][0]
        self.assertEqual([o["value"] for o in provider["options"]],
                         ["115", "123", "guangya"])

    def test_sticky_save_bar_dirty_only(self):
        self.assertRegex(CSS, r"\.sp-btns\{position:sticky;top:12px")
        self.assertIn("'已保存'", JS)
        self.assertIn("'保存改动'", JS)
        self.assertIn("btn.disabled = busyFlag || !loaded || loadFailed", JS)
        self.assertIn("banner(r.message || '设置已保存', 'ok', true)", JS)  # 短提示

    def test_no_token_field_in_sidebar(self):
        # 令牌只在实用工具配，侧栏不重复映射、无假掩码
        self.assertNotIn("token", [f["name"] for f in CONFIG["fields"]])
        self.assertNotIn("data-eye", JS)
        self.assertNotIn("••••", JS)
        token = [i for i in MANIFEST["inputs"] if i["name"] == "token"][0]
        self.assertEqual(token["type"], "password")
        self.assertEqual(token["default"], "")
        self.assertNotIn("placeholder", token)

    def test_inline_validation(self):
        fields = {f["name"]: f for f in CONFIG["fields"]}
        self.assertNotIn("token", fields)
        self.assertEqual((fields["wait_seconds"]["min"],
                          fields["wait_seconds"]["max"]), (0, 420))
        self.assertIn("n < f.min || n > f.max", JS)
        self.assertIn("focusField(err.name)", JS)
        self.assertIn("e.isValidation = true", JS)

    def test_manifest_ui_grid_no_action(self):
        self.assertRegex(MANIFEST["version"], r"^\d+\.\d+\.\d+$")
        comps = ui_components()
        field_names = [c["name"] for c in comps if c.get("type") == "field"]
        self.assertEqual(field_names,
                         [i["name"] for i in MANIFEST["inputs"]])
        self.assertNotIn("action", field_names)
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

    def test_overview_tiles_ways_fill_collapsed_page(self):
        # 概览磁贴 + 触发方式填充，折叠配置后不空荡；全屏多列不回小框
        for needle in ("sp-hero", "sp-tiles", "当前同步范围", "触发方式",
                       "本页立即同步", "mdc 刮削后自动", "定时执行",
                       'id="sp-config-summary"', 'id="sp-scope-note"'):
            self.assertIn(needle, HTML, needle)
        self.assertIn("function tileHtml(", JS)
        self.assertIn("tileHtml('OpenAPI 令牌'", JS)
        self.assertIn("sp-config-summary", JS)  # 折叠摘要行随配置更新
        self.assertIn("sp-scope-note", JS)
        self.assertIn("if (loaded) renderStatus();", JS)  # 改字段磁贴实时联动
        self.assertIn("min-height:100dvh", CSS)
        self.assertRegex(CSS, r"@media\(min-width:760px\)\{\s*\.sp-tiles")
        self.assertNotIn("max-width:720px", CSS)

    def test_action_disabled_until_loaded(self):
        # 加载未完成/失败时立即同步不可点，不误报令牌未填
        self.assertIn("'sp-btn sp-action'", JS)
        self.assertIn("btn.disabled = true;", JS)
        self.assertIn("b.disabled = busyFlag || !loaded || loadFailed", JS)


if __name__ == "__main__":
    unittest.main()
