import importlib.util, pathlib, unittest
p = pathlib.Path(__file__).resolve().parents[2] / "ttd-hdhaven" / "plugin.py"
# repo layout: tests under ttd-hdhaven/tests, plugin at ttd-hdhaven/plugin.py
p = pathlib.Path(__file__).resolve().parent.parent / "plugin.py"
spec = importlib.util.spec_from_file_location("plugin", p)
plugin = importlib.util.module_from_spec(spec); spec.loader.exec_module(plugin)

class T(unittest.TestCase):
    def test_guangya_code_embedded_and_provider(self):
        out = plugin._share_result("https://www.guangyapan.com/s/abc", "guangya", 0, "xy12")
        self.assertEqual(out["provider"], "guangya")
        self.assertEqual(out["share_url"], "https://www.guangyapan.com/s/abc")
        self.assertEqual(out["password"], "xy12")
    def test_existing_code_not_overwritten(self):
        out = plugin._share_result("https://www.guangyapan.com/s/abc?code=old", "guangya", 0, "new")
        self.assertEqual(out["share_url"], "https://www.guangyapan.com/s/abc")
        self.assertEqual(out["password"], "old")
    def test_pwd_normalized_to_password(self):
        out = plugin._share_result("https://www.guangyapan.com/s/abc?pwd=old&x=1", "guangya", 0)
        self.assertEqual(out["share_url"], "https://www.guangyapan.com/s/abc?x=1")
        self.assertEqual(out["password"], "old")
    def test_115_password_param(self):
        out = plugin._share_result("https://115.com/s/abc", "115", 3, "pw")
        self.assertIn("password=pw", out["share_url"])
    def test_no_code_unchanged(self):
        out = plugin._share_result("https://www.guangyapan.com/s/abc", "guangya", 0)
        self.assertEqual(out["share_url"], "https://www.guangyapan.com/s/abc")
if __name__ == "__main__":
    unittest.main()
