# -*- coding: utf-8 -*-
"""v1.2.7：状态绿点行对齐栖影；令牌命名统一 OpenAPI 令牌。"""
import importlib.util, json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("juying", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
JS = (ROOT / "page.js").read_text(encoding="utf-8")
CSS = (ROOT / "page.css").read_text(encoding="utf-8")
HTML = (ROOT / "page.html").read_text(encoding="utf-8")

class T(unittest.TestCase):
    def test_rows_green_dot_state(self):
        rows = plugin._page_status_rows({"api_key": "secret-key-value", "ttd_token": "secret-token-value", "notify_checkin": True})
        self.assertEqual([r["label"] for r in rows],
                         ["聚影 API Key", "OpenAPI 令牌", "签到通知", "机器人 /juying", "频道监控"])
        self.assertTrue(all(r["ok"] for r in rows[:3]))
        self.assertNotIn("secret-", json.dumps(rows, ensure_ascii=False))
        rows = plugin._page_status_rows({})
        self.assertFalse(rows[0]["ok"]); self.assertFalse(rows[1]["ok"])
        self.assertTrue(rows[2]["ok"])  # 通知默认开
        rows = plugin._page_status_rows({"notify_checkin": False})
        self.assertEqual(rows[2]["value"], "关"); self.assertFalse(rows[2]["ok"])

    def test_token_label_openapi(self):
        inputs = {i["name"]: i for i in MANIFEST["inputs"]}
        self.assertEqual(inputs["ttd_token"]["label"], "OpenAPI 令牌")
        self.assertEqual(inputs["ttd_token"]["type"], "password")
        self.assertEqual(inputs["ttd_token"]["default"], "")
        self.assertNotIn("ttd_token", MANIFEST["settings_section"]["fields"])

    def test_frontend_dots(self):
        self.assertIn("sp-dot", JS); self.assertIn(".sp-dot.ok", CSS)
        self.assertIn('id="sp-status-panel"', HTML); self.assertIn("<h2>状态</h2>", HTML)
        self.assertIn("status_rows", JS)
        self.assertNotIn("TTD 令牌", JS + HTML)

if __name__ == "__main__":
    unittest.main()
