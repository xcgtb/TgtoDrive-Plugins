"""v0.2.25 删除 /pansou 命令回归：与本体内置命令冲突不再声明。"""
import importlib.util, json, pathlib, unittest
ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("pansou", ROOT / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class NoBotCommand(unittest.TestCase):
    def test_no_command_declaration(self):
        d = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(d["version"], m.VERSION)
        ms = d["media_sources"][0]
        self.assertNotIn("commands", ms)
        self.assertFalse(ms.get("resolve"))
        self.assertFalse(hasattr(m, "handle_command"))
        self.assertNotIn("/pansou", d["description"])
        self.assertNotIn("/pansou", (ROOT / "page.html").read_text(encoding="utf-8"))
if __name__ == "__main__":
    unittest.main()
