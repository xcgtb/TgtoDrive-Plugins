"""v1.2.5：条目带身份字段（tmdb_id/year/media_type/movie_title）；
TMDB 精确命中时只取那部候选，不被同名占名额。"""
import importlib.util, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("juying_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)

MOVIE = {"id": 2, "title": "慶餘年", "release_year": 2019,
         "movie_type": "tv", "tmdb_id": "12345"}


class V125(unittest.TestCase):
    def test_item_identity(self):
        item, prov = M._map_resource(
            {"share_link": "https://115.com/s/abc"}, "慶餘年", {},
            movie_id=2, movie=MOVIE)
        self.assertEqual(prov, "115")
        self.assertEqual(item["tmdb_id"], 12345)
        self.assertEqual(item["year"], "2019")
        self.assertEqual(item["media_type"], "tv")
        self.assertEqual(item["movie_title"], "慶餘年")

    def test_no_identity_no_fields(self):
        item, _ = M._map_resource(
            {"share_link": "https://115.com/s/abc"}, "片", {},
            movie={"id": 1, "title": "片", "tmdb_id": "", "release_year": ""})
        self.assertNotIn("tmdb_id", item)
        self.assertNotIn("year", item)

    def test_exact_tmdb_only_candidate(self):
        # 同名错年排前面，TMDB 精确命中时只查命中那部
        rows = [{"id": 1, "title": "庆余年", "release_year": 2024,
                 "movie_type": "tv", "tmdb_id": "999"},
                dict(MOVIE, title="庆余年"),
                {"id": 3, "title": "庆余年", "release_year": 2019,
                 "movie_type": "tv", "tmdb_id": ""}]
        fetched = []
        orig_fetch_movies = None
        # 直接验 search_resources 的候选选择：桩掉接口层
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td, "read_only": True,
                   "params": {"api_key": "k"}}
            M._retry_api_orig = getattr(M, "_retry_api_orig", M._retry_api)
            def fake_retry(method, path, key, body=None, timeout=7,
                           context=None, deadline=None):
                if "movies" in path or "q=" in path:
                    return {"results": rows}
                return {"results": []}
            def fake_resources(mid, key, context=None, deadline=None):
                fetched.append(mid)
                return [{"share_link": "https://115.com/s/x%s" % mid,
                         "title": "庆余年 S01E01"}]
            old_retry, old_res = M._retry_api, M._fetch_resources
            M._retry_api, M._fetch_resources = fake_retry, fake_resources
            try:
                out = M.search_resources(
                    {"title": "庆余年", "year": "2019", "media_type": "tv",
                     "tmdb_id": 12345}, {"api_key": "k"}, ctx)
            finally:
                M._retry_api, M._fetch_resources = old_retry, old_res
        self.assertEqual(fetched, [2])
        self.assertEqual(out["items"][0]["tmdb_id"], 12345)


if __name__ == "__main__":
    unittest.main()
