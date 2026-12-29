"""H1 正文兜底认领 / H2 未知价格 回归测试（模拟接口，零真实请求）。

运行：python3 -m unittest discover -s ttd-hdhaven/tests -v
断言重点：危险情形下不返回 item（本体无从解锁）、解锁 POST 次数为零、
请求体 max_points 不超过已确认报价与最高允许积分中的较小者。
"""
import importlib.util
import pathlib
import tempfile
import unittest

PLUGIN = pathlib.Path(__file__).resolve().parents[1] / "plugin.py"
spec = importlib.util.spec_from_file_location("ttd_hdhaven_plugin", PLUGIN)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

PARAMS = {"user_token": "dummy", "auto_checkin": False,
          "enable_115": True, "enable_guangya": True,
          "enable_ed2k": True, "enable_magnet": True}


def row(**kw):
    r = {"slug": "slug-a", "pan_type": "115", "title": "作品甲 (2024)",
         "media_title": "作品甲", "tmdb_id": 1111, "media_type": "movie",
         "unlock_points": 5, "is_unlocked": False,
         "share_size": "10 GB", "user": {"nickname": "alice"}}
    r.update(kw)
    return r


def message(text=None, provider="115", links=None):
    if text is None:
        text = ("[115网盘] 《作品甲 (2024)》\nTMDB: 1111\n"
                "大小：10 GB\n分享人：alice\n直达链接")
    return {"text": text, "provider": provider, "links": links or []}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctx = {"data_dir": self.tmp.name, "params": dict(PARAMS)}
        self.calls = []
        self.rows = []
        self.detail = {}
        self.unlock_result = {"url": "https://115.com/s/abc",
                              "access_code": "1234", "points_left": 95}
        self.unlock_error = None
        orig = plugin._api
        plugin._api = self.fake_api
        self.addCleanup(setattr, plugin, "_api", orig)

    def fake_api(self, method, path, token, body=None, timeout=10,
                 context=None):
        self.calls.append((method, path, body))
        if method == "POST" and path.endswith("/unlock"):
            if self.unlock_error:
                raise self.unlock_error
            return dict(self.unlock_result)
        if method == "GET" and path.startswith("/resources?"):
            return {"items": list(self.rows)}
        if method == "GET" and path.startswith("/resources/"):
            return dict(self.detail)
        raise AssertionError("unexpected api call %s %s" % (method, path))

    @property
    def unlock_calls(self):
        return [c for c in self.calls if c[0] == "POST"]

    def assert_no_claim(self, result):
        self.assertIsInstance(result, dict)
        self.assertTrue(result.get("claimed"))
        self.assertNotIn("item", result, result)
        self.assertIn("未解锁", result.get("summary") or "")
        self.assertEqual(self.unlock_calls, [])


class TestH1Fallback(Base):
    def test_unique_but_wrong_work_not_claimed(self):
        self.rows = [row(slug="slug-wrong", title="作品乙 (2024)",
                         media_title="作品乙", tmdb_id=2222)]
        self.assert_no_claim(plugin.handle_message(message(), self.ctx))

    def test_row_missing_tmdb_when_text_has_tmdb(self):
        r = row()
        del r["tmdb_id"]
        self.rows = [r]
        self.assert_no_claim(plugin.handle_message(message(), self.ctx))

    def test_same_title_different_year_not_claimed(self):
        text = ("[115网盘] 《作品甲 (2024)》\n大小：10 GB\n"
                "分享人：alice\n直达链接")
        self.rows = [row(title="作品甲 (2020)", tmdb_id=9999)]
        self.assert_no_claim(
            plugin.handle_message(message(text=text), self.ctx))

    def test_correct_year_wins_over_wrong_year(self):
        text = ("[115网盘] 《作品甲 (2024)》\n大小：10 GB\n"
                "分享人：alice\n直达链接")
        self.rows = [row(slug="slug-2020", title="作品甲 (2020)",
                         tmdb_id=9999),
                     row(slug="slug-2024", title="作品甲 (2024)",
                         tmdb_id=1111)]
        result = plugin.handle_message(message(text=text), self.ctx)
        self.assertEqual(result["item"]["slug"], "slug-2024")
        self.assertEqual(self.unlock_calls, [])

    def test_same_tmdb_different_media_type_not_claimed(self):
        msg = message(links=["https://hdhaven.com/media/tv/1111"])
        self.rows = [row(media_type="movie")]
        self.assert_no_claim(plugin.handle_message(msg, self.ctx))

    def test_same_tmdb_matching_media_type_claimed(self):
        msg = message(links=["https://hdhaven.com/media/movie/1111"])
        self.rows = [row(media_type="movie")]
        result = plugin.handle_message(msg, self.ctx)
        self.assertEqual(result["item"]["slug"], "slug-a")
        self.assertEqual(self.unlock_calls, [])

    def test_tied_candidates_not_claimed(self):
        self.rows = [row(slug="slug-a"), row(slug="slug-b")]
        self.assert_no_claim(plugin.handle_message(message(), self.ctx))

    def test_near_tie_not_claimed(self):
        text = ("[115网盘] 《作品甲 (2024)》\nTMDB: 1111\n大小：10 GB\n"
                "分享人：alice\n集数：S01E01-E10\n直达链接")
        self.rows = [row(slug="slug-a", episode_range="S01E01-E10"),
                     row(slug="slug-b", episode_range="S01E01-E09")]
        self.assert_no_claim(
            plugin.handle_message(message(text=text), self.ctx))

    def test_low_match_title_only_not_claimed(self):
        text = "[115网盘] 《作品甲》\n直达链接"
        self.rows = [row(title="作品甲", tmdb_id=1111,
                         share_size="", user={"nickname": "bob"})]
        self.assert_no_claim(
            plugin.handle_message(message(text=text), self.ctx))

    def test_season_conflict_not_claimed(self):
        text = ("[115网盘] 《作品甲 (2024)》第2季\nTMDB: 1111\n"
                "大小：10 GB\n分享人：alice\n直达链接")
        msg = message(text=text,
                      links=["https://hdhaven.com/media/tv/1111"])
        self.rows = [row(media_type="tv", season=1,
                         episode_range="S01E01-E10")]
        self.assert_no_claim(plugin.handle_message(msg, self.ctx))

    def test_season_match_claimed(self):
        text = ("[115网盘] 《作品甲 (2024)》第2季\nTMDB: 1111\n"
                "大小：10 GB\n分享人：alice\n直达链接")
        msg = message(text=text,
                      links=["https://hdhaven.com/media/tv/1111"])
        self.rows = [row(media_type="tv", season=2,
                         episode_range="S02E01-E10")]
        result = plugin.handle_message(msg, self.ctx)
        self.assertEqual(result["item"]["slug"], "slug-a")
        self.assertEqual(self.unlock_calls, [])

    def test_target_pan_conflict_not_claimed(self):
        self.rows = [row(pan_type="115")]
        msg = message(provider="guangya")
        self.assert_no_claim(plugin.handle_message(msg, self.ctx))

    def test_title_conflict_despite_tmdb_match(self):
        self.rows = [row(title="作品乙 (2024)", media_title="作品乙")]
        self.assert_no_claim(plugin.handle_message(message(), self.ctx))

    def test_positive_unique_correct_claimed_without_unlock(self):
        self.rows = [row()]
        result = plugin.handle_message(message(), self.ctx)
        self.assertEqual(result["item"]["slug"], "slug-a")
        self.assertEqual(result["item"]["unlock_points"], 5)
        self.assertTrue(result["item"]["points_known"])
        self.assertEqual(self.unlock_calls, [])  # 检索/认领只查价不扣分

    def test_unknown_price_candidate_not_handed_to_body(self):
        r = row()
        del r["unlock_points"]
        self.rows = [r]
        self.detail = dict(r)  # 详情仍未知
        self.assert_no_claim(plugin.handle_message(message(), self.ctx))

    def test_unknown_price_candidate_detail_confirms_price(self):
        r = row()
        del r["unlock_points"]
        self.rows = [r]
        self.detail = row(unlock_points=5)
        result = plugin.handle_message(message(), self.ctx)
        self.assertEqual(result["item"]["unlock_points"], 5)
        self.assertTrue(result["item"]["points_known"])
        self.assertEqual(self.unlock_calls, [])


    def test_slug_detail_unknown_price_not_handed_to_body(self):
        slug = "12345678-1234-1234-1234-123456789abc"
        detail = row(slug=slug)
        del detail["unlock_points"]
        self.detail = detail
        msg = message(links=["https://hdhaven.com/resource/115/" + slug])
        self.assert_no_claim(plugin.handle_message(msg, self.ctx))

    def test_guangya_alias_row_claimed_for_guangya_target(self):
        text = ("[光鸭] 《作品甲 (2024)》\nTMDB: 1111\n大小：10 GB\n"
                "分享人：alice\n直达链接")
        self.rows = [row(pan_type="光鸭")]
        result = plugin.handle_message(
            message(text=text, provider="guangya"), self.ctx)
        self.assertEqual(result["item"]["provider"], "guangya")
        self.assertEqual(self.unlock_calls, [])


class TestH2Quote(Base):
    def quote(self, **kw):
        return plugin._quote_item(row(**kw), dict(PARAMS))

    def test_missing_price_unknown_not_free(self):
        r = row()
        del r["unlock_points"]
        item = plugin._quote_item(r, dict(PARAMS))
        self.assertFalse(item["points_known"])
        self.assertIn("价格未知", item["remark"])
        self.assertNotIn("免费", item["remark"])

    def test_invalid_and_negative_price_unknown(self):
        for bad in (None, "", "abc", -3, "-3", 2.5, True, [], {}):
            with self.subTest(bad=bad):
                item = self.quote(unlock_points=bad)
                self.assertFalse(item["points_known"], item)
                self.assertIn("价格未知", item["remark"])
                self.assertNotIn("免费", item["remark"])

    def test_zero_is_explicit_free(self):
        for zero in (0, "0"):
            with self.subTest(zero=zero):
                item = self.quote(unlock_points=zero)
                self.assertTrue(item["points_known"])
                self.assertEqual(item["unlock_points"], 0)
                self.assertIn("免费", item["remark"])

    def test_paid_price_known(self):
        for val in (5, "5"):
            with self.subTest(val=val):
                item = self.quote(unlock_points=val)
                self.assertTrue(item["points_known"])
                self.assertEqual(item["unlock_points"], 5)
                self.assertIn("解锁需 5 积分", item["remark"])

    def test_owned_known_zero_even_without_price(self):
        r = row(is_unlocked=True)
        del r["unlock_points"]
        item = plugin._quote_item(r, dict(PARAMS))
        self.assertTrue(item["points_known"])
        self.assertTrue(item["is_unlocked"])
        self.assertEqual(item["unlock_points"], 0)
        self.assertIn("已解锁", item["remark"])

    def test_unknown_quote_omits_unlock_points(self):
        # 未知价不序列化成可误读的 0：字段直接不写，标志+备注标未知
        r = row()
        del r["unlock_points"]
        item = plugin._quote_item(r, dict(PARAMS))
        self.assertNotIn("unlock_points", item)
        self.assertEqual(item["price_state"], "unknown")
        self.assertFalse(item["points_known"])

    def test_trimmed_flags_zero_still_unknown(self):
        # 本体裁剪 points_known/price_state、只剩 unlock_points=0
        # 与备注「价格未知」时，仍按未知处理不标免费
        state, points = plugin._price_state(
            {"unlock_points": 0, "remark": "价格未知，确认前需复查 · 115"})
        self.assertEqual((state, points), ("unknown", None))
        state, points = plugin._price_state(
            {"unlock_points": 0, "points_known": False})
        self.assertEqual((state, points), ("unknown", None))

    def test_search_lists_unknown_without_unlock(self):
        r = row()
        del r["unlock_points"]
        self.rows = [r]
        out = plugin.search_resources(
            {"tmdb_id": 1111, "media_type": "movie"},
            dict(PARAMS), self.ctx)
        self.assertEqual(len(out["items"]), 1)
        self.assertFalse(out["items"][0]["points_known"])
        self.assertNotIn("unlock_points", out["items"][0])
        self.assertEqual(self.unlock_calls, [])  # 检索不自动扣分


class TestH2Resolve(Base):
    def resolve(self, item, max_points=10):
        ctx = dict(self.ctx, max_points=max_points)
        return plugin.resolve_resource(item, "transfer", ctx)

    def item(self, **kw):
        it = {"slug": "slug-a", "provider": "115", "title": "作品甲",
              "points_known": True, "unlock_points": 5,
              "is_unlocked": False, "remark": "解锁需 5 积分 · 115"}
        it.update(kw)
        return it

    def test_unknown_price_detail_still_unknown_zero_unlock(self):
        for bad in (None, "abc", -3):
            with self.subTest(bad=bad):
                self.calls = []
                self.detail = row(unlock_points=bad)
                out = self.resolve(self.item(points_known=False,
                                             unlock_points=0))
                self.assertEqual(out.get("error"), "price_changed")
                self.assertEqual(self.unlock_calls, [])

    def test_unknown_price_detail_confirms_then_unlock_capped(self):
        self.detail = row(unlock_points=5)
        out = self.resolve(self.item(points_known=False, unlock_points=0),
                           max_points=10)
        self.assertEqual(out["share_url"], "https://115.com/s/abc?password=1234")
        self.assertEqual(len(self.unlock_calls), 1)
        self.assertEqual(self.unlock_calls[0][2], {"max_points": 5})

    def test_unknown_price_detail_over_limit_zero_unlock(self):
        self.detail = row(unlock_points=15)
        out = self.resolve(self.item(points_known=False, unlock_points=0),
                           max_points=10)
        self.assertEqual(out.get("error"), "price_changed")
        self.assertEqual(self.unlock_calls, [])

    def test_known_quote_caps_max_points_below_limit(self):
        # 确认前涨价：报价 5、限额 10，请求体只能授权 5，服务端拒超价
        out = self.resolve(self.item(), max_points=10)
        self.assertEqual(out["points_spent"], 5)
        self.assertEqual(self.unlock_calls[0][2], {"max_points": 5})

    def test_price_rise_rejected_by_server_cap(self):
        self.unlock_error = plugin.HavenError("PRICE_EXCEEDS_LIMIT", "涨价")
        out = self.resolve(self.item(), max_points=10)
        self.assertEqual(out.get("error"), "price_changed")
        self.assertEqual(self.unlock_calls[0][2], {"max_points": 5})

    def test_quote_over_limit_zero_unlock(self):
        out = self.resolve(self.item(), max_points=3)
        self.assertEqual(out.get("error"), "price_changed")
        self.assertEqual(self.unlock_calls, [])

    def test_free_unlocks_with_zero_cap(self):
        out = self.resolve(
            self.item(unlock_points=0, remark="免费 · 115"), max_points=0)
        self.assertEqual(out["points_spent"], 0)
        self.assertEqual(self.unlock_calls[0][2], {"max_points": 0})

    def test_owned_unlocks_with_zero_cap(self):
        it = self.item(is_unlocked=True, remark="已解锁 · 115")
        del it["unlock_points"]
        out = self.resolve(it, max_points=0)
        self.assertEqual(out["points_spent"], 0)
        self.assertEqual(self.unlock_calls[0][2], {"max_points": 0})

    def test_points_known_flag_with_bad_value_rechecks_detail(self):
        for bad in (-1, "abc", None):
            with self.subTest(bad=bad):
                # 独立 data_dir，避开详情缓存
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                self.ctx = {"data_dir": tmp.name, "params": dict(PARAMS)}
                self.calls = []
                self.detail = row(unlock_points=None)
                out = self.resolve(self.item(unlock_points=bad))
                self.assertEqual(out.get("error"), "price_changed")
                self.assertEqual(self.unlock_calls, [])
                # 确实查了详情
                self.assertTrue(any(c[0] == "GET" for c in self.calls))


if __name__ == "__main__":
    unittest.main()
