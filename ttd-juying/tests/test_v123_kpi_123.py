"""v1.2.3：logo/四KPI/离线目标123（磁力可、ED2K排除落115）。"""
import importlib.util, json, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("juying_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))

class V123(unittest.TestCase):
    def test_manifest(self):
        self.assertRegex(MANIFEST["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(MANIFEST["author"], "β")
        self.assertEqual(MANIFEST["media_sources"][0]["icon"], "plugin://icons/juying.svg")
        self.assertTrue((ROOT / "icons" / "juying.svg").exists())
        opts = [o["value"] for f in MANIFEST["inputs"] if f["name"] == "ed2k_target" for o in f["options"]]
        self.assertEqual(opts, ["115", "guangya", "123"])
    def test_offline_target_123(self):
        p = {"ed2k_target": "123"}
        self.assertEqual(M._offline_target(p, typ="magnet"), "123")
        self.assertEqual(M._offline_target(p, typ="ed2k"), "115")
        self.assertEqual(M._offline_target(p, "123", "ed2k"), "115")
        self.assertEqual(M._offline_target({"ed2k_target": "guangya"}, typ="ed2k"), "guangya")
    def test_resolve_ed2k_not_123(self):
        ctx = {"params": {"ed2k_target": "123"}}
        r = M.resolve_resource({"url": "ed2k://|file|x.mkv|1|ABC|/", "provider": "123"}, "transfer", ctx)
        self.assertEqual(r["provider"], "115")
        r = M.resolve_resource({"url": "magnet:?xt=urn:btih:abc", "provider": "123"}, "transfer", ctx)
        self.assertEqual(r["provider"], "123")
    def test_kpis_four(self):
        k = M._page_kpis({"api_key": "x", "ed2k_target": "123"}, {"params": {}})
        self.assertEqual([x["label"] for x in k], ["今日签到", "API Key", "资源来源", "心跳"])
        self.assertEqual(k[2]["sub"], "磁力离线到123、ED2K离线到115")

if __name__ == "__main__":
    unittest.main()
