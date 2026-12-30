import importlib.util, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("hd0735",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class T(unittest.TestCase):
 def test_title(self):
  item={"resource_type":"115","provider":"115","unlock_points":5,"points_known":True,"title":"金色 E01-E13 很长原始名","resolution":"4K","source_tags":["WEB-DL"],"size":"15GB"}
  self.assertEqual(m._bot_title(item,"金色 2026"),"115 · 5积分 · 金色 E01-E13 4K WEB-DL 15GB")
if __name__=="__main__": unittest.main()
