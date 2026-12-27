import json
import importlib.util
import pathlib
import tempfile
import unittest
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hdhaven_plugin", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class OAuthRedirectTest(unittest.TestCase):
    def test_lan_http_callback_url_generated(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = {"data_dir": d,
                   "redirect_uri": "http://192.168.3.55:8892/api/media/plugins/ttd-hdhaven/hdhaven/oauth/callback",
                   "state": "s1"}
            url = plugin.build_oauth_url(ctx)
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            self.assertEqual(qs["redirect_uri"][0], ctx["redirect_uri"])
            self.assertNotIn("example.com", url)

    def test_no_manual_fallback(self):
        self.assertFalse(hasattr(plugin, "MANUAL_REDIRECT_URI"))
        self.assertFalse(hasattr(plugin, "_exchange_manual"))
        src = (ROOT / "plugin.py").read_text(encoding="utf-8")
        self.assertNotIn("example.com", src)
        self.assertNotIn("手动授权", src)
        self.assertNotIn("auth_code", src)

    def test_missing_redirect_uri_error_no_manual(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError) as cm:
                plugin.build_oauth_url({"data_dir": d})
            self.assertNotIn("手动", str(cm.exception))


if __name__ == "__main__":
    unittest.main()


class TestSidebarNoDuplicateSettings(unittest.TestCase):
    def test_checkin_in_basic_and_sidebar_no_form(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        names = {i["name"] for i in manifest["inputs"]}
        self.assertTrue({"auto_checkin", "checkin_mode", "checkin_time",
                         "enable_115", "enable_guangya", "enable_ed2k",
                         "enable_magnet", "ed2k_target", "notify_checkin",
                         "ttd_token"} <= names)
        mode = [i for i in manifest["inputs"] if i["name"] == "checkin_mode"][0]
        self.assertEqual({o["value"] for o in mode["options"]},
                         {"normal", "gamble"})
        buttons = json.dumps(manifest["ui"], ensure_ascii=False)
        self.assertIn("立即签到", buttons)
        self.assertEqual(manifest["sidebar"]["actions"], ["get_settings"])
        page = (ROOT / "page.js").read_text(encoding="utf-8")
        self.assertIn('"fields": []', page)
        self.assertNotIn("save_settings", page)
        html = (ROOT / "page.html").read_text(encoding="utf-8")
        self.assertNotIn("sp-save", html)
        self.assertNotIn("sp-form", html)
        # v0.7.15：基础配置只有登录，签到设置在我的插件且 ui 置顶
        comps = manifest["ui"]["components"]
        self.assertIn("基础配置", comps[0]["text"])  # v0.7.17 设置卡
        self.assertIn("基础配置", comps[0]["text"])
        grid_labels = [c["label"] for c in comps[1]["children"]]
        self.assertEqual(grid_labels, ["立即签到", "测试连接"])
        self.assertEqual([c.get("name") for c in comps[2:5]],
                         ["auto_checkin", "checkin_mode", "checkin_time"])
        self.assertIn("sp-open-settings", html)
        self.assertIn("openSettings", page)
