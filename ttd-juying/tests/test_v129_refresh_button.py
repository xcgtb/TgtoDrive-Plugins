"""聚影 v1.2.9 侧栏刷新状态按钮对齐栖影。"""
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class RefreshButton(unittest.TestCase):
    def test_refresh_button(self):
        html = (ROOT / "page.html").read_text(encoding="utf-8")
        js = (ROOT / "page.js").read_text(encoding="utf-8")
        self.assertIn('id="sp-refresh"', html)
        self.assertIn("刷新状态", html)
        self.assertIn("insertBefore(btn, $('#sp-refresh'))", js)
        self.assertIn("refreshBtn.addEventListener('click', () => load())", js)
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v" + m["version"], readme.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
