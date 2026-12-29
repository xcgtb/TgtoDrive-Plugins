"""v1.1.8 类型字段与栖影/盘搜同口径：resource_type/pan_type/
target_provider，离线分 magnet/ed2k。"""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_juying_plugin_v118",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
PARAMS = {"enable_115": True, "enable_guangya": True,
          "enable_magnet": True}


class TypeFieldsTest(unittest.TestCase):
    def test_share_type_fields(self):
        item, provider = plugin._map_resource(
            {"share_link": "https://www.guangyapan.com/s/abc",
             "resource_type": "guangya", "title": "测试片"},
            "测试片", PARAMS)
        self.assertEqual(provider, "guangya")
        self.assertEqual(item["resource_type"], "guangya")
        self.assertEqual(item["pan_type"], "guangya")
        self.assertEqual(item["target_provider"], "guangya")

    def test_ed2k_type_fields(self):
        item, provider = plugin._map_resource(
            {"share_link": "ed2k://|file|a.mkv|1|ABC|/",
             "title": "测试片"}, "测试片", PARAMS)
        self.assertEqual(provider, "")
        self.assertEqual(item["link_type"], "offline")
        self.assertEqual(item["resource_type"], "ed2k")
        self.assertEqual(item["pan_type"], "ed2k")
        self.assertEqual(item["target_provider"], "115")

    def test_magnet_type_fields(self):
        item, _ = plugin._map_resource(
            {"share_link": "magnet:?xt=urn:btih:abc",
             "title": "测试片"}, "测试片", PARAMS)
        self.assertEqual(item["resource_type"], "magnet")
        self.assertEqual(item["pan_type"], "magnet")
        self.assertEqual(item["target_provider"], "115")


if __name__ == "__main__":
    unittest.main()
