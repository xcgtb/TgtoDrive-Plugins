# -*- coding: utf-8 -*-
"""聚影表单、侧栏设置、来源文案与版本同步。"""
import importlib.util
import io
import json
import pathlib
import re
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_juying_plugin_v1112",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
JS = (ROOT / "page.js").read_text(encoding="utf-8")
HTML = (ROOT / "page.html").read_text(encoding="utf-8")
CONFIG = json.loads(re.search(r"const CONFIG = (\{.*?\});\nconst root",
                              JS, re.S).group(1))


class AdaptTest(unittest.TestCase):
    def test_password_fields_like_incremental(self):
        inputs = {i["name"]: i for i in MANIFEST["inputs"]}
        for name in ("api_key", "ttd_token"):
            f = inputs[name]
            self.assertEqual(f["type"], "password", name)
            self.assertEqual(f.get("default"), "", name)
            self.assertNotIn("placeholder", f, name)  # 无假掩码才能回显小眼睛
        self.assertFalse(inputs["api_key"].get("required"))
        self.assertEqual(inputs["api_key"]["label"], "聚影 API Key")
        self.assertIn("安装可留空", inputs["api_key"]["help"])
        self.assertIn("搜索和签到", inputs["api_key"]["help"])
        self.assertFalse(inputs["ttd_token"].get("required"))  # 可选不变

    def test_sidebar_uses_same_key_field(self):
        names = [f["name"] for f in CONFIG["fields"]]
        self.assertEqual(names.count("api_key"), 1)
        self.assertIn("API Key", HTML)
        self.assertNotIn("ttd_token", names)
        self.assertNotIn("•", JS + HTML)
        card = MANIFEST["settings_section"]  # 基础卡保留，Key 不进卡
        self.assertNotIn("api_key", card["fields"])
        self.assertNotIn("ttd_token", card["fields"])

    def test_config_once_at_bottom_collapsed_expand_preserved(self):
        self.assertIn('<details class="sp-config" id="sp-config">', HTML)
        self.assertLess(HTML.index('id="sp-actions"'),
                        HTML.index('id="sp-config"'))  # 配置在最下面
        self.assertLess(HTML.index('id="sp-config"'),
                        HTML.index('id="sp-form"'))
        self.assertNotIn('id="sp-config" open', HTML)  # 默认折叠
        # 展开状态保存 + 刷新原地更新不重建表单（不折叠不闪）
        self.assertIn("configOpen = configBox.open", JS)
        self.assertIn("cfg.open = configOpen", JS)
        self.assertIn("function applyValues(values)", JS)
        self.assertIn("load(true)", JS)
        self.assertEqual(JS.count("$('#sp-form').innerHTML"), 1)

    def test_source_copy_dynamic(self):
        self.assertIn("function sourceText(v)", JS)
        self.assertIn('id="sp-sources"', HTML)
        base = {"enable_115": True, "enable_guangya": True,
                "enable_magnet": True, "enable_ed2k": True,
                "ed2k_target": "guangya"}
        self.assertEqual(plugin._enabled_sources(base),
                         "115、光鸭、磁力、ED2K（离线到光鸭）")
        only115 = dict(base, enable_guangya=False, enable_magnet=False,
                       enable_ed2k=False)
        self.assertEqual(plugin._enabled_sources(only115), "115")
        none = dict(base, enable_115=False, enable_guangya=False,
                    enable_magnet=False, enable_ed2k=False)
        self.assertIn("未开启任何来源", plugin._enabled_sources(none))

    def test_status_explicit_saved_or_unfilled(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td, "params": {}}
            lines = plugin._page_status({}, ctx)
            self.assertTrue(any("API Key：未填" in x and "实用工具" in x
                                for x in lines), lines)
            self.assertTrue(any("TTD 令牌：未填" in x for x in lines), lines)
            lines = plugin._page_status(
                {"api_key": "k", "ttd_token": "t"}, ctx)
            self.assertTrue(any("API Key：已保存" in x for x in lines), lines)
            self.assertTrue(any("TTD 令牌：已保存" in x for x in lines), lines)
            self.assertTrue(any(x.startswith("当前来源：") for x in lines), lines)

    def test_page_save_replaces_only_nonempty_key_and_never_returns_secrets(self):
        with tempfile.TemporaryDirectory() as td:
            data = pathlib.Path(td) / "data"
            data.mkdir()
            settings = pathlib.Path(td) / "settings.json"
            settings.write_text(json.dumps({"params": {
                "api_key": "keep-key", "ttd_token": "keep-token"}}),
                encoding="utf-8")
            ctx = {"data_dir": str(data), "params": {"api_key": "keep-key"}}
            for update, expected in [({}, "keep-key"), ({"api_key": ""}, "keep-key"),
                                     ({"api_key": " new-key "}, "new-key"),
                                     ({"api_key": "   "}, "new-key")]:
                payload = dict(update, clear_api_key=True, ttd_token="ignored",
                               clear_ttd_token=True, enable_115=False)
                out = plugin.handle_page_action("save_settings", payload, ctx)
                saved = json.loads(settings.read_text(encoding="utf-8"))["params"]
                self.assertEqual(saved["api_key"], expected)
                self.assertEqual(saved["ttd_token"], "keep-token")
                self.assertFalse(saved["enable_115"])
                for result in (out, plugin.handle_page_action("get_settings", {}, ctx)):
                    self.assertEqual(result["secret_saved"],
                                     {"api_key": True, "ttd_token": True})
                    self.assertNotIn("api_key", result["values"])
                    self.assertNotIn("ttd_token", result["values"])
                    for secret in ("keep-key", "new-key", "keep-token"):
                        self.assertNotIn(secret, json.dumps(result))
            with patch.object(plugin, "_api", return_value={}) as api:
                plugin.handle_page_action("test", {}, ctx)
                self.assertEqual(api.call_args.args[2], "new-key")

    def test_empty_key_allows_setup_and_skips_network(self):
        with tempfile.TemporaryDirectory() as td, \
                patch.object(plugin, "_api") as api, \
                patch.object(plugin, "_send_notify") as notify:
            ctx = {"data_dir": str(pathlib.Path(td) / "data"),
                   "params": {"api_key": "  "}}
            for action in ("get_settings", "save_settings"):
                out = plugin.handle_page_action(action, {"enable_115": False}, ctx)
                self.assertFalse(out["secret_saved"]["api_key"])
            self.assertFalse(out["values"]["enable_115"])
            for action in ("test", "checkin", "notify_test"):
                with self.assertRaisesRegex(RuntimeError, "API Key.*侧栏"):
                    plugin.handle_page_action(action, {}, ctx)
                result = plugin.run({"action": action}, ctx)
                self.assertIn("API Key", result["message"])
                self.assertEqual(result["ui"][0]["style"]["tone"], "warning")
            scheduled = plugin.run({"action": "scheduled"}, ctx)
            self.assertIn("跳过", scheduled["message"])
            with self.assertRaisesRegex(RuntimeError, "API Key"):
                plugin.search_resources({"title": "示例"}, {}, ctx)
            with self.assertRaisesRegex(RuntimeError, "API Key"):
                plugin.resolve_resource({"slug": "j1.7.12"}, "transfer", ctx)
            result = plugin.handle_message({"links": ["https://jying.top/movie/7"]}, ctx)
            self.assertIn("API Key", result["summary"])
            api.assert_not_called()
            notify.assert_not_called()

    def test_key_not_in_request_error_messages(self):
        key = "example-key-for-test"
        for error in (ValueError("invalid header " + key),
                      urllib.error.HTTPError("https://example.invalid", 401, "", {},
                                             io.BytesIO(key.encode()))):
            with patch.object(plugin.urllib.request, "urlopen", side_effect=error):
                with self.assertRaises(plugin.JuyingError) as caught:
                    plugin._request_inner("GET", "/test", key)
                self.assertNotIn(key, str(caught.exception))

    def test_version_author_readme_sync(self):
        version = MANIFEST["version"]
        self.assertEqual(MANIFEST["author"], "G od、执风")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(readme.splitlines()[0].endswith(f" v{version}"))
        self.assertIn(f"ttd-juying-v{version}.zip", readme)
        self.assertIn("params.api_key", readme)
        self.assertNotIn("聚影 API Key（必填）", readme)
        root_readme = (ROOT.parent / "README.md").read_text(encoding="utf-8")
        row = [x for x in root_readme.splitlines()
               if "ttd-juying" in x and x.startswith("|")][0]
        self.assertIn(f"| v{version} |", row)
        self.assertIn(f"releases/ttd-juying-v{version}.zip", row)


if __name__ == "__main__":
    unittest.main()
