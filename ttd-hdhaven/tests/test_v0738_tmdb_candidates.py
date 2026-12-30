import importlib.util, pathlib, unittest
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("hd0738",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
CANDS=[{"tmdb_id":106449,"media_type":"tv","title":"凡人修仙传","original_title":"","year":"2020","aliases":[],"exact":True,"rating":8.6},
{"tmdb_id":243224,"media_type":"tv","title":"凡人修仙传","original_title":"","year":"2025","aliases":[],"exact":True,"rating":7.7}]
class T(unittest.TestCase):
 def test_grouped_command(self):
  seen=[]
  def fake(q,p,c):
   seen.append(q["tmdb_id"])
   return {"items":[{"slug":"s%s-%d"%(q["tmdb_id"],i),"provider":"115","resource_type":"115","title":"凡人修仙传 E01","resolution":"4K","unlock_points":5,"points_known":True} for i in range(15)]}
  with mock.patch.object(m,"_tmdb_candidates",lambda t:CANDS), mock.patch.object(m,"search_resources",fake):
   out=m.handle_command("hdhaven","凡人修仙传",{"params":{}})
  self.assertEqual(seen,[106449,243224])
  self.assertEqual(len(out["items"]),20)
  self.assertIn("凡人修仙传(2020)",out["summary"])
  self.assertIn("凡人修仙传(2025)",out["summary"])
  self.assertTrue(all(i["title"].split(".")[0].isdigit() for i in out["items"]))
if __name__=="__main__": unittest.main()
