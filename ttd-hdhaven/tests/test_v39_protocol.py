"""栖影 v0.7.17 / 本体 v8.10.39 协议适配回归。

settings_section 设置卡、heartbeat、commands 只读检索、
OAuth error_code 映射。全部模拟接口，不真扣分。
"""
import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_hdhaven_v39",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

PARAMS = {"user_token": "token-A-secret", "auto_checkin": True,
          "enable_115": True, "enable_guangya": True,
          "enable_ed2k": True, "enable_magnet": True,
          "notify_checkin": False}


def row(**kw):
    r = {"slug": "slug-a", "pan_type": "115", "title": "作品甲 (2024)",
         "media_title": "作品甲", "tmdb_id": 1111, "media_type": "movie",
         "unlock_points": 5, "is_unlocked": False}
    r.update(kw)
    return r


class ManifestV39(unittest.TestCase):
    def setUp(self):
        self.m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))

    def test_version_heartbeat_settings_card_commands(self):
        m = self.m
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(m["heartbeat"], {"cron": "*/5 * * * *"})
        names = [i["name"] for i in m["inputs"]]
        fields = m["settings_section"]["fields"]
        # 签到开关/方式/时间/通知 + 资源开关显式列出；密码与运行动作不进卡
        self.assertEqual(fields, ["auto_checkin", "checkin_mode",
                                  "checkin_time", "notify_checkin",
                                  "enable_115", "enable_guangya",
                                  "enable_ed2k", "enable_magnet",
                                  "ed2k_target"])
        self.assertTrue(set(fields) <= set(names))
        self.assertNotIn("ttd_token", fields)
        self.assertNotIn("action", fields)
        comps = m["settings_section"]["ui"]["components"]
        self.assertEqual([c["name"] for c in comps], fields)
        src = m["media_sources"][0]
        self.assertEqual(src["commands"],
                         [{"command": "hdhaven", "label": "栖影搜索"}])
        self.assertTrue(src["resolve"])
        # 旧侧边栏/限额预设保留
        self.assertEqual(m["sidebar"]["label"], "栖影资源")
        self.assertEqual(src["default_message_limits"],
                         {"daily": 500, "single": 10})
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v0.7.17", readme)
        self.assertIn("/hdhaven", readme)


class HandleCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctx = {"data_dir": self.tmp.name, "params": dict(PARAMS),
                    "source_id": "hdhaven", "read_only": True,
                    "max_points": 0}

    def test_command_readonly_quote_no_unlock_no_checkin(self):
        calls = []

        def fake_api(method, path, token, body=None, timeout=10,
                     context=None):
            calls.append((method, path))
            assert "unlock" not in path and "checkin" not in path, path
            return [row()]

        with mock.patch.object(plugin, "_api", fake_api), \
                mock.patch.object(plugin, "resolve_resource",
                                  side_effect=AssertionError("不许解锁")), \
                mock.patch.object(plugin, "_maybe_checkin",
                                  side_effect=AssertionError("只读不补签")):
            out = plugin.handle_command("hdhaven", "作品甲", self.ctx)
        self.assertEqual(len(out["items"]), 1)
        item = out["items"][0]
        self.assertEqual(item["slug"], "slug-a")
        self.assertEqual(item["provider"], "115")
        self.assertEqual(item["unlock_points"], 5)
        self.assertTrue(item["points_known"])
        self.assertTrue(all(m == "GET" for m, _ in calls))

    def test_command_empty_and_unknown_and_unauthorized(self):
        result = plugin.handle_command("hdhaven", "  ", self.ctx)
        self.assertEqual(result["items"], [])
        self.assertIn("/hdhaven 庆余年", result["summary"])
        with self.assertRaises(ValueError):
            plugin.handle_command("other", "作品甲", self.ctx)
        ctx = {"data_dir": self.tmp.name, "params": {},
               "source_id": "hdhaven", "read_only": True, "max_points": 0}
        out = plugin.handle_command("hdhaven", "作品甲", ctx)
        self.assertEqual(out, {"items": [], "error_code": "unauthorized"})

    def test_command_quota_error_code(self):
        def fake_api(method, path, token, body=None, timeout=10,
                     context=None):
            raise plugin.HavenError("DAILY_QUOTA_EXCEEDED", "额度满")
        with mock.patch.object(plugin, "_api", fake_api):
            out = plugin.handle_command("hdhaven", "作品甲", self.ctx)
        self.assertEqual(out["error_code"], "quota_exceeded")
        self.assertTrue(1 <= out["retry_after"] <= 86400)


class OauthErrorCode(unittest.TestCase):
    def test_mapping(self):
        cases = [
            (plugin.HavenError("INVALID_GRANT", "x"), "invalid_grant"),
            (plugin.HavenError("CODE_EXPIRED", "x"), "code_expired"),
            (plugin.HavenError("ACCESS_DENIED", "x"), "access_denied"),
            (plugin.HavenError("INVALID_CLIENT", "x"), "invalid_client"),
            (plugin.HavenError("HTTP_400", "redirect_uri mismatch"),
             "redirect_uri_mismatch"),
            (plugin.HavenError("NETWORK", "x"), "temporarily_unavailable"),
            (plugin.HavenError("HTTP_503", "x"), "temporarily_unavailable"),
            (plugin.HavenError("HTTP_500", "x"), "server_error"),
            (plugin.HavenError("WEIRD", "x"), "token_exchange_failed"),
        ]
        for exc, want in cases:
            self.assertEqual(plugin._oauth_error_code(exc), want, exc.code)

    def test_callback_failure_returns_error_code_not_raise(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = {"data_dir": d, "redirect_uri": "https://x/cb"}
            self.assertEqual(plugin.handle_oauth_callback("", "s", ctx),
                             {"authorized": False,
                              "error_code": "code_expired"})
            with mock.patch.object(
                    plugin, "_exchange_code",
                    side_effect=plugin.HavenError("INVALID_GRANT", "bad")):
                out = plugin.handle_oauth_callback("code1", "s", ctx)
            self.assertEqual(out["authorized"], False)
            self.assertEqual(out["error_code"], "invalid_grant")
            self.assertIn("bad", out["message"])  # 站点原始 error 带出排查


class HeartbeatRun(unittest.TestCase):
    def test_scheduled_no_token_skips_without_error(self):
        with tempfile.TemporaryDirectory() as d:
            out = plugin.run({"action": "scheduled", "auto_checkin": True},
                             {"data_dir": d})
            self.assertIn("未授权", out["message"])
            self.assertTrue((pathlib.Path(d) / "heartbeat.json").exists())

    def test_missing_action_defaults_scheduled_not_test(self):
        with tempfile.TemporaryDirectory() as d:
            out = plugin.run({}, {"data_dir": d})
            self.assertIn("未授权", out["message"])


if __name__ == "__main__":
    unittest.main()
