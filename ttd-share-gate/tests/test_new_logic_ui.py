import json, re, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plugin

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "page.js").read_text()
MANIFEST = json.loads((ROOT / "plugin.json").read_text())
ONCE = ["staging_folder_id", "interval_minutes", "backup_retention_days"]

def config_fields():
    m = re.search(r"const CONFIG = (\{.*?\});\n", PAGE, re.S)
    return json.loads(m.group(1))["fields"]

class TokenOnlyInToolbox(unittest.TestCase):
    def test_manifest_token_password_default_empty_no_placeholder(self):
        tok = [i for i in MANIFEST["inputs"] if i["name"] == "token"][0]
        self.assertEqual(tok["type"], "password")
        self.assertEqual(tok["default"], "")
        self.assertNotIn("placeholder", tok)

    def test_sidebar_no_token_field_no_fake_mask(self):
        self.assertNotIn("token", [f["name"] for f in config_fields()])
        self.assertNotIn("password", PAGE)
        self.assertNotIn("••", PAGE)
        self.assertNotIn("clear_", PAGE)
        self.assertIn("已保存", PAGE); self.assertIn("未填", PAGE)
        self.assertIn("只在实用工具填", PAGE)

    def test_backend_fields_no_token(self):
        self.assertNotIn("token", [f[0] for f in plugin._PAGE_FIELDS])

    def test_sidebar_save_cannot_touch_token(self):
        with tempfile.TemporaryDirectory() as td:
            data = Path(td) / "data"; data.mkdir()
            (Path(td) / "settings.json").write_text(json.dumps(
                {"params": {"token": "saved-token", "enabled": True}}))
            ctx = {"data_dir": str(data)}
            r = plugin._page_save(
                {"token": "evil", "clear_token": True, "enabled": False}, ctx)
            doc = json.loads((Path(td) / "settings.json").read_text())
            self.assertEqual(doc["params"]["token"], "saved-token")
            self.assertFalse(doc["params"]["enabled"])
            self.assertTrue(r["secret_saved"]["token"])
            self.assertNotIn("token", r["values"])

    def test_secret_saved_reflects_actual(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": str(Path(td) / "data"), "params": {}}
            self.assertFalse(plugin._page_get(ctx)["secret_saved"]["token"])
            ctx["params"] = {"token": "x"}
            self.assertTrue(plugin._page_get(ctx)["secret_saved"]["token"])

class OnceConfigAtBottom(unittest.TestCase):
    def test_manifest_once_last(self):
        self.assertEqual([i["name"] for i in MANIFEST["inputs"]][-3:], ONCE)

    def test_sidebar_once_last_and_collapsed(self):
        fields = config_fields()
        self.assertEqual([f["name"] for f in fields if f.get("once")], ONCE)
        self.assertEqual([f["name"] for f in fields][-3:], ONCE)
        self.assertIn('id="sp-once"', PAGE)
        self.assertIn("一次性配置", PAGE)

    def test_expanded_state_preserved_no_flash(self):
        # state kept in var + sessionStorage, restored in the same innerHTML render
        self.assertIn("sessionStorage.getItem('ttd-share-gate-once')", PAGE)
        self.assertIn("sessionStorage.setItem('ttd-share-gate-once'", PAGE)
        self.assertIn("onceOpen || !String(values.staging_folder_id", PAGE)
        self.assertIn("(open ? ' open' : '')", PAGE)
        self.assertIn("addEventListener('toggle'", PAGE)

class DynamicStatusAndWiring(unittest.TestCase):
    def test_status_dynamic(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": str(Path(td) / "data")}
            a = plugin._page_status({"enabled": True, "token": "x",
                "staging_folder_id": "影视媒体库/剧集", "interval_minutes": 45}, ctx)[0]
            self.assertIn("已启用", a); self.assertIn("令牌已保存", a)
            self.assertIn("影视媒体库/剧集", a); self.assertIn("45", a)
            b = plugin._page_status({"enabled": False}, ctx)[0]
            self.assertIn("已停用", b); self.assertIn("令牌未填", b)
            self.assertIn("监控目录 未填", b); self.assertIn("30", b)

    def test_front_back_fields_match(self):
        page_names = [f["name"] for f in config_fields()]
        self.assertEqual(page_names, [f[0] for f in plugin._PAGE_FIELDS][
            :0] + ["enabled", "check_completeness", "cleanup_enabled",
                   "self_share_priority", "quality_wash"] + ONCE)
        self.assertEqual(sorted(page_names),
                         sorted(f[0] for f in plugin._PAGE_FIELDS))
        inputs = {i["name"]: i for i in MANIFEST["inputs"]}
        for f in config_fields():
            self.assertEqual(f.get("help"), inputs[f["name"]].get("help"), f["name"])
            self.assertEqual(f["label"], inputs[f["name"]]["label"], f["name"])
        defaults = {f[0]: f[2] for f in plugin._PAGE_FIELDS}
        for name, inp in inputs.items():
            if name in defaults and "default" in inp:
                self.assertEqual(inp["default"], defaults[name], name)
        self.assertTrue(inputs["self_share_priority"]["default"])
        self.assertTrue(inputs["quality_wash"]["default"])

    def test_version_aligned(self):
        self.assertEqual(MANIFEST["version"], plugin.__version__)
        self.assertIn("v" + plugin.__version__,
                      (ROOT / "README.md").read_text().splitlines()[0])
        root_readme = (ROOT.parent / "README.md").read_text()
        row = [l for l in root_readme.splitlines() if "ttd-share-gate/" in l][0]
        self.assertIn("v" + plugin.__version__, row)
        self.assertIn("ttd-share-gate-v%s.zip" % plugin.__version__, row)

    def test_redlines_unchanged(self):
        self.assertEqual(plugin.JUDGE_PER_ROUND, 60)
        self.assertEqual(plugin.RELEASE_PER_ROUND, 20)
        self.assertEqual(plugin.MAX_VIDEOS, 1000)

if __name__ == "__main__":
    unittest.main()
