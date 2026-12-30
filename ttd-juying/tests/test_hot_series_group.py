import importlib.util, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("m_hot",ROOT/"plugin.py"); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def C(t,y,exact,pop,mt="movie"):
 return {"tmdb_id":hash((t,y))%999999,"media_type":mt,"title":t,"original_title":"","year":y,"aliases":[],"exact":exact,"rating":7.5,"popularity":pop}
SPIDER=[C("蜘蛛侠","2002",True,40.6),C("蜘蛛侠","2017",True,24.9,"tv"),C("蜘蛛侠","1981",True,5,"tv"),
 C("蜘蛛侠：崭新之日","2026",False,254.0),C("蜘蛛侠：纵横宇宙","2023",False,41.1)]
class T(unittest.TestCase):
 def test_hot_series_not_squeezed_out(self):
  g=m._tmdb_ambiguous("蜘蛛侠",SPIDER)
  self.assertEqual([(c["title"],c["year"]) for c in g],
   [("蜘蛛侠：崭新之日","2026"),("蜘蛛侠","2002"),("蜘蛛侠","2017")])
 def test_year_still_disambiguates(self):
  self.assertEqual(m._tmdb_ambiguous("蜘蛛侠 2026",SPIDER),[])
 def test_cold_contains_not_in_pool(self):
  cands=[C("凡人修仙传","2020",True,10,"tv"),C("凡人修仙传","2025",True,12,"tv"),
         C("凡人修仙传：虚天战纪","2025",False,0,"tv")]
  self.assertEqual([c["year"] for c in m._tmdb_ambiguous("凡人修仙传",cands)],["2020","2025"])
if __name__=="__main__": unittest.main()
