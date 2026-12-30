import importlib.util, pathlib, unittest, json
p=pathlib.Path(__file__).resolve().parent.parent/"plugin.py"
spec=importlib.util.spec_from_file_location("plugin",p)
plugin=importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)
class T(unittest.TestCase):
    def test_second_line_code(self):
        self.assertEqual(plugin._unlock_url_code("https://www.guangyapan.com/s/abc\n提取码: xy12",""),("https://www.guangyapan.com/s/abc","xy12"))
        self.assertEqual(plugin._unlock_url_code("https://www.guangyapan.com/s/abc\n提取码: xy12","zz99")[1],"zz99")
    def test_version(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        version = json.loads((root / "plugin.json").read_text())["version"]
        self.assertTrue((root / "README.md").read_text().splitlines()[0].endswith(f" v{version}"))
if __name__=="__main__":
    unittest.main()
