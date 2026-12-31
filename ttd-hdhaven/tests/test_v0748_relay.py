"""v0.7.48 栖影接口改走中转：API/TOKEN 走中转、授权页原站、
插件不持有应用密钥、请求不带密钥头。"""
import importlib.util
import json
import pathlib
import unittest
import urllib.request
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hdhaven_plugin_relay",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class RelayTest(unittest.TestCase):
    def test_version_and_endpoints(self):
        meta = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["version"], "0.7.48")
        self.assertEqual(plugin.RELAY_BASE, "https://relay.xclogc.top")
        self.assertEqual(plugin.API,
                         "https://relay.xclogc.top/api/openapi/v1")
        self.assertEqual(
            plugin.TOKEN_URL,
            "https://relay.xclogc.top/api/openapi/oauth/token")
        # 授权页仍走原站
        self.assertEqual(plugin.AUTHORIZE_URL,
                         "https://hdhaven.com/oauth/authorize")
        auth = meta["media_sources"][0]["auth"]["authorize_url"]
        self.assertTrue(auth.startswith(
            "https://hdhaven.com/oauth/authorize?client_id="
            "__HDHAVEN_CLIENT_ID__"))

    def test_no_app_key_in_source(self):
        src = (ROOT / "plugin.py").read_text(encoding="utf-8")
        self.assertNotIn("APP" + "_KEY", src)
        self.assertNotIn("X-HDHaven-" + "App-Key", src)
        self.assertNotIn("hd" + "a_", src)
        self.assertFalse(hasattr(plugin, "APP" + "_KEY"))
        # client_id 仍是占位，打包时注入公开标识
        self.assertEqual(plugin.CLIENT_ID, "__HDHAVEN_CLIENT_ID__")

    def test_request_headers_have_no_key(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok": true}'

        def fake_urlopen(req, timeout=None):
            seen["url"] = req.full_url
            seen["headers"] = {k.lower(): v for k, v in req.header_items()}
            return Resp()

        with mock.patch.object(urllib.request, "urlopen", fake_urlopen):
            out = plugin._request("GET", plugin.API + "/me", token="tok")
        self.assertEqual(out, {"ok": True})
        self.assertTrue(seen["url"].startswith("https://relay.xclogc.top/"))
        self.assertNotIn("x-hdhaven-app-key", seen["headers"])
        self.assertEqual(seen["headers"].get("authorization"), "Bearer tok")


if __name__ == "__main__":
    unittest.main()
