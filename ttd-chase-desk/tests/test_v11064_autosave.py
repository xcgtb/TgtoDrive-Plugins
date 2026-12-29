"""保存条防误触回归：v1.10.64 自动保存版已被 v1.10.65 取代。

用户定版悬浮底部手动保存条（改动才出现撤销+保存设置），
旧断言「无保存条/无保存设置」与现行设计相反，改为断言保存条存在。
"""
import pathlib
import unittest


class SaveBarTest(unittest.TestCase):
    def test_floating_savebar_present(self):
        page = pathlib.Path(__file__).parents[1]
        js = (page / "page.js").read_text()
        css = (page / "page.css").read_text()
        self.assertIn("cd-save-bar", js)
        self.assertIn("保存设置", js)
        self.assertIn("有未保存改动", js)
        self.assertIn(".cd-save-bar{position:fixed", css)


if __name__ == "__main__":
    unittest.main()
