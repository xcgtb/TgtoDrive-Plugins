"""栖影侧栏/表单优雅化静态断言：精简侧栏、ui grid 分组、无 action field。

只读 page.html/page.js/page.css/plugin.json，不连账号、不改后端字段。
运行：python3 -m unittest discover -s ttd-hdhaven/tests
"""
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def walk(comps):
    for c in comps:
        yield c
        yield from walk(c.get("children") or [])


class SidebarSlim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "page.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "page.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "page.css").read_text(encoding="utf-8")
        cls.m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))

    def test_sidebar_no_long_instructions(self):
        self.assertNotIn("<ol", self.html)
        self.assertNotIn("sp-timer", self.html)
        self.assertNotIn("sp-timer", self.css)
        self.assertEqual(self.html.count("sp-hint"), 1)  # 一句小字

    def test_sidebar_status_summary_and_shortcut(self):
        for token in ("sp-status", "sp-checkin", "sp-config", "sp-form", "sp-save"):
            self.assertIn(token, self.html)
        self.assertIn("checkinSummary", self.js)
        for field in ("auto_checkin", "checkin_mode", "checkin_time",
                      "notify_checkin"):
            self.assertIn(field, self.js)  # 概览一行读 values
        self.assertIn("call('get_settings')", self.js)
        self.assertIn("save_settings", self.js)
        self.assertIn(".sp-checkin", self.css)
        self.assertIn("focus-visible", self.css)

    def test_ui_no_action_field_but_input_kept(self):
        comps = list(walk(self.m["ui"]["components"]))
        field_names = [c["name"] for c in comps if c["type"] == "field"]
        self.assertNotIn("action", field_names)  # 按钮已覆盖
        input_names = [i["name"] for i in self.m["inputs"]]
        self.assertIn("action", input_names)  # inputs 保留
        self.assertTrue(set(field_names) <= set(input_names))
        buttons = [(c["label"], c["params"]["action"]) for c in comps
                   if c["type"] == "button"]
        self.assertEqual(buttons, [("立即签到", "checkin"),
                                   ("测试连接", "test"),
                                   ("发送签到通知测试", "notify_test")])

    def test_ui_grid_two_column_groups(self):
        grids = [c for c in self.m["ui"]["components"]
                 if c["type"] == "grid" and c.get("columns") == 2
                 and all(ch["type"] == "field" for ch in c["children"])]
        groups = [[ch["name"] for ch in g["children"]] for g in grids]
        self.assertIn(["auto_checkin", "checkin_mode", "checkin_time",
                       "notify_checkin"], groups)  # 签到组
        self.assertIn(["enable_115", "enable_guangya", "enable_ed2k",
                       "enable_magnet", "ed2k_target"], groups)  # 资源组

    def test_ui_alert_text_one_sentence(self):
        for c in walk(self.m["ui"]["components"]):
            if c["type"] in ("alert", "text"):
                self.assertLessEqual(c["text"].count("。"), 1, c["text"])
                self.assertLessEqual(len(c["text"]), 42, c["text"])

    def test_label_help_short_and_fields_unchanged(self):
        for i in self.m["inputs"]:
            self.assertLessEqual(len(i["label"]), 14, i)
            self.assertLessEqual(len(i.get("help") or ""), 20, i)
        self.assertEqual(self.m["settings_section"]["fields"],
                         ["auto_checkin", "checkin_mode", "checkin_time",
                          "notify_checkin", "enable_115", "enable_guangya",
                          "enable_ed2k", "enable_magnet", "ed2k_target"])
        self.assertRegex(self.m["version"], r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
