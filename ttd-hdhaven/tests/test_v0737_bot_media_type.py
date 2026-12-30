import importlib.util, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("hd0737",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class T(unittest.TestCase):
 def test_tv_from_tmdb(self):
  item={"resource_type":"magnet","provider":"115","is_unlocked":True,"title":"金色 全13集","resolution":"2160p"}
  self.assertEqual(m._bot_title(item,"金色","tv"),"剧集 · 磁力 · 已解锁 · 金色 全13集 2160p")
 def test_movie_from_tmdb(self):
  item={"resource_type":"115","provider":"115","title":"沙丘2 2024","resolution":"4K","size":"20GB"}
  self.assertEqual(m._bot_title(item,"沙丘2","movie"),"电影 · 沙丘2 4K 20GB")
 def test_item_media_type_fallback(self):
  item={"resource_type":"115","provider":"115","media_type":"tv","title":"金色 E01"}
  self.assertEqual(m._bot_title(item,"金色"),"剧集 · 金色 E01")
 def test_unknown_no_guess(self):
  item={"resource_type":"115","provider":"115","title":"金色 E01"}
  self.assertEqual(m._bot_title(item,"金色"),"金色 E01")
if __name__=="__main__": unittest.main()
