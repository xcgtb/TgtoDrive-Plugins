"""v0.3.51 状态/next直连TMDB优先：本体旧Returning不得盖住TMDB已完结（新聊斋）。"""
import sys, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M
EPS40 = [(1, e) for e in range(1, 41)]
def days(n): return (datetime.now(M.TZ).date() - timedelta(days=n)).isoformat()
def body(status="Returning Series"):
    # 本体详情：有季数据但状态/next是旧缓存
    return {"name": "新聊斋", "status": status, "number_of_episodes": 40,
            "seasons": [{"season_number": 1, "episode_count": 40}],
            "next_episode_to_air": {"season_number": 1, "episode_number": 36, "air_date": days(0)},
            "last_episode_to_air": {"season_number": 1, "episode_number": 36, "air_date": days(0)}}
def direct(status, next_ep=36):
    return {"seasons": {1: 40}, "status": status, "number_of_episodes": 40,
            "next_episode_to_air": ({"season_number": 1, "episode_number": next_ep, "air_date": days(0)}
                                    if next_ep else None),
            "last_episode_to_air": {"season_number": 1, "episode_number": 40, "air_date": days(0)}}
def judge(d, td, final_air=0):
    final = {"season": 1, "episode": 40, "air_date": days(final_air)}
    with mock.patch.object(M, "tmdb_tv_seasons", return_value=td), \
         mock.patch.object(M, "tmdb_season_final_episode", return_value=final):
        return M._judge_tv("新聊斋", "284200", d, EPS40)
class TmdbStatusFirst(unittest.TestCase):
    def test_body_returning_direct_ended_complete_releases(self):
        ok, msg, info = judge(body(), direct("Ended", next_ep=None))
        self.assertTrue(ok, msg); self.assertEqual(info["release_seasons"], [1])
        self.assertEqual(info["status"], "Ended")
    def test_body_returning_direct_ended_lagging_next_releases(self):
        ok, msg, _ = judge(body(), direct("Ended", next_ep=36))
        self.assertTrue(ok, msg)
    def test_direct_returning_final_today_stays(self):
        ok, _, _ = judge(body("Ended"), direct("Returning Series"), final_air=0)
        self.assertFalse(ok)
    def test_direct_returning_final_two_days_releases(self):
        ok, msg, _ = judge(body(), direct("Returning Series"), final_air=2)
        self.assertTrue(ok, msg)
    def test_direct_unavailable_falls_back_to_body(self):
        ok, msg, _ = judge(body("Ended"), None)
        self.assertTrue(ok, msg)
        ok, _, _ = judge(body("Returning Series"), None, final_air=0)
        self.assertFalse(ok)
    def test_missing_or_bad_next_keeps_known_future_episode(self):
        d = body()
        d["next_episode_to_air"]["episode_number"] = 41
        td = direct("Returning Series")
        del td["next_episode_to_air"]
        td["number_of_episodes"] = "n/a"
        for patch in ({}, {"next_episode_to_air": {}},
                      {"next_episode_to_air": {"season_number": 1, "episode_number": "?"}}):
            ok, msg, info = judge(d, {**td, **patch})
            self.assertFalse(ok, msg)
            self.assertIn("E41", msg)
            self.assertEqual(info["total"], 40)

    def test_direct_payload_preserves_missing_vs_explicit_null(self):
        for patch in ({}, {"next_episode_to_air": None}):
            payload = {**body(), **patch}
            if not patch:
                del payload["next_episode_to_air"]
            with mock.patch.object(M, "_TMDB_CACHE", {}), \
                 mock.patch.object(M, "_env_value", return_value="https://example.invalid"), \
                 mock.patch.object(M.urllib.request, "urlopen"), \
                 mock.patch.object(M.json, "load", return_value=payload):
                result = M.tmdb_tv_seasons("284200")
                self.assertEqual("next_episode_to_air" in result, bool(patch))
                self.assertEqual(judge(body(), result)[0], bool(patch))

    def test_bad_response_does_not_override_body(self):
        for payload in ([], {}, {"success": False}, {"id": 999, "status": "Ended"}):
            with mock.patch.object(M, "_TMDB_CACHE", {}), \
                 mock.patch.object(M, "_env_value", return_value="https://example.invalid"), \
                 mock.patch.object(M.urllib.request, "urlopen"), \
                 mock.patch.object(M.json, "load", return_value=payload):
                self.assertIsNone(M.tmdb_tv_seasons("284200"))

    def test_logic_version_invalidates_old_stay(self):
        self.assertEqual(M.__version__, "0.3.52")
        self.assertIn("tmdb-status-first", M.LOGIC_VERSION)
        self.assertNotIn("0.3.50-ended-next", M.COMPATIBLE_JUDGMENTS)
if __name__ == "__main__": unittest.main()
