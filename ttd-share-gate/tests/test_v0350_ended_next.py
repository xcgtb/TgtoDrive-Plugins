"""v0.3.50 Ended集齐不被滞后next拦（新聊斋形态：40/40 Ended next滞后E36）。"""
import sys, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M
EPS40=[(1,e) for e in range(1,41)]
def days(n): return (datetime.now(M.TZ).date()-timedelta(days=n)).isoformat()
def detail(status="Ended", next_ep=36):
    return {"name":"新聊斋","status":status,"number_of_episodes":40,"number_of_seasons":1,
      "seasons":[{"season_number":1,"episode_count":40}],
      "next_episode_to_air":{"season_number":1,"episode_number":next_ep,"air_date":days(0)},
      "last_episode_to_air":{"season_number":1,"episode_number":36,"air_date":days(0)}}
def judge(d, final_air=0):
    final={"season":1,"episode":40,"air_date":days(final_air)}
    with mock.patch.object(M,"tmdb_tv_seasons",return_value=None), mock.patch.object(M,"tmdb_season_final_episode",return_value=final):
        return M._judge_tv("新聊斋","284200",d,EPS40)
class EndedNext(unittest.TestCase):
    def test_ended_complete_lagging_next_releases_today(self):
        ok,msg,info=judge(detail("Ended"),0); self.assertTrue(ok,msg); self.assertEqual(info["release_seasons"],[1])
    def test_canceled_complete_releases(self):
        ok,msg,_=judge(detail("Canceled"),0); self.assertTrue(ok,msg)
    def test_returning_final_today_stays(self):
        ok,_,_=judge(detail("Returning Series"),0); self.assertFalse(ok)
    def test_returning_final_two_days_releases(self):
        ok,msg,_=judge(detail("Returning Series"),2); self.assertTrue(ok,msg)
    def test_next_beyond_have_stays(self):
        ok,_,_=judge(detail("Returning Series",next_ep=41),30); self.assertFalse(ok)
    def test_version(self):
        self.assertEqual(M.__version__,"0.3.51"); self.assertIn("0.3.51",M.LOGIC_VERSION)
        self.assertNotIn("0.3.49-fpfix",M.COMPATIBLE_JUDGMENTS)
if __name__=="__main__": unittest.main()
