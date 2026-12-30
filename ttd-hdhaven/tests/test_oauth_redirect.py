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
    def test_checkin_in_basic_and_sidebar_form(self):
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
        self.assertEqual(manifest["sidebar"]["actions"],
                         ["get_settings", "save_settings", "test",
                          "checkin", "notify_test"])
        page = (ROOT / "page.js").read_text(encoding="utf-8")
        self.assertIn("save_settings", page)
        self.assertNotIn('"name": "ttd_token"', page)  # 令牌不进侧栏表单
        html = (ROOT / "page.html").read_text(encoding="utf-8")
        self.assertIn("sp-save", html)
        self.assertIn("sp-form", html)
        self.assertIn("sp-config", html)
        # v0.7.15：基础配置只有登录，签到设置在我的插件且 ui 置顶
        comps = manifest["ui"]["components"]
        self.assertIn("基础配置", comps[0]["text"])  # v0.7.17 设置卡
        self.assertIn("基础配置", comps[0]["text"])
        grid_labels = [c["label"] for c in comps[1]["children"]]
        self.assertEqual(grid_labels, ["立即签到", "测试连接"])
        # 签到字段 grid 两列分组（ui 优雅化后不再平铺）
        self.assertEqual(comps[2]["type"], "grid")
        self.assertEqual(comps[2]["columns"], 2)
        self.assertEqual([c.get("name") for c in comps[2]["children"]],
                         ["auto_checkin", "checkin_mode", "checkin_time",
                          "notify_checkin"])
        self.assertIn("sp-refresh", html)


class OAuthPendingPerStateTest(unittest.TestCase):
    def test_second_click_does_not_overwrite_first(self):
        with tempfile.TemporaryDirectory() as d:
            base = {"data_dir": d}
            plugin.build_oauth_url({**base, "state": "s1",
                "redirect_uri": "http://192.168.1.2:8892/cb"})
            plugin.build_oauth_url({**base, "state": "s2",
                "redirect_uri": "https://example.org/cb"})
            a1 = plugin._pending_attempt(base, "s1")
            a2 = plugin._pending_attempt(base, "s2")
            self.assertEqual(a1["redirect_uri"], "http://192.168.1.2:8892/cb")
            self.assertEqual(a2["redirect_uri"], "https://example.org/cb")
            self.assertNotEqual(a1["code_verifier"], a2["code_verifier"])

    def test_exchange_reuses_initiate_redirect_and_verifier(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = {"data_dir": d, "state": "s1",
                   "redirect_uri": "http://192.168.1.2:8892/cb"}
            plugin.build_oauth_url(ctx)
            plugin.build_oauth_url({"data_dir": d, "state": "s2",
                                    "redirect_uri": "https://example.org/cb"})
            seen = {}
            orig = plugin._request
            plugin._request = lambda m, u, body=None, timeout=10, **k: (
                seen.update(body) or {"access_token": "t"})
            try:
                plugin._exchange_code("code1", {"data_dir": d},
                    redirect_uri="https://other.host/cb", state="s1")
            finally:
                plugin._request = orig
            self.assertEqual(seen["redirect_uri"], "http://192.168.1.2:8892/cb")
            self.assertTrue(seen["code_verifier"])

    def test_missing_pending_fails_clear_without_burning_code(self):
        with tempfile.TemporaryDirectory() as d:
            called = []
            orig = plugin._request
            plugin._request = lambda *a, **k: called.append(1)
            try:
                r = plugin.handle_oauth_callback(
                    "code1", "nope", {"data_dir": d,
                                      "redirect_uri": "https://x/cb"})
            finally:
                plugin._request = orig
            self.assertFalse(r["authorized"])
            self.assertEqual(called, [])
            self.assertIn("重新登录", r["message"])

    def test_oauth_error_fields_surface(self):
        e = plugin.HavenError("invalid_grant",
                              "栖影接口错误 invalid_grant：redirect_uri mismatch")
        self.assertEqual(plugin._oauth_error_code(e), "redirect_uri_mismatch")


class OAuthRetryCallbackUriTest(unittest.TestCase):
    def test_retry_with_callback_uri_on_invalid_grant(self):
        with tempfile.TemporaryDirectory() as d:
            plugin.build_oauth_url({"data_dir": d, "state": "s1",
                "redirect_uri": "http://127.0.0.1:8892/cb"})
            calls = []
            orig = plugin._request
            def fake(m, u, body=None, timeout=10, **k):
                calls.append(body["redirect_uri"])
                if len(calls) == 1:
                    raise plugin.HavenError("invalid_grant", "redirect mismatch")
                return {"access_token": "t"}
            plugin._request = fake
            try:
                plugin._exchange_code("c", {"data_dir": d},
                    redirect_uri="https://nas.example.org/cb", state="s1")
            finally:
                plugin._request = orig
            self.assertEqual(calls, ["http://127.0.0.1:8892/cb",
                                     "https://nas.example.org/cb"])
