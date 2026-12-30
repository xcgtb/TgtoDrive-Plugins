import pathlib,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class T(unittest.TestCase):
 def test_modal_locks_background(self):
  css=(ROOT/"page.css").read_text();js=(ROOT/"page.js").read_text()
  self.assertIn("overscroll-behavior:none",css)
  self.assertIn("#cd-modal-body{min-height:0",css)
  self.assertIn("overflow:auto;overflow-x:hidden",css)
  self.assertIn("visualViewport",js);self.assertIn("sibling.inert = true",js)
  self.assertIn("fitModal",js)
if __name__=="__main__":unittest.main()
