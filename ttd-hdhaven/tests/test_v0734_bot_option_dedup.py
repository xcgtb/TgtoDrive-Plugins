"""v0.7.34 机器人选项误报过期回归：slug 去重 + 条目链接逐条唯一。"""

import importlib.util, json, pathlib, unittest
from unittest import mock
spec = importlib.util.spec_from_file_location(
    "plugin_under_test", pathlib.Path(__file__).parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


def row(slug, pan="magnet"):
    return {"slug": slug, "pan_type": pan, "title": "金色 (2026)",
            "media_type": "tv", "tmdb_id": 294487,
            "price_state": "free", "unlock_points": 0}


class BotOptionDedupTest(unittest.TestCase):
    def test_quote_url_unique_per_slug(self):
        a = m._quote_item(row("imp-aaa"), {})
        b = m._quote_item(row("imp-bbb"), {})
        self.assertNotEqual(a["url"], b["url"])
        self.assertTrue(a["url"].endswith("#imp-aaa"))
        self.assertIn("/media/tv/294487", a["url"])

    def test_search_dedupes_slug(self):
        rows = [row("imp-aaa"), row("imp-aaa"), row("imp-bbb")]
        with mock.patch.object(m, "_require_token", return_value="t"), \
                mock.patch.object(m, "_raw_rows", return_value=rows):
            out = m.search_resources(
                {"title": "金色"}, {}, {"read_only": True})
        self.assertEqual([i["slug"] for i in out["items"]],
                         ["imp-aaa", "imp-bbb"])

    def test_command_dedupes_and_caps(self):
        items = [{"slug": "s%d" % (i % 40)} for i in range(50)]
        with mock.patch.object(m, "_tmdb_query",
                               lambda t, s: {"title": t}), \
                mock.patch.object(m, "search_resources",
                                  lambda q, p, c: {"items": items}):
            out = m.handle_command("hdhaven", "金色", {"params": {}})
        slugs = [i["slug"] for i in out["items"]]
        self.assertEqual(len(slugs), 30)
        self.assertEqual(len(set(slugs)), 30)

    def test_version_aligned(self):
        root = pathlib.Path(__file__).parents[1]
        ver = json.loads((root / "plugin.json").read_text())["version"]
        self.assertGreaterEqual(tuple(map(int,ver.split("."))),(0,7,34))
        self.assertIn("v" + ver, (root / "README.md").read_text()
                      .splitlines()[0])


if __name__ == "__main__":
    unittest.main()
