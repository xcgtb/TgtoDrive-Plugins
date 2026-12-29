"""守门 v0.3.18 / 本体 v8.10.39 协议适配回归。

heartbeat 声明、重复执行保护（整轮互斥锁 + 保存动作纠正回
定时 + 间隔门）、未配置心跳友好跳过。判定逻辑版本不变，
旧判定缓存不失效。全部本地模拟，不联网不移动。
"""
import importlib.util
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_share_v39",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class ManifestV39(unittest.TestCase):
    def test_version_heartbeat_default_scheduled(self):
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(m["version"], "0.3.26")
        self.assertEqual(plugin.__version__, "0.3.26")
        # v0.3.24 目录类型单查改判定：缓存版本变化，旧拦截缓存失效重判
        self.assertEqual(plugin.LOGIC_VERSION, "0.3.23-typehint")
        self.assertEqual(m["heartbeat"], {"cron": "*/5 * * * *"})
        # v0.3.26 一次性配置（目录/间隔/备份）放表单最下面
        self.assertEqual([i["name"] for i in m["inputs"]],
                         ["token", "enabled", "check_completeness",
                          "cleanup_enabled", "self_share_priority",
                          "staging_folder_id", "interval_minutes",
                          "backup_retention_days"])
        self.assertEqual(m["sidebar"]["label"], "守门分享")
        names=[i["name"] for i in m["inputs"]]
        self.assertNotIn("dry_run", names)
        self.assertNotIn("single_item_mode", names)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v0.3.18", readme)
        self.assertIn("自动心跳", readme)


class RepeatProtection(unittest.TestCase):
    def _ctx(self, d, params=None):
        data = pathlib.Path(d) / "data"
        data.mkdir(exist_ok=True)
        return {"data_dir": str(data)}, data

    def test_lock_held_round_skips(self):
        with tempfile.TemporaryDirectory() as d:
            ctx, data = self._ctx(d)
            params = {"action": "scheduled", "token": "t",
                      "staging_folder_id": "影视媒体库"}
            lock = plugin._LedgerLock(plugin.Ctx(params, ctx))
            self.assertTrue(lock.acquire())
            try:
                with mock.patch.object(
                        plugin, "_run_check",
                        side_effect=AssertionError("撞车轮不许跑")):
                    out = plugin.run(params, ctx)
            finally:
                lock.release()
            self.assertIn("已有守门检查正在运行", out["message"])

    def test_manual_check_resets_saved_action_to_scheduled(self):
        with tempfile.TemporaryDirectory() as d:
            ctx, data = self._ctx(d)
            settings = pathlib.Path(d) / "settings.json"
            settings.write_text(json.dumps(
                {"params": {"action": "check", "token": "keep-me",
                            "staging_folder_id": "影视媒体库",
                            "interval_minutes": 30}}), encoding="utf-8")
            params = {"action": "check", "token": "t",
                      "staging_folder_id": "影视媒体库"}
            with mock.patch.object(plugin, "_run_check",
                                   return_value={"message": "ok"}):
                plugin.run(params, ctx)
            saved = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(saved["params"]["action"], "scheduled")
            # 其余设置原样保留
            self.assertEqual(saved["params"]["token"], "keep-me")
            self.assertEqual(saved["params"]["interval_minutes"], 30)

    def test_scheduled_interval_gate_skips_without_release(self):
        with tempfile.TemporaryDirectory() as d:
            ctx, data = self._ctx(d)
            led = plugin._empty_ledger()
            led["last_check"] = int(time.time())
            led["released"] = {"1": {"name": "甲"}}
            (data / "ledger.json").write_text(
                json.dumps(led, ensure_ascii=False), encoding="utf-8")
            params = {"action": "scheduled", "token": "t",
                      "staging_folder_id": "影视媒体库",
                      "interval_minutes": 30}
            # 间隔门在收集/移动之前：resolve_staging 之后、target 之前
            # 需 mock 目录解析避免联网
            with mock.patch.object(plugin, "resolve_staging",
                                   return_value=("100", "监控目录")), \
                    mock.patch.object(
                        plugin, "collect_units",
                        side_effect=AssertionError("间隔内不许收集")):
                out = plugin.run(params, ctx)
            self.assertIn("不足30分钟", out["message"])
            after = json.loads((data / "ledger.json").read_text(
                encoding="utf-8"))
            self.assertEqual(len(after.get("released") or {}), 1)

    def test_heartbeat_unconfigured_skips_not_error(self):
        with tempfile.TemporaryDirectory() as d:
            ctx, data = self._ctx(d)
            out = plugin.run({"action": "scheduled"}, ctx)
            self.assertIn("未填 OpenAPI 令牌", out["message"])
            out = plugin.run({"action": "scheduled", "token": "t"}, ctx)
            self.assertIn("未填监控目录", out["message"])
            # 缺 action 按定时处理（心跳），同样友好跳过
            out = plugin.run({}, ctx)
            self.assertIn("未填 OpenAPI 令牌", out["message"])


if __name__ == "__main__":
    unittest.main()
