"""复核第4节：settings.json 截断损坏时侧栏保存不覆盖原字节。

无旧参数（context 不带 params）时旧实现把读失败当空配置整份覆盖，
截断文件里残存的 api_key/ttd_token 一并丢失。修复后：损坏拒绝保存
并提示修复，仅文件不存在才初始化。
运行：python3 -m unittest discover -s ttd-juying/tests
"""
import importlib.util, json, pathlib, tempfile, unittest
ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("juying_recheck4", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)

TRUNCATED = b'{"params": {"api_key": "keep-key", "ttd_token": "keep-token", "enable_115": tru'


class TestCorruptSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = pathlib.Path(self.tmp.name) / "data"; self.data.mkdir()
        self.settings = pathlib.Path(self.tmp.name) / "settings.json"
        self.ctx = {"data_dir": str(self.data)}  # 无旧参数

    def test_truncated_save_refused_bytes_kept(self):
        self.settings.write_bytes(TRUNCATED)
        with self.assertRaises(ValueError) as cm:
            plugin.handle_page_action(
                "save_settings", {"enable_115": False}, self.ctx)
        self.assertIn("损坏", str(cm.exception))
        self.assertIn("修复", str(cm.exception))
        self.assertEqual(self.settings.read_bytes(), TRUNCATED)

    def test_truncated_save_refused_even_with_old_params(self):
        self.settings.write_bytes(TRUNCATED)
        ctx = dict(self.ctx, params={"api_key": "old"})
        with self.assertRaises(ValueError):
            plugin.handle_page_action(
                "save_settings", {"enable_115": False}, ctx)
        self.assertEqual(self.settings.read_bytes(), TRUNCATED)

    def test_empty_and_non_object_refused_bytes_kept(self):
        for raw in (b"", b"[]", b'"x"', b'{"params": "x"}'):
            self.settings.write_bytes(raw)
            with self.assertRaises(ValueError, msg=raw):
                plugin.handle_page_action(
                    "save_settings", {"enable_115": False}, self.ctx)
            self.assertEqual(self.settings.read_bytes(), raw)

    def test_missing_file_initializes(self):
        out = plugin.handle_page_action(
            "save_settings", {"enable_115": False}, self.ctx)
        self.assertEqual(out["message"], "设置已保存")
        saved = json.loads(self.settings.read_text(encoding="utf-8"))
        self.assertFalse(saved["params"]["enable_115"])
        self.assertEqual(saved["params"]["action"], "scheduled")

    def test_get_settings_corrupt_readonly_with_hint(self):
        self.settings.write_bytes(TRUNCATED)
        out = plugin.handle_page_action("get_settings", {}, self.ctx)
        self.assertEqual(self.settings.read_bytes(), TRUNCATED)
        self.assertTrue(any("损坏" in s and "修复" in s
                            for s in out.get("status") or []), out)

    def test_reset_saved_action_keeps_corrupt_bytes(self):
        self.settings.write_bytes(TRUNCATED)
        plugin._reset_saved_action(self.ctx)
        self.assertEqual(self.settings.read_bytes(), TRUNCATED)


if __name__ == "__main__":
    unittest.main()
