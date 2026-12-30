import importlib.util, pathlib, tempfile, unittest
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("jy1217",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
CANDS=[{"tmdb_id":106449,"media_type":"tv","title":"凡人修仙传","original_title":"","year":"2020","aliases":[],"exact":True,"rating":8.6},
{"tmdb_id":243224,"media_type":"tv","title":"凡人修仙传","original_title":"","year":"2025","aliases":[],"exact":True,"rating":7.7},
{"tmdb_id":282348,"media_type":"tv","title":"凡人修仙传：虚天战纪","original_title":"","year":"2025","aliases":[],"exact":False,"rating":9.3}]
class T(unittest.TestCase):
 def test_ambiguous_exact_only(self):
  self.assertEqual([c["year"] for c in m._tmdb_ambiguous("凡人修仙传",CANDS)],["2020","2025"])
  self.assertEqual(m._tmdb_ambiguous("凡人修仙传 2025",CANDS),[])
  self.assertEqual(m._tmdb_ambiguous("金色",CANDS[:1]),[])
 def test_grouped_command(self):
  seen=[]
  def fake(q,p,c,keep_slug=False):
   seen.append(q["tmdb_id"])
   return {"items":[{"slug":"s%s-%d"%(q["tmdb_id"],i),"url":"https://115.com/s/x%d"%i,"resource_type":"115","title":"凡人修仙传 E01","resolution":"4K"} for i in range(15)]}
  with tempfile.TemporaryDirectory() as tmp, mock.patch.object(m,"_tmdb_candidates",lambda t:CANDS), mock.patch.object(m,"search_resources",fake):
   out=m.handle_command("juying","凡人修仙传",{"data_dir":tmp,"params":{"api_key":"k"},"source_id":"juying"})
  self.assertEqual(seen,[106449,243224])
  self.assertEqual(len(out["items"]),20)
  titles=[i["title"] for i in out["items"]]
  self.assertTrue(any("凡人修仙传(2020)" in t for t in titles))
  self.assertTrue(any("凡人修仙传(2025)" in t for t in titles))
  self.assertTrue(all(t.startswith("剧集 · ") for t in titles))
if __name__=="__main__": unittest.main()
