"""保存条防误触回归：v1.10.64 自动保存版已被 v1.10.65 取代。

表单底部手动保存，改动后才可撤销或保存。
旧断言「无保存条/无保存设置」与现行设计相反，改为断言保存条存在。
"""
import pathlib
import unittest


class SaveBarTest(unittest.TestCase):
    def test_inline_savebar_present(self):
        page = pathlib.Path(__file__).parents[1]
        js = (page / "page.js").read_text()
        css = (page / "page.css").read_text()
        self.assertIn("cd-save-bar", js)
        self.assertIn("保存设置", js)
        self.assertIn("有未保存改动", js)
        self.assertIn(".cd-save-bar{position:static", css)


if __name__ == "__main__":
    unittest.main()
