"""v0.3.36 TMDB 滞后 next 误拦修复回归（广州风云形态）：
36 集齐、next 滞后指 E31、last 滞后停 E30，季集表末集 E36
air_date 已过 24 小时应放行；未过仍 stay；已集齐 stay 缓存 1 小时。"""
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

EPS36 = [(1, e) for e in range(1, 37)]


def detail(next_ep=31, last_ep=30, last_air=None):
    return {
        "name": "广州风云", "status": "Returning Series",
        "number_of_episodes": 36, "number_of_seasons": 1,
        "seasons": [{"season_number": 1, "episode_count": 36}],
        "next_episode_to_air": {"season_number": 1,
                                "episode_number": next_ep},
        "last_episode_to_air": {"season_number": 1,
                                "episode_number": last_ep,
                                "air_date": last_air or _days_ago(2)},
    }


def _days_ago(n):
    return (datetime.now(M.TZ).date() - timedelta(days=n)).isoformat()


def judge(d, final):
    with mock.patch.object(M, "tmdb_season_final_episode",
                           return_value=final):
        return M._judge_tv("广州风云", "233970", d, EPS36)


class LaggingNextFinish(unittest.TestCase):
    def test_guangzhou_lagging_next_releases(self):
        # total36 have36 next E31 last E30，季集表末集 E36 已播过
        ok, msg, info = judge(detail(), {"season": 1, "episode": 36,
                                         "air_date": _days_ago(3)})
        self.assertTrue(ok, msg)
        self.assertEqual((info["have"], info["total"]), (36, 36))

    def test_final_within_24h_stays(self):
        # 末集昨天播（差1天，可能不足24小时）保守 stay
        ok, msg, _ = judge(detail(), {"season": 1, "episode": 36,
                                      "air_date": _days_ago(1)})
        self.assertFalse(ok)
        self.assertIn("还在播", msg)
        # 末集今天播 stay
        ok, _, _ = judge(detail(), {"season": 1, "episode": 36,
                                    "air_date": _days_ago(0)})
        self.assertFalse(ok)

    def test_next_beyond_total_stays(self):
        # next E37 > 总集数36 是真未完结，末集日期再旧也不放行
        ok, _, _ = judge(detail(next_ep=37),
                         {"season": 1, "episode": 36,
                          "air_date": _days_ago(30)})
        self.assertFalse(ok)

    def test_no_season_table_no_fallback_stays(self):
        # 季集表拿不到、last 滞后 E30：不猜，stay
        ok, _, _ = judge(detail(), None)
        self.assertFalse(ok)

    def test_last_episode_fallback_releases(self):
        # 季集表拿不到，last 已到 E36 且过24小时：fallback 放行
        ok, msg, _ = judge(detail(last_ep=36, last_air=_days_ago(3)), None)
        self.assertTrue(ok, msg)
        # last 到 E36 但未过24小时：stay
        ok, _, _ = judge(detail(last_ep=36, last_air=_days_ago(1)), None)
        self.assertFalse(ok)

    def test_season_table_mismatch_stays(self):
        # 季集表末集与总集数对不上（E40 vs 36）：元数据不一致 stay
        ok, _, _ = judge(detail(last_ep=36, last_air=_days_ago(30)),
                         {"season": 1, "episode": 40,
                          "air_date": _days_ago(30)})
        self.assertFalse(ok)

    def test_air_date_boundary(self):
        self.assertTrue(M._air_date_over_24h("2026-12-28",
                                             today="2026-12-31"))
        self.assertTrue(M._air_date_over_24h("2026-12-29",
                                             today="2026-12-31"))
        self.assertFalse(M._air_date_over_24h("2026-12-30",
                                              today="2026-12-31"))
        self.assertFalse(M._air_date_over_24h("", today="2026-12-31"))
        self.assertFalse(M._air_date_over_24h(None, today="2026-12-31"))


class StayCacheTtl(unittest.TestCase):
    def test_complete_stay_one_hour(self):
        self.assertEqual(M._stay_cache_ttl({"have": 36, "total": 36}),
                         3600)
        self.assertEqual(
            M._stay_cache_ttl({"have": 36, "total": 36,
                               "season_complete": True}), 3600)

    def test_incomplete_stay_24h(self):
        self.assertEqual(M._stay_cache_ttl({"have": 30, "total": 36}),
                         M.CACHE_TTL)
        self.assertEqual(M._stay_cache_ttl({}), M.CACHE_TTL)
        self.assertEqual(M._stay_cache_ttl({"have": 0, "total": 0}),
                         M.CACHE_TTL)
        self.assertEqual(M.CACHE_TTL, 24 * 3600)  # guard 仍 24 小时

    def test_cache_expiry_rejudge_window(self):
        # have==total stay：1 小时后过期重判，1 小时内仍跳过
        ttl = M._stay_cache_ttl({"have": 36, "total": 36})
        self.assertLess(59 * 60, ttl)
        self.assertGreaterEqual(61 * 60, ttl)

    def test_logic_version_bumped(self):
        self.assertNotEqual(M.LOGIC_VERSION, "0.3.34-quality-wash")
        self.assertIn(M.__version__, M.LOGIC_VERSION)


if __name__ == "__main__":
    unittest.main()
