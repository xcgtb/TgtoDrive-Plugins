import pathlib,unittest
class T(unittest.TestCase):
 def test_autosave_no_savebar(self):
  s=(pathlib.Path(__file__).parents[1]/'page.js').read_text()
  self.assertNotIn('cd-save-bar',s);self.assertNotIn('保存设置',s)
  self.assertIn('requestSubmit',s);self.assertIn("TTD.notify('已保存'",s)
if __name__=='__main__':unittest.main()
