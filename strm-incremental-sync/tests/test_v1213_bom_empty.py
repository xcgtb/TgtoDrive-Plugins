"""v1.2.13 P1#6 配置 BOM 覆盖 + P2 空回执误报已提交。"""
import importlib.util, json, pathlib, tempfile, unittest
ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("inc", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)


class TestBomAndEmptyReceipt(unittest.TestCase):
    def test_bom_settings_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            data = pathlib.Path(td) / "data"; data.mkdir()
            settings = pathlib.Path(td) / "settings.json"
            doc = {"params": {"token": "keep-token", "provider": "115"},
                   "other_top": 123}
            settings.write_bytes(b"\xef\xbb\xbf" + json.dumps(doc).encode())
            ctx = {"data_dir": str(data), "params": {}}
            out = plugin._page_save({"provider": "123"}, ctx)
            saved = json.loads(settings.read_text(encoding="utf-8-sig"))
            self.assertEqual(saved["params"]["token"], "keep-token")
            self.assertEqual(saved["params"]["provider"], "123")
            self.assertEqual(saved["other_top"], 123)
            self.assertTrue(out["token_saved"])

    def test_empty_receipt_not_reported_submitted(self):
        orig = plugin._call
        self.addCleanup(setattr, plugin, "_call", orig)
        ctx = {"data_dir": "/tmp", "params": {"token": "t", "provider": "115"}}
        for receipt in ({}, {"message": "已提交"}, []):
            plugin._call = lambda *a, _r=receipt, **k: (200, _r, "{}")
            with self.assertRaises(RuntimeError) as cm:
                plugin._page_extra("run_now", {}, ctx)
            self.assertIn("无明确确认", str(cm.exception))
        plugin._call = lambda *a, **k: (200, {"success": True}, "{}")
        out = plugin._page_extra("run_now", {}, ctx)
        self.assertIn("已提交", out["message"])


if __name__ == "__main__":
    unittest.main()
