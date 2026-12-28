"""追更 v1.10.16 / 本体 v8.10.39 协议适配回归。

heartbeat 声明、settings_section 设置卡、总开关关/未填令牌
心跳零检索请求但恢复按钮注入。全部模拟，不联网。
"""
import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_chase_v39",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class ManifestV39(unittest.TestCase):
    def test_version_heartbeat_settings_card(self):
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(m["version"], "1.10.16")
        self.assertEqual(plugin.__version__, "1.10.16")
        self.assertEqual(m["heartbeat"], {"cron": "*/5 * * * *"})
        names = [i["name"] for i in m["inputs"]]
        fields = m["settings_section"]["fields"]
        self.assertEqual(fields, ["enabled", "hdhaven_enabled",
                                  "hdhaven_global_max_points",
                                  "hdhaven_daily_budget"])
        self.assertTrue(set(fields) <= set(names))
        # 令牌（密码）与运行动作不进设置卡，卡外保存不被覆盖
        self.assertNotIn("token", fields)
        self.assertNotIn("hdhaven_token", fields)
        self.assertNotIn("action", fields)
        comps = m["settings_section"]["ui"]["components"]
        self.assertEqual([c["name"] for c in comps], fields)
        self.assertEqual(m["sidebar"][0]["label"], "追更订阅")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v1.10.16", readme)
        self.assertIn("自动心跳", readme)


class HeartbeatZeroRequest(unittest.TestCase):
    def test_master_switch_off_zero_requests(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(
                    plugin, "chase_fix",
                    side_effect=AssertionError("关开关不许查")), \
                    mock.patch.object(
                        plugin, "ensure_detail",
                        return_value=(True, "按钮已恢复")) as ensure:
                out = plugin.run({"action": "fix", "enabled": False,
                                  "token": "t"}, {"data_dir": d})
            ensure.assert_called_once()  # 关开关也要恢复按钮注入
            self.assertIn("按钮已恢复", out["message"])
            self.assertIn("总开关已关闭", out["message"])
            self.assertTrue((pathlib.Path(d) / "heartbeat.json").exists())

    def test_no_token_heartbeat_skips_zero_requests(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(
                    plugin, "chase_fix",
                    side_effect=AssertionError("无令牌不许查")), \
                    mock.patch.object(
                        plugin, "ensure_detail",
                        return_value=(False, "")) as ensure:
                out = plugin.run({"action": "fix", "enabled": True},
                                 {"data_dir": d})
            ensure.assert_called_once()  # 无令牌也要恢复按钮注入
            self.assertIn("未填 OpenAPI 令牌", out["message"])
            self.assertTrue((pathlib.Path(d) / "heartbeat.json").exists())


if __name__ == "__main__":
    unittest.main()
