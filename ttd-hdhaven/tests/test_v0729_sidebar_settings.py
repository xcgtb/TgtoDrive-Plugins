"""栖影 v0.7.30 侧栏设置区（聚影同款）：字段/动作对齐后端，保存真落盘。"""
import importlib.util
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hdhaven_plugin", ROOT / "plugin.py")
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)

FIELDS = ["enable_115", "enable_guangya", "enable_magnet", "enable_ed2k",
          "ed2k_target", "auto_checkin", "checkin_mode", "checkin_time",
          "notify_checkin"]


class SidebarSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        cls.js = (ROOT / "page.js").read_text(encoding="utf-8")
        cls.html = (ROOT / "page.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "page.css").read_text(encoding="utf-8")

    def test_version_and_actions(self):
        # 侧栏使用独立的山月图标，影视探索仍使用原站标识。
        self.assertEqual(self.m["sidebar"]["icon"], "plugin://icons/sidebar.svg")
        self.assertEqual(self.m["media_sources"][0]["icon"], "plugin://icons/hdhaven.png")
        self.assertEqual(self.m["sidebar"]["actions"],
                         ["get_settings", "save_settings", "test",
                          "checkin", "notify_test"])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(readme.startswith("# 栖影 HDHaven 站点适配插件 v" + self.m["version"]))

    def test_fields_match_backend_and_inputs(self):
        for name in FIELDS:
            self.assertIn('"name": "%s"' % name, self.js)
        backend = {f[0] for f in hd._PAGE_FIELDS}
        self.assertTrue(set(FIELDS) <= backend)
        inputs = {i["name"] for i in self.m["inputs"]}
        self.assertTrue(set(FIELDS) <= inputs)
        # 离线目标只有 115/光鸭（栖影无 123），签到方式普通/赌狗
        self.assertIn('"value": "guangya"', self.js)
        self.assertNotIn('"value": "123"', self.js)
        self.assertIn('"value": "gamble"', self.js)
        # 令牌不进侧栏表单，只显已保存状态
        self.assertNotIn('"name": "ttd_token"', self.js)
        self.assertIn("token_saved", self.js)

    def test_layout_tokens(self):
        for token in ("sp-config", "sp-form", "sp-save", "sp-actions",
                      "sp-result", "设置（资源 / 签到 / 机器人开关）"):
            self.assertIn(token, self.html)
        for token in (".sp-config", ".sp-toggle", ".sp-seg-btn", ".sp-btns"):
            self.assertIn(token, self.css)
        for label in ("测试连接", "立即签到", "通知测试"):
            self.assertIn(label, self.js)
        self.assertIn("isDirty", self.js)  # 改动才亮保存条防误触

    def test_save_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = {"data_dir": str(pathlib.Path(d) / "data")}
            out = hd.handle_page_action("save_settings", {
                "enable_115": True, "enable_guangya": False,
                "enable_magnet": True, "enable_ed2k": False,
                "ed2k_target": "guangya", "auto_checkin": True,
                "checkin_mode": "gamble", "checkin_time": "00:05",
                "notify_checkin": True}, ctx)
            self.assertEqual(out["values"]["ed2k_target"], "guangya")
            self.assertEqual(out["values"]["checkin_mode"], "gamble")
            got = hd.handle_page_action("get_settings", {}, ctx)
            self.assertFalse(got["values"]["enable_guangya"])
            self.assertEqual(got["panel"]["offline_target"], "光鸭")
            with self.assertRaises(ValueError):
                hd.handle_page_action("save_settings",
                                      {"checkin_time": "25:99"}, ctx)


if __name__ == "__main__":
    unittest.main()
