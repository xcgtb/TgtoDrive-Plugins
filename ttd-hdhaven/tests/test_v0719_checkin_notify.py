"""v0.7.19 签到超时漏通知修复回归（模拟接口，零真实请求）。

场景：签到请求超时（服务端已签、响应没回来）→ 记待补发；
下轮确认已签（already_checked_in）→ 补发一次通知并记已通知日期；
再下轮本地已签跳过，不重复发。正常签到通知不变、只发一次；
站内手动签（无待补发标记）不补发。
"""
import importlib.util
import pathlib
import tempfile
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugin.py"
spec = importlib.util.spec_from_file_location("ttd_hdhaven_plugin", PLUGIN)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

PARAMS = {"user_token": "dummy", "auto_checkin": True,
          "checkin_mode": "gamble", "checkin_time": "00:00",
          "notify_checkin": True, "ttd_token": "x"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctx = {"data_dir": self.tmp.name, "params": dict(PARAMS)}
        self.notifies = []
        self.checkin_calls = 0
        self.mode = "timeout"  # timeout / already / success
        orig_api, orig_notify = plugin._api, plugin._send_notify
        plugin._api = self.fake_api
        plugin._send_notify = self.fake_notify
        self.addCleanup(setattr, plugin, "_api", orig_api)
        self.addCleanup(setattr, plugin, "_send_notify", orig_notify)

    def fake_api(self, method, path, token, body=None, timeout=10,
                 context=None):
        if method == "POST" and path.startswith("/checkin"):
            self.checkin_calls += 1
            if self.mode == "timeout":
                raise plugin.HavenError(
                    "NETWORK", "连不上栖影：The read operation timed out")
            if self.mode == "already":
                return {"already_checked_in": True, "points": 837,
                        "checkin_streak": 11}
            return {"earned": 15, "points": 837, "checkin_streak": 11,
                    "outcome": "小赚", "multiplier": 1.5, "base": 10}
        if method == "GET" and path == "/me":
            return {"nickname": "tester", "id": "tester", "points": 837,
                    "checkin_today": True}
        raise AssertionError("unexpected %s %s" % (method, path))

    def fake_notify(self, params, text, force=False, quick=False):
        self.notifies.append(text)
        return "机器人通知已发送。"

    def state(self):
        path = plugin._scoped_path(self.ctx, "checkin.json",
                                   params=dict(PARAMS))
        return plugin._load_json(path, {})


class TimeoutResend(Base):
    def test_timeout_then_already_resends_once(self):
        today = plugin._today()
        # 第一轮：请求超时抛错，记待补发，没发通知
        with self.assertRaises(plugin.HavenError):
            plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertEqual(self.notifies, [])
        self.assertEqual(self.state().get("notify_pending_date"), today)
        # 第二轮：服务端报已签，补发一次并记已通知日期
        self.mode = "already"
        msg = plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertIn("补发通知", msg)
        self.assertEqual(len(self.notifies), 1)
        self.assertIn("今日已签到", self.notifies[0])
        st = self.state()
        self.assertEqual(st.get("last_notified_date"), today)
        self.assertNotIn("notify_pending_date", st)
        # 第三轮：本地已签跳过，不重复发、不再打签到接口
        calls = self.checkin_calls
        msg = plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertIn("跳过", msg)
        self.assertEqual(len(self.notifies), 1)
        self.assertEqual(self.checkin_calls, calls)

    def test_already_without_pending_no_notify(self):
        # 站内手动签：无待补发标记，保持原样不通知
        self.mode = "already"
        msg = plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertNotIn("补发", msg)
        self.assertEqual(self.notifies, [])

    def test_normal_success_notify_once(self):
        today = plugin._today()
        self.mode = "success"
        msg = plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertIn("机器人通知已发送", msg)
        self.assertEqual(len(self.notifies), 1)
        self.assertIn("获得 15 积分", self.notifies[0])
        st = self.state()
        self.assertEqual(st.get("last_notified_date"), today)
        self.assertNotIn("notify_pending_date", st)
        # 下轮跳过不重复
        plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertEqual(len(self.notifies), 1)

    def test_notify_failure_pending_then_local_resend(self):
        # 正常签到但通知发送失败：记待补发，下轮本地已签分支补发
        today = plugin._today()
        self.mode = "success"
        plugin._send_notify = lambda *a, **k: "机器人通知发送失败：boom"
        plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertEqual(self.state().get("notify_pending_date"), today)
        plugin._send_notify = self.fake_notify
        msg = plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertIn("补发通知", msg)
        self.assertEqual(len(self.notifies), 1)
        # 再下轮不重复
        plugin._checkin(dict(PARAMS), self.ctx, scheduled=True)
        self.assertEqual(len(self.notifies), 1)


if __name__ == "__main__":
    unittest.main()
