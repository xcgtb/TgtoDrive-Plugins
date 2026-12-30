# -*- coding: utf-8 -*-
"""v1.2.11 新逻辑适配：令牌只在实用工具、配置折叠置底、展开刷新
不闪、网盘文案动态、前后端文案复核（README 详细不删减）。"""
import importlib.util
import json
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "page.js").read_text(encoding="utf-8")
HTML = (ROOT / "page.html").read_text(encoding="utf-8")
CSS = (ROOT / "page.css").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
ROOT_README = (ROOT.parent / "README.md").read_text(encoding="utf-8")
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
CONFIG = json.loads(re.search(r"const CONFIG = (\{.*?\});\nconst root",
                              JS, re.S).group(1))

sys.modules.setdefault("requests", types.ModuleType("requests"))
spec = importlib.util.spec_from_file_location("incr_plugin", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def ctx(tmp, params=None):
    data_dir = Path(tmp) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return {"data_dir": str(data_dir), "params": params or {}}


def saved_params(tmp):
    doc = json.loads((Path(tmp) / "settings.json").read_text(encoding="utf-8"))
    return doc["params"]


class TestTokenOnlyInToolbox(unittest.TestCase):
    def test_token_field_standard_form(self):
        # 全插件标准：password + default 空 + 无 placeholder，本体回显小眼睛
        token = [i for i in MANIFEST["inputs"] if i["name"] == "token"][0]
        self.assertEqual((token["type"], token["default"]),
                         ("password", ""))
        self.assertNotIn("placeholder", token)
        self.assertNotIn("••••", json.dumps(MANIFEST, ensure_ascii=False))
        self.assertNotIn("••••", (ROOT / "plugin.py").read_text(encoding="utf-8"))

    def test_sidebar_no_token_mapping(self):
        self.assertEqual([f["name"] for f in CONFIG["fields"]],
                         ["provider", "only", "wait_seconds"])
        self.assertEqual([f[0] for f in plugin._PAGE_FIELDS],
                         ["provider", "only", "wait_seconds"])
        self.assertNotIn('id="f-token"', JS)
        self.assertIn("令牌在实用工具填", HTML)

    def test_get_settings_token_saved_bool_no_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = plugin.handle_page_action(
                "get_settings", {}, ctx(tmp, {"token": "sekret",
                                              "provider": "guangya"}))
            self.assertTrue(out["token_saved"])
            self.assertNotIn("sekret", json.dumps(out, ensure_ascii=False))
            self.assertNotIn("token", out["values"])
            self.assertEqual(out["status"],
                             ["网盘 光鸭 · 令牌已保存 ✓"])
            out2 = plugin.handle_page_action("get_settings", {}, ctx(tmp))
            self.assertFalse(out2["token_saved"])
            self.assertIn("令牌未填 ✗，到实用工具填写", out2["status"][0])

    def test_save_ignores_sidebar_token_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = ctx(tmp, {"token": "real-token"})
            out = plugin.handle_page_action(
                "save_settings",
                {"provider": "123", "only": "", "wait_seconds": 60,
                 "token": "evil", "clear_token": True}, c)
            self.assertTrue(out["token_saved"])
            self.assertEqual(saved_params(tmp)["token"], "real-token")
            self.assertEqual(saved_params(tmp)["provider"], "123")

    def test_save_without_token_ok_run_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = ctx(tmp)
            out = plugin.handle_page_action(
                "save_settings",
                {"provider": "115", "only": "", "wait_seconds": 300}, c)
            self.assertFalse(out["token_saved"])
            with self.assertRaisesRegex(ValueError, "令牌未填.*实用工具"):
                plugin.handle_page_action("run_now", {}, c)
        with self.assertRaisesRegex(ValueError, "令牌未填.*实用工具"):
            plugin.run({"provider": "115", "token": ""}, {})


class TestConfigAtBottomExpandPreserved(unittest.TestCase):
    def test_config_details_bottom_default_closed(self):
        self.assertLess(HTML.index('id="sp-status"'),
                        HTML.index('id="sp-btns"'))
        self.assertLess(HTML.index('id="sp-btns"'),
                        HTML.index('id="sp-config"'))
        self.assertIn('<details class="sp-config" id="sp-config">', HTML)
        self.assertNotIn("open", HTML.split('id="sp-config"')[1].split(">")[0])
        self.assertIn("配置（一次）", HTML)
        self.assertIn(".sp-config summary", CSS)

    def test_refresh_preserves_expand_no_flash(self):
        self.assertIn("configOpen = cfgEl.open", JS)
        self.assertIn("cfgEl.open = configOpen", JS)
        self.assertIn("key === lastLoadKey", JS)       # 没变不重渲染
        self.assertIn("if (!first && isDirty())", JS)  # 改动中不冲掉
        self.assertIn("if (first) { refreshSaveBar(); banner('正在加载设置…'); }",
                      JS)                               # 刷新不闪加载条
        self.assertIn("cfgEl.open = true", JS)          # 校验出错自动展开定位
        self.assertIn("addEventListener('toggle'", JS)


class TestDynamicProviderCopy(unittest.TestCase):
    def test_status_label_per_provider(self):
        for value, label in (("115", "115"), ("123", "123"),
                             ("guangya", "光鸭")):
            line = plugin._page_status(
                {"provider": value, "token": "t"}, {})[0]
            self.assertEqual(line, "网盘 %s · 令牌已保存 ✓" % label)
            self.assertNotIn("guangya", line)

    def test_frontend_status_dynamic(self):
        self.assertIn("function providerLabel(value)", JS)
        self.assertIn("providerLabel(provider)", JS)
        self.assertIn("renderStatus();\n  refreshSaveBar();", JS)
        self.assertNotIn("定时签到", JS)  # 残留写死文案已清

    def test_run_now_message_dynamic(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = ctx(tmp, {"token": "t", "provider": "guangya"})
            with mock.patch.object(plugin, "_request",
                                   return_value={"success": True}) as req:
                out = plugin.handle_page_action("run_now", {}, c)
            self.assertIn("已提交光鸭增量同步", out["message"])
            self.assertTrue(out["token_saved"])
            self.assertEqual(req.call_args[0][3], "t")

    def test_no_groups_message_dynamic(self):
        with mock.patch.object(plugin, "_request",
                               return_value={"groups": []}):
            out = plugin._run_once(
                {"provider": "guangya", "token": "t"}, {})
        self.assertIn("当前网盘（光鸭）", out["message"])


class TestFrontBackCopySync(unittest.TestCase):
    def test_manifest_py_equals_plugin_json(self):
        for key in ("version", "description", "inputs", "ui", "sidebar"):
            self.assertEqual(plugin.PLUGIN_MANIFEST[key], MANIFEST[key], key)

    def test_sidebar_fields_synced_with_inputs(self):
        inputs = {i["name"]: i for i in MANIFEST["inputs"]}
        for f in CONFIG["fields"]:
            self.assertEqual(f["label"], inputs[f["name"]]["label"])
            self.assertEqual(f.get("help"), inputs[f["name"]].get("help"))
            if f["type"] == "select":
                self.assertEqual(f["options"], inputs[f["name"]]["options"])

    def test_copy_one_point_short(self):
        for i in MANIFEST["inputs"]:
            self.assertLessEqual(len(i.get("help") or ""), 24, i["name"])
        alert = MANIFEST["ui"]["components"][0]["text"]
        self.assertLessEqual(len(alert), 40)
        self.assertIn("已保存/未填", alert)
        self.assertIn("触发已保存手动增量组同步 STRM。", HTML)

    def test_readme_detailed_not_trimmed(self):
        # mdc 联动逐项保留
        version = MANIFEST["version"]
        archive = f"strm-incremental-sync-v{version}.zip"
        self.assertEqual(README.splitlines()[0], f"# STRM 增量同步触发 v{version}")
        for needle in (archive,
                       "/api/toolbox/plugins/strm-incremental-sync/run",
                       "批次完成（全部刮削结束）",
                       "`Content-Type` = `application/json`",
                       "`Authorization` = `Bearer <你的TTD令牌>`",
                       '{"params": {"provider": "115", "token": "<你的TTD令牌>"}}',
                       "令牌在两处", "*/30 * * * *",
                       "/api/manual-strm-sync/run",
                       "password 框、无 placeholder，本体回显小眼睛"):
            self.assertIn(needle, README, needle)
        row = next(line for line in ROOT_README.splitlines()
                   if "](strm-incremental-sync/)" in line)
        self.assertIn(f"| v{version} |", row)
        self.assertIn(f"releases/{archive}", row)


if __name__ == "__main__":
    unittest.main()
