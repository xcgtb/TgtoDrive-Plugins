import importlib.util, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("hd0735",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class T(unittest.TestCase):
 def test_title(self):
  item={"resource_type":"115","provider":"115","unlock_points":5,"points_known":True,"title":"金色 E01-E13 很长原始名","resolution":"4K","source_tags":["WEB-DL"],"size":"15GB"}
  self.assertEqual(m._bot_title(item,"金色 2026"),"金色 E01-E13 4K WEB-DL 15GB")
if __name__=="__main__": unittest.main()

class T2(unittest.TestCase):
 def test_magnet_unlocked_no_dup(self):
  item={"resource_type":"magnet","provider":"115","unlock_points":0,"is_unlocked":True,"title":"金色 全13集","resolution":"2160p"}
  self.assertEqual(m._bot_title(item,"金色"),"磁力 · 已解锁 · 金色 全13集 2160p")
 def test_unknown_points(self):
  item={"resource_type":"guangya","provider":"guangya","points_known":False,"title":"金色 E01"}
  self.assertEqual(m._bot_title(item,"金色"),"价格未知 · 金色 E01")
