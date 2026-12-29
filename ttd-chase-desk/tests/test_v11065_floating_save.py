import pathlib,unittest
class T(unittest.TestCase):
 def test_manual_floating_savebar(self):
  root=pathlib.Path(__file__).parents[1]
  s=(root/'page.js').read_text(); c=(root/'page.css').read_text()
  self.assertIn('cd-save-bar',s);self.assertIn('保存设置',s)
  self.assertIn('有未保存改动',s);self.assertIn('cd-save-revert',s)
  self.assertNotIn('requestSubmit',s)  # 不自动保存，防误触
  self.assertIn('saveBar.hidden=(snap()===savedSnap)',s)
  self.assertIn('position:fixed',c);self.assertIn('.cd-save-bar[hidden]{display:none}',c)
  self.assertIn('bottom:calc(92px',c)  # 避开本体底部导航
if __name__=='__main__':unittest.main()
