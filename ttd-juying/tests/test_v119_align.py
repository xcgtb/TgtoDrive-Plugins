"""v1.1.10 对齐参考实现：命令 slug/provider 待解析形态、resolve 解
slug、心跳/基础配置设置卡、ED2K/磁力分开开关与离线目标。离线 mock。"""
import importlib.util
import inspect
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_juying_plugin_v119",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
PARAMS = {"api_key": "key-A-secret", "auto_checkin": False,
          "enable_115": True, "enable_guangya": True,
          "enable_magnet": True, "enable_ed2k": True,
          "ed2k_target": "guangya", "notify_checkin": False}
RESOURCES = [
    {"id": 11, "share_link": "https://115.com/s/abc",
     "resource_type": "115", "title": "测试片 115"},
    {"id": 12, "share_link": "https://www.guangyapan.com/s/gy1",
     "resource_type": "guangya", "title": "测试片 光鸭",
     "extraction_code": "x9k2"},
    {"id": 13, "share_link": "magnet:?xt=urn:btih:0123456789abcdef",
     "title": "测试片 磁力"},
    {"id": 14, "share_link": "ed2k://|file|a.mkv|1|ABC|/",
     "title": "测试片 ED2K"},
    {"id": 15, "share_link": "https://pan.quark.cn/s/q1",
     "resource_type": "quark", "title": "测试片 夸克"},
    {"id": 16, "share_link": "https://pan.baidu.com/s/b1",
     "resource_type": "baidu", "title": "测试片 百度"},
]


class AlignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.calls = []
        orig = plugin._api
        plugin._api = self.fake_api
        self.addCleanup(setattr, plugin, "_api", orig)
        plugin.time.sleep = lambda s: None

    def fake_api(self, method, path, key, body=None, timeout=8,
                 context=None, deadline=None):
        self.calls.append((method, path))
        if path.startswith(plugin.READ_MOVIES):
            return {"results": [{"id": 7, "title": "测试片",
                                 "release_year": "2026",
                                 "movie_type": "movie"}]}
        if "/resources/" in path:
            return {"resources": list(RESOURCES)}
        raise AssertionError("不应调用 %s %s" % (method, path))

    def ctx(self, params=None):
        return {"data_dir": self.tmp.name,
                "params": dict(PARAMS if params is None else params),
                "read_only": True, "max_points": 0, "source_id": "juying"}

    def test_manifest_align(self):
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertIn("G od", m["author"])
        self.assertIn("执风", m["author"])
        ms = m["media_sources"][0]
        self.assertTrue(ms["search"])
        self.assertTrue(ms["resolve"])
        self.assertEqual(ms["default_message_limits"],
                         {"single": 0, "daily": 0})
        self.assertEqual(ms["message_patterns"],
                         ["jying.top/movie/*", "www.jying.top/movie/*"])
        self.assertEqual(m["heartbeat"], {"cron": "*/5 * * * *"})
        card = m["settings_section"]
        self.assertNotIn("api_key", card["fields"])
        self.assertNotIn("ttd_token", card["fields"])
        input_names = {i["name"] for i in m["inputs"]}
        self.assertTrue(set(card["fields"]) <= input_names)
        self.assertIn("enable_ed2k", card["fields"])
        self.assertIn("ed2k_target", card["fields"])
        self.assertTrue(m["sidebar"]["page_js"])
        # 顶层同步 resolve_resource
        self.assertFalse(inspect.iscoroutinefunction(
            plugin.resolve_resource))
        self.assertEqual(
            list(inspect.signature(plugin.resolve_resource).parameters),
            ["item", "action", "context"])

    def test_command_resolve_shape(self):
        out = plugin.handle_command("juying", "测试片", self.ctx())
        items = out["items"]
        # 夸克/百度不进命令：只剩 115/光鸭/磁力/ED2K
        self.assertEqual(len(items), 4, items)
        for it in items:
            self.assertEqual(it["link_type"], "resolve")
            self.assertTrue(1 <= len(it["slug"]) <= 160, it)
            self.assertIn(it["provider"], ("115", "123", "guangya"))
            self.assertTrue(it["points_known"])
            self.assertEqual(it["unlock_points"], 0)
            self.assertTrue(it["is_unlocked"])
        by_type = {it["resource_type"]: it for it in items}
        self.assertEqual(by_type["115"]["provider"], "115")
        self.assertEqual(by_type["guangya"]["provider"], "guangya")
        self.assertEqual(by_type["guangya"]["url"],
                         "https://www.guangyapan.com/s/gy1")  # 裸链接
        self.assertEqual(by_type["guangya"]["password"], "x9k2")
        # 磁力/ED2K provider = 离线目标（设置 ed2k_target=guangya）
        self.assertEqual(by_type["magnet"]["provider"], "guangya")
        self.assertEqual(by_type["ed2k"]["provider"], "guangya")
        self.assertEqual(by_type["magnet"]["pan_type"], "magnet")
        self.assertEqual(by_type["ed2k"]["target_provider"], "guangya")
        self.assertTrue(by_type["115"]["slug"].startswith("j1.7.11"))

    def test_search_strips_slug(self):
        out = plugin.search_resources(
            {"title": "测试片", "year": 2026, "media_type": "movie"},
            dict(PARAMS), self.ctx())
        self.assertTrue(out["items"])
        self.assertTrue(all("slug" not in i for i in out["items"]))

    def test_resolve_slug_back_query(self):
        # j1. slug 解回查资源列表还原直链（条目本身不带 url）
        out = plugin.resolve_resource(
            {"slug": "j1.7.12", "provider": "guangya"},
            "transfer", self.ctx())
        self.assertEqual(out["share_url"],
                         "https://www.guangyapan.com/s/gy1")
        self.assertEqual(out["password"], "x9k2")
        self.assertEqual(out["provider"], "guangya")
        self.assertEqual(out["points_spent"], 0)
        out = plugin.resolve_resource(
            {"slug": "j1.7.13", "provider": "guangya"},
            "transfer", self.ctx())
        self.assertEqual(out["link_type"], "offline")
        self.assertEqual(out["provider"], "guangya")
        self.assertTrue(out["link"].startswith("magnet:"))

    def test_resolve_long_link_slug_cache_and_ed2k_not_123(self):
        long_magnet = "magnet:?xt=urn:btih:" + "ab" * 200
        slug = plugin._make_slug(None, None, long_magnet, "",
                                 PARAMS, self.ctx())
        self.assertTrue(slug.startswith("j2."))
        self.assertLessEqual(len(slug), 160)
        out = plugin.resolve_resource(
            {"slug": slug, "provider": "115"}, "transfer", self.ctx())
        self.assertEqual(out["link"], long_magnet)
        out = plugin.resolve_resource(
            {"url": "ed2k://|file|a.mkv|1|ABC|/", "provider": "123"},
            "transfer", self.ctx())
        self.assertEqual(out["provider"], "guangya")  # ED2K 不落 123

    def test_ed2k_magnet_separate_switches(self):
        params = dict(PARAMS, enable_ed2k=False)
        self.assertIsNone(plugin._map_resource(
            {"share_link": "ed2k://|file|a.mkv|1|ABC|/",
             "title": "t"}, "t", params))
        item, _ = plugin._map_resource(
            {"share_link": "magnet:?xt=urn:btih:abc", "title": "t"},
            "t", params)
        self.assertIsNotNone(item)
        # 旧设置只有 enable_magnet=False（合一开关）时 ED2K 跟随关
        legacy = {k: v for k, v in PARAMS.items() if k != "enable_ed2k"}
        legacy["enable_magnet"] = False
        self.assertIsNone(plugin._map_resource(
            {"share_link": "ed2k://|file|a.mkv|1|ABC|/",
             "title": "t"}, "t", legacy))

    def test_handle_message_offline_and_want_123(self):
        # 只有离线资源时也能识别转存（分享优先、离线兜底）
        orig = plugin._api
        plugin._api = lambda *a, **k: {"resources": [
            {"share_link": "magnet:?xt=urn:btih:abc", "title": "磁力版"}]}
        self.addCleanup(setattr, plugin, "_api", orig)
        out = plugin.handle_message(
            {"links": ["https://jying.top/movie/7"], "provider": "123"},
            self.ctx())
        self.assertTrue(out["claimed"], out)
        self.assertEqual(out["item"]["link_type"], "offline")
        self.assertEqual(out["item"]["provider"], "123")
        self.assertEqual(out["item"]["resource_type"], "magnet")
        # ED2K 指定 123 不落
        plugin._api = lambda *a, **k: {"resources": [
            {"share_link": "ed2k://|file|a.mkv|1|ABC|/",
             "title": "ED2K版"}]}
        out = plugin.handle_message(
            {"links": ["https://jying.top/movie/7"], "provider": "123"},
            self.ctx())
        self.assertNotIn("item", out)


if __name__ == "__main__":
    unittest.main()
