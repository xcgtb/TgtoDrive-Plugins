# -*- coding: utf-8 -*-
"""v0.7.32：机器人/频道开关搬侧栏设置，保存 PATCH 同步本体。"""
import importlib.util, io, json, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("hdhaven2", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)
JS = (ROOT / "page.js").read_text(encoding="utf-8")
HTML = (ROOT / "page.html").read_text(encoding="utf-8")

class FakeResp:
    def __init__(self, doc): self.doc = doc
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return json.dumps(self.doc).encode()

class T(unittest.TestCase):
    def setUp(self): plugin._MSG_CACHE.clear()
    def test_read_and_sync(self):
        calls = []
        state = {"bot": False, "channel": True, "max_points": 10, "daily_points": 500}
        def fake(req, timeout=None):
            calls.append((req.get_method(), req.full_url,
                          json.loads(req.data) if req.data else None))
            if req.get_method() == "PATCH":
                state.update(calls[-1][2]["messages"]); return FakeResp({"success": True})
            return FakeResp({"data": {"sources": [
                {"key": "plugin:ttd-hdhaven:hdhaven", "messages": dict(state)}]}})
        with mock.patch.object(plugin.urllib.request, "urlopen", fake):
            ms = plugin._message_settings({"ttd_token": "tok"})
            self.assertTrue(ms["available"]); self.assertFalse(ms["bot"]); self.assertTrue(ms["channel"])
            msg = plugin._sync_message_settings({"ttd_token": "tok"},
                {"msg_bot": True, "msg_channel": True,
                 "msg_max_points": 10, "msg_daily_points": 500})
            self.assertIn("已同步本体", msg); self.assertTrue(state["bot"])
            patch = [c for c in calls if c[0] == "PATCH"]
            self.assertEqual(len(patch), 1)
            self.assertTrue(patch[0][1].endswith("/api/toolbox/plugins/ttd-hdhaven/media-sources/hdhaven"))
            # 与现值相同不重复 PATCH
            plugin._MSG_CACHE.clear()
            self.assertEqual(plugin._sync_message_settings({"ttd_token": "tok"},
                {"msg_bot": True, "msg_channel": True,
                 "msg_max_points": 10, "msg_daily_points": 500}), "")
            self.assertEqual(len([c for c in calls if c[0] == "PATCH"]), 1)
    def test_no_token_no_clobber(self):
        ms = plugin._message_settings({})
        self.assertFalse(ms["available"])
        self.assertIn("未同步", plugin._sync_message_settings({},
            {"msg_bot": False, "msg_channel": False,
             "msg_max_points": 0, "msg_daily_points": 0}))
        # payload 无该组字段直接跳过（保存其他设置不误关）
        self.assertEqual(plugin._sync_message_settings({"ttd_token": "tok"}, {}), "")
    def test_frontend_fields(self):
        for name in ("msg_bot", "msg_channel", "msg_max_points", "msg_daily_points"):
            self.assertIn(name, JS)
        self.assertIn("机器人及消息接口", JS); self.assertIn("频道监控", JS)
        self.assertIn("applyMessageState", JS); self.assertIn("messageAvailable", JS)
        self.assertIn("机器人开关", HTML)
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertIn("v" + m["version"],
                      (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0])
if __name__ == "__main__":
    unittest.main()
