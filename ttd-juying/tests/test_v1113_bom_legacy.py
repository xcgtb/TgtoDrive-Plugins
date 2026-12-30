"""v1.1.13 P1#6 配置 BOM 覆盖 + P2 旧开关侧栏跟随。"""
import importlib.util, json, pathlib, tempfile, unittest
ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("juying", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)


class TestBomAndLegacy(unittest.TestCase):
    def test_bom_settings_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            data = pathlib.Path(td) / "data"; data.mkdir()
            settings = pathlib.Path(td) / "settings.json"
            doc = {"params": {"api_key": "keep-key", "ttd_token": "keep-token",
                              "enable_115": True},
                   "other_top": 123}
            settings.write_bytes(b"\xef\xbb\xbf" + json.dumps(doc).encode())
            ctx = {"data_dir": str(data), "params": {}}
            out = plugin._page_save({"enable_115": False}, ctx)
            saved = json.loads(settings.read_text(encoding="utf-8-sig"))
            self.assertEqual(saved["params"]["api_key"], "keep-key")
            self.assertEqual(saved["params"]["ttd_token"], "keep-token")
            self.assertFalse(saved["params"]["enable_115"])
            self.assertEqual(saved["other_top"], 123)
            self.assertEqual(out["secret_saved"],
                             {"api_key": True, "ttd_token": True})

    def test_legacy_offline_switch_sidebar_follows(self):
        legacy = {"enable_115": False, "enable_guangya": False,
                  "enable_123": False,
                  "enable_magnet": False}  # 旧设置无 enable_ed2k
        values, _ = plugin._page_public(legacy)
        self.assertFalse(values["enable_ed2k"])
        self.assertIn("未开启任何来源", plugin._enabled_sources(legacy))
        legacy_on = dict(legacy, enable_magnet=True)
        values, _ = plugin._page_public(legacy_on)
        self.assertTrue(values["enable_ed2k"])
        self.assertIn("ED2K", plugin._enabled_sources(legacy_on))


if __name__ == "__main__":
    unittest.main()
