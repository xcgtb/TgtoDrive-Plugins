"""栖影 v0.7.28 新逻辑适配：令牌只在实用工具、显性已保存/未填、无假掩码、
配置一次项放最下、侧栏展开保留不闪空、资源文案按实际启用动态显示。
运行：python3 -m unittest discover -s ttd-hdhaven/tests
不连接真实栖影账号。
"""
import importlib.util
import json
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_hdhaven_v0727",
                                              ROOT / "plugin.py")
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)


def walk(comps):
    for c in comps:
        yield c
        yield from walk(c.get("children") or [])


class TokenField(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        cls.tok = [i for i in cls.m["inputs"] if i["name"] == "ttd_token"][0]

    def test_password_default_empty_no_placeholder(self):
        self.assertEqual(self.tok["type"], "password")  # 本体回显小眼睛
        self.assertEqual(self.tok["default"], "")
        self.assertNotIn("placeholder", self.tok)  # 无假掩码

    def test_token_only_in_utility_form_bottom(self):
        names = [i["name"] for i in self.m["inputs"]]
        self.assertEqual(names[-2:], ["ttd_token", "action"])  # 配置一次放最下
        self.assertNotIn("ttd_token", self.m["settings_section"]["fields"])
        fields = [c["name"] for c in walk(self.m["ui"]["components"])
                  if c["type"] == "field"]
        self.assertEqual(fields[-1], "ttd_token")  # 表单最后一项
        html = (ROOT / "page.html").read_text(encoding="utf-8")
        js = (ROOT / "page.js").read_text(encoding="utf-8")
        self.assertNotIn("ttd_token", html + js)  # 侧栏不重复映射令牌配置
        self.assertIn("save_settings", js)  # v0.7.29 侧栏设置区

    def test_no_fake_mask_anywhere(self):
        for f in ("plugin.json", "page.html", "page.js"):
            text = (ROOT / f).read_text(encoding="utf-8")
            self.assertNotIn("****", text, f)
            self.assertNotIn("••••", text, f)


class StatusLines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        data = pathlib.Path(self.tmp.name) / "data"
        data.mkdir()
        self.ctx = {"data_dir": str(data), "params": {}}

    def lines(self, **params):
        base = {"action": "scheduled", "auto_checkin": True}
        base.update(params)
        return hd._page_status(base, self.ctx)

    def test_token_saved_explicit_no_value_leak(self):
        lines = self.lines(ttd_token="secret-value-xyz")
        hit = [x for x in lines if x.startswith("OpenAPI 令牌：")]
        self.assertEqual(hit, ["OpenAPI 令牌：已保存（仅签到通知用）"])
        self.assertNotIn("secret-value-xyz", "\n".join(lines))

    def test_token_unset_explicit(self):
        hit = [x for x in self.lines() if x.startswith("OpenAPI 令牌：")]
        self.assertEqual(len(hit), 1)
        self.assertIn("未填", hit[0])
        self.assertIn("我的插件", hit[0])

    def test_resource_line_dynamic_by_enabled(self):
        hit = [x for x in self.lines() if x.startswith("资源启用：")]
        self.assertEqual(hit, ["资源启用：115 · 光鸭 · ED2K · 磁力（离线到 115）"])
        hit = [x for x in self.lines(enable_115=False, enable_ed2k=False,
                                     enable_magnet=False, ed2k_target="guangya")
               if x.startswith("资源启用：")]
        self.assertEqual(hit, ["资源启用：光鸭"])  # 离线全关不写离线目标
        hit = [x for x in self.lines(enable_guangya=False, ed2k_target="guangya")
               if x.startswith("资源启用：")]
        self.assertEqual(hit, ["资源启用：115 · ED2K · 磁力（离线到 光鸭）"])
        hit = [x for x in self.lines(enable_115=False, enable_guangya=False,
                                     enable_ed2k=False, enable_magnet=False)
               if x.startswith("资源启用：")]
        self.assertEqual(hit, ["资源启用：全部关闭，去设置开启"])


class SidebarExpandRefresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "page.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "page.js").read_text(encoding="utf-8")

    def test_details_preserves_open_and_no_flash(self):
        self.assertIn("sp-selfcheck", self.js)
        self.assertIn("wasOpen", self.js)          # 展开状态保留
        self.assertIn("if (!refresh)", self.js)  # 刷新不闪空
        self.assertIn("sp-refresh", self.html)
        self.assertNotIn("setInterval", self.js)   # 无自动刷新闪折叠


class VersionAlign(unittest.TestCase):
    def test_version_readme_root(self):
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        version = m["version"]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(readme.splitlines()[0], f"# 栖影 HDHaven 站点适配插件 v{version}")
        root = ROOT.parent / "README.md"
        if root.exists():
            line = [x for x in root.read_text(encoding="utf-8").splitlines()
                    if "ttd-hdhaven/" in x]
            self.assertTrue(line and f"| v{version} |" in line[0]
                            and f"ttd-hdhaven-v{version}.zip" in line[0], line)


if __name__ == "__main__":
    unittest.main()
