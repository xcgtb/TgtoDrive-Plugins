"""v0.2.24 机器人 /pansou + 先 TMDB 匹配回归（mock，不真打接口）。"""

import importlib.util, io, json, pathlib, tempfile, unittest
from unittest import mock
spec = importlib.util.spec_from_file_location(
    "plugin_under_test", pathlib.Path(__file__).parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

TMDB = {"results": [
    {"id": 1, "media_type": "person", "name": "沙丘2", "popularity": 99},
    {"id": 693134, "media_type": "movie", "title": "沙丘2",
     "original_title": "Dune: Part Two", "release_date": "2024-02-27",
     "popularity": 50},
    {"id": 438631, "media_type": "movie", "title": "沙丘",
     "original_title": "Dune", "release_date": "2021-09-15",
     "popularity": 80},
    {"id": 999, "media_type": "movie", "title": "无关片",
     "original_title": "Other", "release_date": "2024-01-01",
     "popularity": 100}]}


def mock_tmdb(test, payload=TMDB, exc=None, key="test-key"):
    calls = []
    test.enterContext(mock.patch.object(
        m, "_tmdb_host_env",
        lambda k: key if k == "ENV_TMDB_API_KEY" else ""))
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake(req, timeout=0):
        calls.append((req.full_url, timeout))
        if exc is not None:
            raise exc
        return R(json.dumps(payload).encode())
    test.enterContext(mock.patch.object(m.urllib.request, "urlopen", fake))
    return calls


class TmdbMatchTest(unittest.TestCase):
    def test_parse_year(self):
        self.assertEqual(m._tmdb_parse_args("沙丘2 2024"), ("沙丘2", "2024"))
        self.assertEqual(m._tmdb_parse_args("沙丘2 (2024)"), ("沙丘2", "2024"))
        self.assertEqual(m._tmdb_parse_args("1917"), ("1917", ""))
        self.assertEqual(m._tmdb_parse_args("沙丘2"), ("沙丘2", ""))

    def test_match_hit(self):
        calls = mock_tmdb(self)
        hit = m._tmdb_match("沙丘2 2024")
        self.assertEqual(hit["tmdb_id"], 693134)
        self.assertEqual(hit["media_type"], "movie")
        self.assertEqual((hit["title"], hit["year"]), ("沙丘2", "2024"))
        self.assertIn("Dune: Part Two", hit["aliases"])
        self.assertIn("/search/multi?", calls[0][0])
        self.assertEqual(calls[0][1], 5)

    def test_fallbacks(self):
        with self.subTest("no key"):
            with mock.patch.object(m, "_tmdb_host_env", lambda k: ""):
                self.assertIsNone(m._tmdb_match("沙丘2"))
        with self.subTest("api failure"):
            mock_tmdb(self, exc=OSError("boom"))
            self.assertIsNone(m._tmdb_match("沙丘2"))
        with self.subTest("no confident hit"):
            mock_tmdb(self, payload={"results": [
                {"id": 5, "media_type": "movie", "title": "别的片",
                 "release_date": "2024-01-01", "popularity": 10}]})
            self.assertIsNone(m._tmdb_match("沙丘2"))
        with self.subTest("year conflict"):
            mock_tmdb(self)
            self.assertIsNone(m._tmdb_match("沙丘 1984"))


ITEMS = [
    {"title": "沙丘2 2024 1080p",
     "url": "https://115.com/s/abc?password=xy12", "password": "xy12",
     "provider": "115", "target_provider": "115",
     "resource_type": "115", "pan_type": "115", "remark": "115"},
    {"title": "沙丘2 磁力",
     "url": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
     "provider": "115", "target_provider": "115", "link_type": "offline",
     "resource_type": "magnet", "pan_type": "magnet",
     "remark": "磁力 · 磁力离线到115"},
    {"title": "沙丘2 ED2K",
     "url": "ed2k://|file|a.mkv|123|0123456789abcdef0123456789abcdef|/",
     "provider": "115", "target_provider": "115", "link_type": "offline",
     "resource_type": "ed2k", "pan_type": "ed2k",
     "remark": "ED2K · ED2K离线到115"}]


class CommandTest(unittest.TestCase):
    def test_manifest_command_declared(self):
        d = json.loads((pathlib.Path(__file__).parents[1]
                        / "plugin.json").read_text())
        src = d["media_sources"][0]
        self.assertEqual(src["commands"],
                         [{"command": "pansou", "label": "盘搜搜索"}])
        self.assertTrue(src["resolve"] and src["search"])
        self.assertEqual(src["default_message_limits"],
                         {"single": 0, "daily": 0})
        self.assertEqual(d["version"], m.VERSION)
        self.assertEqual(d["version"], "0.2.24")

    def test_command_items_and_resolve(self):
        mock_tmdb(self)
        kws = []
        def fake_search(query, params, context):
            kws.append(query["title"])
            return {"items": [dict(i) for i in ITEMS]}
        self.enterContext(mock.patch.object(m, "search_resources", fake_search))
        with tempfile.TemporaryDirectory() as tmp:
            ctx = {"data_dir": tmp, "params": {}}
            out = m.handle_command("pansou", "沙丘2 2024", ctx)
            self.assertEqual(kws, ["沙丘2 2024"])  # 规范片名带年份
            items = out["items"]
            self.assertEqual(len(items), 3)
            for it in items:
                self.assertEqual(it["link_type"], "resolve")
                self.assertTrue(1 <= len(it["slug"]) <= 160)
                self.assertEqual(it["unlock_points"], 0)
                self.assertTrue(it["is_unlocked"] and it["points_known"])
                self.assertEqual(it["provider"], "115")
                self.assertEqual(it["target_provider"], "115")
                self.assertNotIn("password", it)
                self.assertNotIn("xy12", it["remark"])
                self.assertNotIn("xy12", it["url"])
            share = m.resolve_resource(items[0], "transfer", ctx)
            self.assertEqual(share["provider"], "115")
            self.assertEqual(share["password"], "xy12")
            self.assertIn("115.com/s/abc", share["share_url"])
            self.assertEqual(share["points_spent"], 0)
            off = m.resolve_resource(items[1], "transfer", ctx)
            self.assertEqual((off["link_type"], off["provider"]),
                             ("offline", "115"))
            self.assertTrue(off["link"].startswith("magnet:"))
            ed = m.resolve_resource(items[2], "copy_link", ctx)
            self.assertEqual(ed["link_type"], "offline")
            self.assertTrue(ed["share_url"].startswith("ed2k:"))

    def test_command_fallback_original_keyword(self):
        # 命中用规范片名搜不到 -> 回退原片名再搜一次
        mock_tmdb(self, payload={"results": [
            {"id": 693134, "media_type": "movie", "title": "沙丘2",
             "original_title": "Dune: Part Two",
             "release_date": "2024-02-27", "popularity": 50}]})
        kws = []
        def fake_search(query, params, context):
            kws.append(query["title"])
            return {"items": [] if len(kws) == 1 else [dict(ITEMS[0])]}
        self.enterContext(mock.patch.object(m, "search_resources", fake_search))
        with tempfile.TemporaryDirectory() as tmp:
            out = m.handle_command("pansou", "dune part two 2024",
                                   {"data_dir": tmp, "params": {}})
        # 原名包含命中规范名「沙丘2 2024」先搜，空结果回退原 args
        self.assertEqual(kws, ["沙丘2 2024", "dune part two 2024"])
        self.assertEqual(len(out["items"]), 1)

    def test_command_no_tmdb_key_direct(self):
        mock_tmdb(self, key="")
        kws = []
        self.enterContext(mock.patch.object(
            m, "search_resources",
            lambda q, p, c: kws.append(q["title"]) or {"items": []}))
        with tempfile.TemporaryDirectory() as tmp:
            out = m.handle_command("pansou", "某片",
                                   {"data_dir": tmp, "params": {}})
        self.assertEqual(out, {"items": []})
        self.assertEqual(kws, ["某片"])


if __name__ == "__main__":
    unittest.main()
