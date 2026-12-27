"""栖影 v0.7.16 第五轮复查 E 回归：BOM 设置不被状态页覆盖。

附录用例（带 BOM 有效 JSON 调 get_settings 后原样保留）先复现跑红，
修复后转绿；另补 get_settings 只读、损坏文件不覆盖、保存拒绝覆盖
损坏文件、自动签到关闭提示指向。
运行：python3 -m unittest discover -s ttd-hdhaven/tests
不连接真实栖影账号。
"""
import importlib.util
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_hdhaven_recheck5",
                                              ROOT / "plugin.py")
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)

DOC = {"params": {"action": "scheduled", "auto_checkin": False,
                  "enable_magnet": False, "checkin_time": "03:10",
                  "checkin_mode": "gamble"}}


class HavenSettingsBOM(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = pathlib.Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.path = pathlib.Path(self.tmp.name) / "settings.json"
        self.ctx = {"data_dir": str(self.data)}

    def test_status_keeps_settings_with_bom(self):  # 附录原样
        self.path.write_text(json.dumps(DOC), encoding="utf-8-sig")
        hd.handle_page_action("get_settings", {}, self.ctx)
        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8-sig")), DOC)

    def test_get_settings_is_readonly_even_when_action_wrong(self):
        doc = {"params": dict(DOC["params"], action="checkin")}
        raw = json.dumps(doc).encode("utf-8-sig")
        self.path.write_bytes(raw)
        out = hd.handle_page_action("get_settings", {}, self.ctx)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertFalse(out["values"]["auto_checkin"])
        self.assertEqual(out["values"]["checkin_time"], "03:10")

    def test_get_settings_corrupt_file_not_overwritten(self):
        raw = b"\xef\xbb\xbf{not json"
        self.path.write_bytes(raw)
        out = hd.handle_page_action("get_settings", {}, self.ctx)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertTrue(any("读取失败" in s or "损坏" in s
                            for s in out.get("status") or []), out)

    def test_save_refuses_to_overwrite_corrupt_file(self):
        raw = b"{not json"
        self.path.write_bytes(raw)
        with self.assertRaises(Exception):
            hd.handle_page_action(
                "save_settings", {"auto_checkin": True}, self.ctx)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_save_bom_file_preserves_other_params(self):
        self.path.write_text(json.dumps(DOC), encoding="utf-8-sig")
        hd.handle_page_action(
            "save_settings", {"auto_checkin": True}, self.ctx)
        saved = json.loads(self.path.read_text(encoding="utf-8-sig"))
        self.assertTrue(saved["params"]["auto_checkin"])
        self.assertEqual(saved["params"]["checkin_mode"], "gamble")
        self.assertEqual(saved["params"]["checkin_time"], "03:10")
        self.assertFalse(saved["params"]["enable_magnet"])

    def test_auto_checkin_off_hint_points_to_plugin_settings(self):
        lines = hd._page_status({"auto_checkin": False,
                                 "action": "scheduled"}, self.ctx)
        hint = [x for x in lines if "自动签到" in x]
        self.assertTrue(hint, lines)
        self.assertNotIn("下方开关", hint[0])
        self.assertIn("我的插件", hint[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
