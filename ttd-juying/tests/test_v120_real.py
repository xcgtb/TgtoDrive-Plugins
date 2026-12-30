"""v1.2.0 真实 Key 实测回归：分页/123/TMDB/分类/隐藏/标题。"""
import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("jy120", ROOT / "plugin.py")
jy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jy)

PARAMS = {"api_key": "test-key", "auto_checkin": False}


def ctx():
    return {"data_dir": tempfile.mkdtemp(), "params": dict(PARAMS)}


def res(rid, rtype, link, **kw):
    d = {"id": rid, "resource_type": rtype, "share_link": link,
         "extraction_code": kw.pop("code", ""), "link_exposed": True,
         "file_size": kw.pop("size", ""), "resolution": kw.pop("resolution", "4k"),
         "specs": kw.pop("specs", {}), "spec_badges": kw.pop("badges", [])}
    d.update(kw)
    return d


class TestV120(unittest.TestCase):
    def test_manifest_optional_key_and_123(self):
        m = json.loads((ROOT / "plugin.json").read_text())
        self.assertTrue(m["version"] >= "1.2.0")
        inputs = {i["name"]: i for i in m["inputs"]}
        self.assertFalse(inputs["api_key"]["required"])
        self.assertIn("enable_123", inputs)
        self.assertIn("enable_123", m["settings_section"]["fields"])

    def test_pagination_and_types(self):
        page1 = [res(i, "MagnetLink", "magnet:?xt=urn:btih:%040d" % i)
                 for i in range(50)]
        page2 = [res(100, "115", "https://115.com/s/abc", code="ja90"),
                 res(101, "123", "https://www.123912.com/s/xyz"),
                 res(102, "ed2k", "ed2k://|file|a.mkv|1|ABC|/"),
                 res(103, "baidu", "https://pan.baidu.com/s/1"),
                 res(104, "guangya", "https://www.guangyapan.com/s/g",
                     link_exposed=False)]
        movies = {"status": "success", "results": [
            {"id": 831, "title": "沙丘2", "release_year": 2024,
             "movie_type": "movie", "tmdb_id": "693134"}]}

        def fake(method, path, key, **kw):
            if "movies" in path:
                return movies
            if "page=2" in path:
                return {"status": "success", "has_more": False,
                        "resources": page2}
            return {"status": "success", "has_more": True,
                    "resources": page1}
        with mock.patch.object(jy, "_retry_api", side_effect=fake):
            out = jy.search_resources(
                {"title": "沙丘2", "year": "2024", "media_type": "movie",
                 "tmdb_id": 693134}, dict(PARAMS), ctx())
        types = [i["resource_type"] for i in out["items"]]
        self.assertIn("123", types)
        self.assertIn("ed2k", types)
        self.assertEqual(types.count("115"), 1)
        self.assertNotIn("guangya", types)  # 隐藏链接不映射
        self.assertNotIn("baidu", types)
        item115 = next(i for i in out["items"]
                       if i["resource_type"] == "115")
        self.assertEqual(item115["password"], "ja90")
        self.assertNotIn("ja90", item115.get("remark", ""))
        self.assertFalse(item115["title"].startswith("沙丘2 沙丘2"))

    def test_provider_classification(self):
        resources = [res(1, "115", "https://115.com/s/a"),
                     res(2, "MagnetLink", "magnet:?xt=urn:btih:abc"),
                     res(3, "ed2k", "ed2k://|file|a.mkv|1|ABC|/")]
        movies = {"results": [{"id": 1, "title": "片", "movie_type": "movie"}]}

        def fake(method, path, key, **kw):
            if "movies" in path:
                return movies
            return {"has_more": False, "resources": resources}
        for provider, expect in (("115", ["115"]), ("magnet", ["magnet"]),
                                 ("ed2k", ["ed2k"])):
            with mock.patch.object(jy, "_retry_api", side_effect=fake):
                out = jy.search_resources(
                    {"title": "片", "provider": provider},
                    dict(PARAMS), ctx())
            self.assertEqual([i["resource_type"] for i in out["items"]],
                             expect, provider)

    def test_tmdb_exact_rank(self):
        q = {"title": "庆余年", "year": "2019", "media_type": "tv",
             "tmdb_id": 12345, "aliases": []}
        wrong = {"id": 1, "title": "庆余年", "release_year": 2024,
                 "movie_type": "tv", "tmdb_id": ""}
        right = {"id": 2, "title": "庆余年", "release_year": 2019,
                 "movie_type": "tv", "tmdb_id": "12345"}
        self.assertGreater(jy._rank_movie(right, q, 1),
                           jy._rank_movie(wrong, q, 0))

    def test_command_no_direct_link(self):
        resources = [res(9, "115", "https://115.com/s/a", code="ab12")]
        movies = {"results": [{"id": 5, "title": "片", "movie_type": "movie"}]}

        def fake(method, path, key, **kw):
            if "movies" in path:
                return movies
            return {"has_more": False, "resources": resources}
        with mock.patch.object(jy, "_retry_api", side_effect=fake):
            out = jy.handle_command("juying", "片", ctx())
        item = out["items"][0]
        self.assertEqual(item["link_type"], "resolve")
        self.assertEqual(item["url"], "https://jying.top/movie/5")
        self.assertNotIn("password", item)
        self.assertEqual(item["unlock_points"], 0)


if __name__ == "__main__":
    unittest.main()
