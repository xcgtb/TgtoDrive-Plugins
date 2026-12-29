import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import plugin


class MergeTest(unittest.TestCase):
    def test_dedupe_and_source_stack(self):
        a = plugin._norm_board_item(
            {"title": "综艺A", "year": "2026", "media_type": "tv",
             "tmdb_id": 1, "rank": 3, "score": 8.0}, "豆瓣综艺")
        b = plugin._norm_board_item(
            {"title": "综艺A", "year": "2026", "media_type": "tv",
             "tmdb_id": 1, "rank": 1, "douban_rating": 8.6}, "猫眼综艺")
        c = plugin._norm_board_item(
            {"title": "综艺B", "year": "2026", "media_type": "tv",
             "tmdb_id": 2, "rank": 1, "score": 9.0}, "豆瓣综艺")
        out = plugin._merge([a, b, c])
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["title"], "综艺A")  # 多榜上榜靠前
        self.assertEqual(out[0]["sources"], ["豆瓣综艺", "猫眼综艺"])
        self.assertEqual(out[0]["rank"], 1)

    def test_no_token_error(self):
        r = plugin._boards({}, {})
        self.assertIn("令牌", r["error"])

    def test_unknown_points_no_transfer(self):
        r = plugin._transfer({"token": "x"}, {"points_known": False})
        self.assertIn("价格未知", r["error"])

    def test_receipt_failure_first(self):
        self.assertTrue(plugin._receipt_error({"success": False, "message": "x"}))
        self.assertTrue(plugin._receipt_error({"code": 500}))
        self.assertIsNone(plugin._receipt_error({"success": True}))
        self.assertTrue(plugin._receipt_error({}))

    def test_manifest_actions_match(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "plugin.json"),
                  encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["version"], plugin.VERSION)
        self.assertEqual(meta["sidebar"]["actions"],
                         ["boards", "search", "transfer"])


if __name__ == "__main__":
    unittest.main()


class CategoryTest(unittest.TestCase):
    def test_categories_order(self):
        self.assertEqual([k for k, _ in plugin.CATEGORIES],
                         ["recommend", "tv", "movie", "short", "anime", "variety"])

    def test_badge_and_short(self):
        it = plugin._norm_board_item(
            {"title": "剧A", "year": "2026", "media_type": "tv",
             "origin_country": ["CN"]}, "豆瓣实时")
        it.update(episodes=34, status="Returning Series", ep_runtime=45)
        self.assertEqual(plugin._badge(it), "共34集 · 2026 · 中国大陆")
        self.assertFalse(plugin._is_short(it))
        it.update(episodes=30, status="Ended", ep_runtime=10)
        self.assertEqual(plugin._badge(it), "全30集 · 2026 · 中国大陆")
        self.assertTrue(plugin._is_short(it))
