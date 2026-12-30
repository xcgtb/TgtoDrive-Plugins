"""栖影 v0.7.28 侧栏面板：panel 全读本地真实状态，不打接口、不编造。

账号缓存须同令牌才显示；额度本地计数；签到/心跳本地记录；
令牌只回已保存布尔。前端卡片/chips/进度条静态断言。
运行：python3 -m unittest discover -s ttd-hdhaven/tests
"""
import importlib.util
import json
import pathlib
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_hdhaven_v0728",
                                              ROOT / "plugin.py")
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)


class PanelData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = pathlib.Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.ctx = {"data_dir": str(self.data), "params": {}}
        self.params = {"action": "scheduled", "auto_checkin": True,
                       "checkin_mode": "gamble", "checkin_time": "00:05",
                       "notify_checkin": True, "enable_115": True,
                       "enable_guangya": False, "enable_ed2k": True,
                       "enable_magnet": False, "ed2k_target": "guangya"}

    def test_empty_state_no_fake_values(self):
        p = hd._page_panel(self.params, self.ctx)
        self.assertFalse(p["authorized"])
        self.assertIsNone(p["points"])       # 无缓存不编积分
        self.assertIsNone(p["nickname"])
        self.assertEqual(p["quota"]["used"], 0)
        self.assertIsNone(p["quota"]["limit"])
        self.assertIsNone(p["quota"]["remaining"])
        self.assertFalse(p["checkin"]["done"])
        self.assertIsNone(p["heartbeat_at"])
        self.assertFalse(p["token_saved"])
        self.assertEqual([r["on"] for r in p["resources"]],
                         [True, False, True, False])
        self.assertEqual(p["offline_target"], "光鸭")

    def test_real_local_state(self):
        (self.data / "token.json").write_text(json.dumps({
            "access_token": "tok-abc", "nickname": "测试号",
            "level": {"name": "观影爱好者"}, "points": 1234,
            "status_at": int(time.time())}), encoding="utf-8")
        params = dict(self.params, user_token="tok-abc",
                      ttd_token="secret-xyz")
        hd._save_json(hd._scoped_path(self.ctx, "checkin.json",
                                      params=params),
                      {"last_checkin_date": hd._today(), "streak": 9})
        hd._save_json(hd._scoped_path(self.ctx, "quota_usage.json",
                                      token="tok-abc"),
                      {"date": hd._today(), "count": 1, "limit": 2000})
        (self.data / "heartbeat.json").write_text(
            json.dumps({"at": int(time.time()) - 120}), encoding="utf-8")
        p = hd._page_panel(params, self.ctx)
        self.assertTrue(p["authorized"])
        self.assertEqual(p["nickname"], "测试号")
        self.assertEqual(p["level"], "观影爱好者")
        self.assertEqual(p["points"], 1234)
        self.assertTrue(p["checkin"]["done"])
        self.assertEqual(p["checkin"]["streak"], 9)
        self.assertEqual(p["quota"],
                         {"used": 1, "limit": 2000, "remaining": 1999,
                          "exceeded": False})
        self.assertTrue(p["token_saved"])
        self.assertNotIn("secret-xyz", json.dumps(p))
        self.assertNotIn("tok-abc", json.dumps(p))

    def test_stale_account_cache_not_shown_after_switch(self):
        (self.data / "token.json").write_text(json.dumps({
            "access_token": "old-tok", "nickname": "旧号",
            "points": 999}), encoding="utf-8")
        p = hd._page_panel(dict(self.params, user_token="new-tok"), self.ctx)
        self.assertTrue(p["authorized"])
        self.assertIsNone(p["nickname"])     # 换号不串旧账号缓存
        self.assertIsNone(p["points"])

    def test_quota_line_no_duplicate_prefix(self):
        lines = hd._page_status(self.params, self.ctx)
        hit = [x for x in lines if "额度" in x]
        self.assertEqual(len(hit), 1)
        self.assertFalse(hit[0].startswith("今日额度：今日额度"))

    def test_page_get_includes_panel_readonly(self):
        r = hd.handle_page_action("get_settings", {}, self.ctx)
        self.assertIn("panel", r)
        self.assertIn("status", r)
        self.assertFalse((pathlib.Path(self.tmp.name)
                          / "settings.json").exists())  # 只读不写回


class PanelFrontend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "page.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "page.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "page.css").read_text(encoding="utf-8")

    def test_cards_chips_bar_present(self):
        for token in ("sp-kpis", "sp-resources", "sp-auth-pill"):
            self.assertIn(token, self.html)
        for token in ("renderPanel", "r.panel", "sp-bar", "sp-chip",
                      "连续", "剩余", "同步", "分钟前"):
            self.assertIn(token, self.js)
        for token in (".sp-kpis", ".sp-bar", ".sp-chip", ".sp-cols"):
            self.assertIn(token, self.css)

    def test_no_token_mapping_no_autorefresh_fullwidth(self):
        self.assertNotIn("ttd_token", self.html + self.js)
        self.assertIn("save_settings", self.js)  # v0.7.29 侧栏设置区
        self.assertNotIn("setInterval", self.js)
        self.assertIn("max-width:none", self.css)   # 全屏不回框
        self.assertIn("wasOpen", self.js)           # 自检展开保留


if __name__ == "__main__":
    unittest.main()
