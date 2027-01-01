"""v1.2.4：ED2K 离线目标独立可选 115/光鸭，不写死 115。"""
import importlib.util, json, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("juying_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)
MANIFEST = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
ED2K = "ed2k://|file|x.mkv|1|ABC|/"

class V124(unittest.TestCase):
    def test_manifest_field(self):
        f = [x for x in MANIFEST["inputs"] if x["name"] == "ed2k_offline_target"]
        self.assertEqual(len(f), 1)
        self.assertEqual([o["value"] for o in f[0]["options"]], ["115", "guangya"])
        self.assertIn("ed2k_offline_target", MANIFEST["settings_section"]["fields"])
        page = (ROOT / "page.js").read_text(encoding="utf-8")
        self.assertIn("ed2k_offline_target", page)
        self.assertIn("ED2K 离线目标", page)
        self.assertNotIn("自动落115", page)

    def test_independent_target(self):
        p = {"ed2k_target": "123", "ed2k_offline_target": "guangya"}
        self.assertEqual(M._offline_target(p, typ="magnet"), "123")
        self.assertEqual(M._offline_target(p, typ="ed2k"), "guangya")
        self.assertEqual(M._offline_target(p, "123", "ed2k"), "guangya")
        self.assertEqual(M._offline_target(p, "115", "ed2k"), "115")
        p2 = {"ed2k_target": "guangya", "ed2k_offline_target": "115"}
        self.assertEqual(M._offline_target(p2, typ="magnet"), "guangya")
        self.assertEqual(M._offline_target(p2, typ="ed2k"), "115")

    def test_legacy_inherit(self):
        self.assertEqual(M._ed2k_target({"ed2k_target": "guangya"}), "guangya")
        self.assertEqual(M._ed2k_target({"ed2k_target": "123"}), "115")
        self.assertEqual(M._ed2k_target({}), "115")
        self.assertEqual(M._ed2k_target({"ed2k_offline_target": "123",
                                          "ed2k_target": "guangya"}), "guangya")
        values, _ = M._page_public({"ed2k_target": "guangya"})
        self.assertEqual(values["ed2k_offline_target"], "guangya")
        values, _ = M._page_public({"ed2k_target": "123"})
        self.assertEqual(values["ed2k_offline_target"], "115")

    def test_explicit_target_with_offline_provider(self):
        for url, kind in ((ED2K, "ed2k"), ("magnet:?xt=urn:btih:abc", "magnet")):
            for provider in ("offline", kind, ""):
                with self.subTest(kind=kind, provider=provider):
                    r = M.resolve_resource({"url": url, "provider": provider,
                                            "target_provider": "guangya"}, "transfer", {})
                    self.assertEqual(r["provider"], "guangya")
                    self.assertEqual(r["target_provider"], "guangya")
                    self.assertEqual(r["resource_type"], kind)

    def test_resolve_and_map(self):
        ctx = {"params": {"ed2k_target": "123", "ed2k_offline_target": "guangya"}}
        r = M.resolve_resource({"url": ED2K, "provider": "123"}, "transfer", ctx)
        self.assertEqual(r["provider"], "guangya")
        item, _ = M._map_resource({"share_link": ED2K}, "片", ctx["params"])
        self.assertEqual(item["target_provider"], "guangya")
        item, _ = M._map_resource({"share_link": "magnet:?xt=urn:btih:abc"},
                                  "片", ctx["params"])
        self.assertEqual(item["target_provider"], "123")

    def test_text_and_save(self):
        p = {"ed2k_target": "123", "ed2k_offline_target": "guangya"}
        self.assertIn("磁力离线到123、ED2K离线到光鸭", M._enabled_sources(p))
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": str(Path(td) / "data"), "params": {}}
            out = M._page_save({"ed2k_target": "123",
                                "ed2k_offline_target": "guangya"}, ctx)
            self.assertEqual(out["values"]["ed2k_offline_target"], "guangya")
            with self.assertRaises(ValueError):
                M._page_save({"ed2k_offline_target": "123"}, ctx)

if __name__ == "__main__":
    unittest.main()
