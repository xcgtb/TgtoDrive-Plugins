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
    def test_late_timeout_keeps_rows_without_caching_partial_page(self):
        movies = {"results": [{"id": 8, "title": "同名"}]}
        page1 = {"resources": [res(1, "115", "https://115.com/s/a")], "has_more": True}
        page2 = {"resources": [res(2, "115", "https://115.com/s/b")]}
        calls = [movies, page1, jy.JuyingError("NETWORK", "超时"), movies, page1, page2]
        with tempfile.TemporaryDirectory() as td, mock.patch.object(
                jy, "_retry_api", side_effect=calls):
            context = {"data_dir": td, "read_only": True}
            for n in [1, 2, 2]:
                result = jy.search_resources({"title": "同名"}, PARAMS, context)
                self.assertEqual(len(result["items"]), n)

    def test_100_valid_items_stop_before_page_three(self):
        pages = [{"results": [{"id": 8, "title": "同名", "tmdb_id": 9}]}]
        for start in [1, 51]:
            pages.append({"resources": [res(i, "115", "https://115.com/s/%d" % i)
                                        for i in range(start, start+50)], "has_more": True})
        with tempfile.TemporaryDirectory() as td, mock.patch.object(
                jy, "_retry_api", side_effect=pages) as api:
            result = jy.search_resources({"title": "同名", "tmdb_id": 9, "media_type": "tv"},
                                         PARAMS, {"data_dir": td, "read_only": True})
            self.assertEqual(len(result["items"]), 100)
            self.assertIn("tmdb_id=9&media_type=tv", api.call_args_list[0].args[1])
            self.assertEqual(api.call_count, 3)

    def test_unavailable_resource_cannot_fall_back_to_old_url(self):
        item = {"slug": "j1.2.3", "url": "https://115.com/s/old"}
        with mock.patch.object(jy, "_fetch_resources", return_value=[
                {"id": 3, "link_exposed": False}]):
            with self.assertRaises(jy.JuyingError):
                jy.resolve_resource(item, "transfer", {"params": PARAMS})

    def test_offline_target_and_kind_survive_resolution(self):
        item = {"url": "magnet:?xt=urn:btih:" + "a"*40, "provider": "guangya"}
        for action in ("copy_link", "transfer"):
            out = jy.resolve_resource(item, action, {"params": PARAMS})
            self.assertEqual(out["resource_type"], "magnet")
            self.assertEqual(out["target_provider"], "guangya")

    def test_do_not_offer_other_tmdb_work_as_requested_candidate(self):
        query = {"title": "同名", "tmdb_id": 52, "media_type": "tv"}
        rows = [{"title": "同名", "tmdb_id": 47, "movie_type": "tv"},
                {"title": "同名", "tmdb_id": 52, "tmdb_media_type": "movie"},
                {"title": "同名", "tmdb_id": 52, "tmdb_media_type": "tv"}]
        self.assertEqual(jy._conflict_filtered(rows, query), rows[2:])

    def test_has_more_on_short_or_wrapped_page(self):
        for wrap in (False, True):
            first = {"resources": [{"id": 1}], "has_more": True}
            pages = [{"data": first} if wrap else first,
                     {"resources": [{"id": 2}], "has_more": False}]
            with mock.patch.object(jy, "_retry_api", side_effect=pages):
                self.assertEqual([r["id"] for r in jy._fetch_resources(2, "fake")], [1, 2])

    def test_partial_context_params_preserve_personal_key_but_allow_clear(self):
        c = {"params": dict(PARAMS)}
        self.assertEqual(jy._api_key({"action": "test"}, c), PARAMS["api_key"])
        self.assertEqual(jy._api_key({"api_key": ""}, c), "")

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
