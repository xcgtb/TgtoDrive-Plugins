import importlib.util, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("jy1216",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class T(unittest.TestCase):
 def test_tv_from_tmdb(self):
  item={"movie_title":"金色","resource_type":"magnet","title":"金色 E01-E13","resolution":"4K","size":"15GB"}
  self.assertEqual(m._bot_title(item,"115","金色","tv"),"剧集 · 磁力 · 金色 E01-E13 4K 15GB")
 def test_movie_from_tmdb(self):
  item={"movie_title":"沙丘2","resource_type":"115","title":"沙丘2","resolution":"4K","size":"20GB"}
  self.assertEqual(m._bot_title(item,"115","沙丘2","movie"),"电影 · 沙丘2 4K 20GB")
 def test_item_media_type_fallback(self):
  item={"movie_title":"金色","resource_type":"115","media_type":"tv","title":"金色 E01"}
  self.assertEqual(m._bot_title(item,"115","金色"),"剧集 · 金色 E01")
 def test_unknown_no_guess(self):
  item={"movie_title":"金色","resource_type":"115","title":"金色 E01"}
  self.assertEqual(m._bot_title(item,"115","金色"),"金色 E01")
if __name__=="__main__": unittest.main()
