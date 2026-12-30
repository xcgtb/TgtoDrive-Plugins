"""机器人 /juying 命令回归测试（离线 mock，不真转存/真签到）。"""
import importlib.util
import json
import pathlib
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_juying_plugin_cmd",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

PARAMS = {"api_key": "key-A-secret", "auto_checkin": True,
          "enable_115": True, "enable_guangya": True,
          "enable_magnet": True, "notify_checkin": False}


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        orig = plugin._api
        plugin._api = self.fake_api
        self.addCleanup(setattr, plugin, "_api", orig)
        real_sleep = time.sleep
        plugin.time.sleep = lambda s: None
        self.addCleanup(setattr, plugin.time, "sleep", real_sleep)

    def fake_api(self, method, path, key, body=None, timeout=8,
                 context=None, deadline=None):
        self.calls.append((method, path))
        if path.startswith(plugin.READ_MOVIES):
            return {"results": [{"id": 7, "title": "测试片",
                                 "release_year": "2026",
                                 "movie_type": "movie"}]}
        if "/resources/" in path:
            return {"resources": [
                {"share_link": "https://115.com/s/abc",
                 "resource_type": "115", "title": "测试片 1080p"}]}
        raise AssertionError("命令不应调用 %s %s" % (method, path))

    def ctx(self, params=None):
        return {"data_dir": self.tmp.name,
                "params": dict(PARAMS if params is None else params),
                "read_only": True, "max_points": 0,
                "source_id": "juying"}

    def test_search_read_only_no_checkin(self):
        out = plugin.handle_command("juying", "测试片", self.ctx())
        self.assertEqual(len(out["items"]), 1)
        item = out["items"][0]
        self.assertEqual(item["url"], "https://jying.top/movie/7")
        self.assertEqual(item["unlock_points"], 0)
        self.assertTrue(item["points_known"])
        self.assertEqual(item["link_type"], "resolve")
        self.assertEqual(item["provider"], "115")
        # 只读检索：只有影片/资源 GET，无签到调用
        self.assertTrue(all(m == "GET" for m, _ in self.calls))
        self.assertFalse(any("checkin" in p for _, p in self.calls))

    def test_no_key_unauthorized_no_request(self):
        out = plugin.handle_command(
            "juying", "测试片", self.ctx(dict(PARAMS, api_key="")))
        self.assertEqual(out["items"], [])
        self.assertEqual(out["error_code"], "unauthorized")
        self.assertIn("API Key", out["summary"])
        self.assertEqual(self.calls, [])

    def test_empty_args_and_unknown_command(self):
        result = plugin.handle_command("juying", "  ", self.ctx())
        self.assertEqual(result["items"], [])
        self.assertIn("/juying 庆余年", result["summary"])
        self.assertEqual(self.calls, [])
        with self.assertRaises(ValueError):
            plugin.handle_command("hdhaven", "测试片", self.ctx())

    def test_cooldown_rate_limited_no_request(self):
        ctx = self.ctx()
        path = plugin._cooldown_path(ctx, PARAMS["api_key"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"until": time.time() + 1800, "code": "api_key_cooldown"}))
        out = plugin.handle_command("juying", "测试片", ctx)
        self.assertEqual(out["items"], [])
        self.assertEqual(out["error_code"], "rate_limited")
        self.assertGreater(out["retry_after"], 0)
        self.assertEqual(self.calls, [])

    def test_invalid_key_unauthorized(self):
        def bad(method, path, key, body=None, timeout=8,
                context=None, deadline=None):
            raise plugin.JuyingError("invalid_api_key", "bad key")
        plugin._api = bad
        out = plugin.handle_command("juying", "测试片", self.ctx())
        self.assertEqual(out["error_code"], "unauthorized")
        self.assertIn("更新 Key", out["summary"])


    def test_resolve_share_and_offline_no_api(self):
        out = plugin.resolve_resource(
            {"url": "https://115.com/s/abc", "password": "1234"},
            "transfer", self.ctx())
        self.assertEqual(out, {"share_url": "https://115.com/s/abc?password=1234",
                               "provider": "115",
                               "points_spent": 0, "password": "1234"})
        magnet = "magnet:?xt=urn:btih:0123456789abcdef"
        out = plugin.resolve_resource(
            {"url": magnet, "provider": "guangya"}, "transfer",
            self.ctx())
        self.assertEqual(out["link_type"], "offline")
        self.assertEqual(out["provider"], "guangya")
        self.assertEqual(out["link"], magnet)
        out = plugin.resolve_resource({"url": magnet}, "copy_link",
                                      self.ctx())
        self.assertEqual(out["share_url"], magnet)
        with self.assertRaises(RuntimeError):
            plugin.resolve_resource({}, "transfer", self.ctx())
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
