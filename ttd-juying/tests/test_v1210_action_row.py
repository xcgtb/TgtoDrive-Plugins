"""聚影 v1.2.10 侧栏按钮行四等分一排对齐栖影。"""
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class ActionRow(unittest.TestCase):
    def test_four_equal_columns_no_wrap(self):
        html = (ROOT / "page.html").read_text(encoding="utf-8")
        css = (ROOT / "page.css").read_text(encoding="utf-8")
        # 按钮行不再套保存条 sp-btns 容器样式（padding 挤窄导致换行）
        self.assertIn('class="sp-actions" id="sp-actions"', html)
        self.assertIn("grid-template-columns:repeat(4,1fr)", css)
        self.assertIn("#sp-actions .sp-btn{min-width:0", css)
        self.assertIn("white-space:nowrap", css)
        m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v" + m["version"], readme.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
