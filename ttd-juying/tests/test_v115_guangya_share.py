"""v1.1.5 光鸭转存同款 bug 回归：提取码拼链接 + 规范 provider。

同栖影 v0.7.20：提取码单独放 password、链接不带 code 参数、
resolve 不回 provider 时，本体只认 share_url 缺码转存失败。
"""
import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_juying_plugin_v115",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

PARAMS = {"api_key": "key-A-secret", "auto_checkin": False,
          "enable_115": True, "enable_guangya": True,
          "enable_magnet": True, "notify_checkin": False}
GY = "https://www.guangyapan.com/s/abc123"


class GuangyaShareTest(unittest.TestCase):
    def test_map_guangya_embeds_code_and_provider(self):
        item, provider = plugin._map_resource(
            {"share_link": GY, "resource_type": "guangya",
             "title": "测试片 2160p", "extraction_code": "x9k2"},
            "测试片", PARAMS)
        self.assertEqual(provider, "guangya")
        self.assertEqual(item["provider"], "guangya")
        self.assertEqual(item["url"], GY)
        self.assertEqual(item["password"], "x9k2")

    def test_map_115_embeds_password(self):
        item, provider = plugin._map_resource(
            {"share_link": "https://115.com/s/abc", "resource_type": "115",
             "title": "测试片 1080p", "access_code": "1234"},
            "测试片", PARAMS)
        self.assertEqual(provider, "115")
        self.assertEqual(item["provider"], "115")
        self.assertEqual(item["url"], "https://115.com/s/abc?password=1234")
        self.assertEqual(item["password"], "1234")

    def test_existing_code_param_not_overridden(self):
        item, _ = plugin._map_resource(
            {"share_link": GY + "?code=orig", "resource_type": "光鸭",
             "title": "测试片", "extraction_code": "other"},
            "测试片", PARAMS)
        self.assertEqual(item["url"], GY)

    def test_pwd_normalized_to_password(self):
        out = plugin.resolve_resource(
            {"url": GY + "?pwd=old", "provider": "guangya"},
            "transfer", {})
        self.assertEqual(out["share_url"], GY)
        self.assertEqual(out["password"], "old")

    def test_resolve_guangya_chinese_provider(self):
        out = plugin.resolve_resource(
            {"url": GY, "provider": "光鸭", "password": "x9k2"},
            "transfer", {})
        self.assertEqual(out, {"share_url": GY,
                               "provider": "guangya",
                               "points_spent": 0, "password": "x9k2"})

    def test_resolve_infers_provider_from_host(self):
        out = plugin.resolve_resource(
            {"url": GY, "password": "x9k2"}, "transfer", {})
        self.assertEqual(out["provider"], "guangya")
        self.assertEqual(out["share_url"], GY)
        out = plugin.resolve_resource(
            {"url": "https://115.com/s/abc", "password": "1234"},
            "copy_link", {})
        self.assertEqual(out["provider"], "115")
        self.assertEqual(out["share_url"],
                         "https://115.com/s/abc?password=1234")

    def test_handle_message_guangya(self):
        orig = plugin._api
        plugin._api = lambda *a, **k: {"resources": [
            {"share_link": GY, "resource_type": "guangya",
             "title": "测试片 2160p", "extraction_code": "x9k2"}]}
        self.addCleanup(setattr, plugin, "_api", orig)
        with tempfile.TemporaryDirectory() as tmp:
            out = plugin.handle_message(
                {"links": ["https://jying.top/movie/7"]},
                {"data_dir": tmp, "params": dict(PARAMS)})
        self.assertTrue(out["claimed"], out)
        self.assertEqual(out["item"]["provider"], "guangya")
        self.assertEqual(out["item"]["share_url"], GY)
        self.assertEqual(out["item"]["password"], "x9k2")


if __name__ == "__main__":
    unittest.main()
