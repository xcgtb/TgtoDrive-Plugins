import importlib.util, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("jy1214",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class T(unittest.TestCase):
 def test_title(self):
  item={"movie_title":"金色","resource_type":"115","title":"金色 E01-E13 很长很长的原始文件名","resolution":"4K","source_tags":["WEB-DL","H.265"],"size":"15GB"}
  self.assertEqual(m._bot_title(item,"115","金色"),"115 · 0积分 · 金色 E01-E13 4K WEB-DL H.265 15GB")
if __name__=="__main__": unittest.main()
