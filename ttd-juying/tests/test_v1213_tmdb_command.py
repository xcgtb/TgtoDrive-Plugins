"""v1.2.13 机器人命令先 TMDB 匹配回归（mock，不真打接口）。"""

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


class CommandTmdbTest(unittest.TestCase):
    def _ctx(self, tmp):
        return {"data_dir": tmp, "params": {"api_key": "k"},
                "source_id": "juying"}

    def test_command_passes_tmdb(self):
        mock_tmdb(self)
        seen = {}
        def fake_search(query, params, context, keep_slug=False):
            seen.update(query)
            return {"items": []}
        self.enterContext(mock.patch.object(m, "search_resources", fake_search))
        with tempfile.TemporaryDirectory() as tmp:
            out = m.handle_command("juying", "沙丘2 2024", self._ctx(tmp))
        self.assertEqual(out, {"items": []})
        self.assertEqual(seen["tmdb_id"], 693134)
        self.assertEqual(seen["media_type"], "movie")
        self.assertEqual((seen["year"], seen["title"]), ("2024", "沙丘2"))
        self.assertIn("Dune: Part Two", seen["aliases"])

    def test_command_fallback_direct(self):
        mock_tmdb(self, key="")
        seen = {}
        self.enterContext(mock.patch.object(
            m, "search_resources",
            lambda q, p, c, keep_slug=False: seen.update(q) or {"items": []}))
        with tempfile.TemporaryDirectory() as tmp:
            m.handle_command("juying", "沙丘2 2024", self._ctx(tmp))
        self.assertIsNone(seen["tmdb_id"])
        self.assertEqual(seen["title"], "沙丘2 2024")


if __name__ == "__main__":
    unittest.main()
