"""J1 缓存键/冲突筛选、J2 部分失败缓存、J3 账号隔离/限流 回归测试。"""
import email.message
import importlib.util
import io
import json
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_juying_plugin_j13",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

REAL_SLEEP = time.sleep
PARAMS = {"api_key": "key-A-secret", "auto_checkin": False,
          "enable_115": True, "enable_guangya": True,
          "enable_magnet": True, "notify_checkin": False}


def movie(mid, year="2020", mtype="movie", title="同名片"):
    return {"id": mid, "title": title, "release_year": year,
            "movie_type": mtype}


def resource(url, rtype="115"):
    return {"share_link": url, "resource_type": rtype,
            "title": "同名片 1080p"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctx = {"data_dir": self.tmp.name, "params": dict(PARAMS)}
        self.calls = []
        self.movies = []
        self.resources = {}      # mid -> list 或 Exception
        self.movies_by_key = {}
        orig = plugin._api
        plugin._api = self.fake_api
        self.addCleanup(setattr, plugin, "_api", orig)
        plugin.time.sleep = lambda s: None
        self.addCleanup(setattr, plugin.time, "sleep", REAL_SLEEP)

    def fake_api(self, method, path, key, body=None, timeout=8,
                 context=None, deadline=None):
        self.calls.append((method, path, key, timeout))
        if path.startswith(plugin.READ_MOVIES):
            val = self.movies_by_key.get(key, self.movies)
            return val if isinstance(val, dict) else {"results": list(val)}
        if "/resources/" in path:
            mid = path.split("/movie/")[1].split("/")[0]
            val = self.resources.get(mid, [])
            if isinstance(val, Exception):
                raise val
            return val if isinstance(val, dict) else {"resources": list(val)}
        if path == plugin.KEY_CHECKIN_STATS:
            return {"checked_today": False, "my_total_days": 3,
                    "reward_points": 5}
        if path == plugin.KEY_CHECKIN_DO:
            return {"points_awarded": 5, "my_total_days": 4}
        raise AssertionError("unexpected %s %s" % (method, path))

    def search(self, query, key="key-A-secret"):
        params = dict(PARAMS, api_key=key)
        ctx = {"data_dir": self.tmp.name, "params": params}
        return plugin.search_resources(query, params, ctx)

    @property
    def movie_calls(self):
        return [c for c in self.calls
                if c[1].startswith(plugin.READ_MOVIES)]

    @property
    def resource_calls(self):
        return [c for c in self.calls if "/resources/" in c[1]]


class TestJ1CacheKeyAndConflict(Base):
    def setUp(self):
        super().setUp()
        self.movies = [movie(1, "1990"), movie(2, "2020")]
        self.resources = {
            "1": [resource("https://115.com/s/y1990")],
            "2": [resource("https://115.com/s/y2020")]}

    def test_year_in_cache_key_and_conflict_filtered(self):
        out1 = self.search({"title": "同名片", "year": 1990,
                            "media_type": "movie"})
        self.assertEqual([i["url"] for i in out1["items"]],
                         ["https://115.com/s/y1990"], out1)
        out2 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "movie"})
        self.assertEqual([i["url"] for i in out2["items"]],
                         ["https://115.com/s/y2020"], out2)
        self.assertEqual(len(self.movie_calls), 2)
        # 明确冲突年份不查资源
        fetched = {c[1].split("/movie/")[1].split("/")[0]
                   for c in self.resource_calls}
        self.assertEqual(fetched, {"1", "2"})  # 各查一次对的
        self.assertEqual(len(self.resource_calls), 2)

    def test_media_type_in_cache_key_and_conflict_filtered(self):
        self.movies = [movie(1, "2020", "movie"),
                       movie(2, "2020", "tv")]
        self.resources = {
            "1": [resource("https://115.com/s/film")],
            "2": [resource("https://115.com/s/show")]}
        out1 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "movie"})
        self.assertEqual([i["url"] for i in out1["items"]],
                         ["https://115.com/s/film"])
        out2 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "tv"})
        self.assertEqual([i["url"] for i in out2["items"]],
                         ["https://115.com/s/show"], out2)
        self.assertEqual(len(self.movie_calls), 2)
        self.assertEqual(len(self.resource_calls), 2)

    def test_aliases_in_cache_key(self):
        self.movies = [movie(1, "2020", "movie", "别名片"),
                       movie(2, "2020", "movie", "同名片")]
        self.resources = {
            "1": [resource("https://115.com/s/alias")],
            "2": [resource("https://115.com/s/main")]}
        out1 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "movie"})
        self.assertIn("https://115.com/s/main",
                      [i["url"] for i in out1["items"]])
        n = len(self.movie_calls)
        out2 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "movie",
                            "aliases": ["别名片"]})
        self.assertGreater(len(self.movie_calls), n)  # 别名不同不吃缓存
        self.assertIn("https://115.com/s/alias",
                      [i["url"] for i in out2["items"]])

    def test_provider_alias(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": [
            resource("https://115.com/s/a", "115"),
            resource("https://www.guangyapan.com/s/b", "guangya")]}
        for provider in ("光鸭", "GUANGYA"):
            with self.subTest(provider=provider):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                self.tmp = tmp
                out = self.search({"title": "同名片", "year": 2020,
                                   "media_type": "movie",
                                   "provider": provider})
                self.assertEqual([i["url"] for i in out["items"]],
                                 ["https://www.guangyapan.com/s/b"], out)


class TestJ2PartialFailure(Base):
    def test_resource_failure_empty_not_cached(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": plugin.JuyingError("NETWORK", "超时")}
        out1 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "movie"})
        self.assertEqual(out1["items"], [])
        self.resources = {"2": [resource("https://115.com/s/ok")]}
        out2 = self.search({"title": "同名片", "year": 2020,
                            "media_type": "movie"})
        self.assertEqual([i["url"] for i in out2["items"]],
                         ["https://115.com/s/ok"], out2)
        self.assertEqual(len(self.movie_calls), 2)

    def test_partial_success_not_cached(self):
        self.movies = [movie(1, "2020"), movie(2, "2020")]
        self.resources = {
            "1": [resource("https://115.com/s/one")],
            "2": plugin.JuyingError("NETWORK", "超时")}
        q = {"title": "同名片", "year": 2020, "media_type": "movie"}
        out1 = self.search(q)
        self.assertEqual(len(out1["items"]), 1)
        self.resources["2"] = [resource("https://115.com/s/two")]
        out2 = self.search(q)
        self.assertEqual(len(out2["items"]), 2, out2)
        self.assertEqual(len(self.movie_calls), 2)

    def test_trusted_empty_cached(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": []}
        q = {"title": "同名片", "year": 2020, "media_type": "movie"}
        self.assertEqual(self.search(q)["items"], [])
        self.assertEqual(self.search(q)["items"], [])
        self.assertEqual(len(self.movie_calls), 1)

    def test_stale_fallback_on_partial_empty(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": [resource("https://115.com/s/old")]}
        q = {"title": "同名片", "year": 2020, "media_type": "movie"}
        self.assertEqual(len(self.search(q)["items"]), 1)
        # 把缓存改到 400 秒前（过期但在 900 秒兜底内）
        scoped = getattr(plugin, "_scoped_path", None)
        if scoped:
            cpath = scoped(self.ctx, "search_cache.json",
                           api_key=PARAMS["api_key"])
        else:
            cpath = pathlib.Path(self.tmp.name, "search_cache.json")
        cache = json.loads(cpath.read_text(encoding="utf-8"))
        for v in cache.values():
            v["at"] = time.time() - 400
        cpath.write_text(json.dumps(cache), encoding="utf-8")
        self.resources = {"2": plugin.JuyingError("NETWORK", "超时")}
        out = self.search(q)
        self.assertEqual([i["url"] for i in out["items"]],
                         ["https://115.com/s/old"], out)
        self.assertTrue(out.get("stale"), out)


class TestJ3AccountAndRate(Base):
    def test_checkin_isolated(self):
        for key in ("key-A-secret", "key-B-secret"):
            params = dict(PARAMS, api_key=key)
            ctx = {"data_dir": self.tmp.name, "params": params}
            msg = plugin._checkin(params, ctx, scheduled=False)
            self.assertIn("成功", msg, msg)
        dos = [c for c in self.calls if c[1] == plugin.KEY_CHECKIN_DO]
        self.assertEqual(len(dos), 2, self.calls)
        lines = plugin._page_status(dict(PARAMS, api_key="key-C-secret"),
                                    self.ctx)
        self.assertIn("未签", [x for x in lines if "今日签到" in x][0])

    def test_search_cache_isolated(self):
        self.movies_by_key = {"key-A-secret": [movie(1, "2020")],
                              "key-B-secret": [movie(2, "2020")]}
        self.resources = {"1": [resource("https://115.com/s/a")],
                          "2": [resource("https://115.com/s/b")]}
        q = {"title": "同名片", "year": 2020, "media_type": "movie"}
        out_a = self.search(q, "key-A-secret")
        out_b = self.search(q, "key-B-secret")
        self.assertEqual(out_a["items"][0]["url"], "https://115.com/s/a")
        self.assertEqual(out_b["items"][0]["url"], "https://115.com/s/b",
                         out_b)
        for p in pathlib.Path(self.tmp.name).iterdir():
            self.assertNotIn("key-A-secret", p.name)

    def _http_error(self, code, retry_after):
        headers = email.message.Message()
        if retry_after:
            headers["Retry-After"] = retry_after
        return urllib.error.HTTPError(
            "https://jying.top/x", code, "err", headers,
            io.BytesIO(json.dumps(
                {"code": "api_key_cooldown",
                 "message": "冷静期"}).encode()))

    def test_cooldown_isolated_by_key(self):
        orig_open = plugin.urllib.request.urlopen

        def boom(req, timeout=None):
            raise self._http_error(429, "3600")
        plugin.urllib.request.urlopen = boom
        self.addCleanup(setattr, plugin.urllib.request, "urlopen",
                        orig_open)
        with self.assertRaises(plugin.JuyingError):
            plugin._request("GET", "/x", "key-A-secret", context=self.ctx)
        plugin.urllib.request.urlopen = orig_open
        # B 不受 A 冷静期影响
        self.movies = [movie(2, "2020")]
        self.resources = {"2": [resource("https://115.com/s/b")]}
        out_b = self.search({"title": "同名片", "year": 2020,
                             "media_type": "movie"}, "key-B-secret")
        self.assertEqual(len(out_b["items"]), 1, out_b)
        # A 仍冷静期短路、不发请求
        n = len(self.calls)
        with self.assertRaises(plugin.JuyingError):
            self.search({"title": "同名片", "year": 2020,
                         "media_type": "movie"}, "key-A-secret")
        self.assertEqual(len(self.calls), n)

    def test_retry_after_http_date_recorded(self):
        orig_open = plugin.urllib.request.urlopen
        when = datetime.now(timezone.utc) + timedelta(seconds=3600)

        def boom(req, timeout=None):
            raise self._http_error(429, format_datetime(when))
        plugin.urllib.request.urlopen = boom
        self.addCleanup(setattr, plugin.urllib.request, "urlopen",
                        orig_open)
        with self.assertRaises(plugin.JuyingError):
            plugin._request("GET", "/x", "key-A-secret", context=self.ctx)
        with self.assertRaises(plugin.JuyingError):
            plugin._check_cooldown(self.ctx, api_key="key-A-secret")

    def test_retry_429_and_deadline(self):
        calls = []
        orig = plugin._api

        def api(method, path, key, body=None, timeout=8, context=None,
                deadline=None):
            calls.append(timeout)
            raise plugin.JuyingError("HTTP_429", "限流")
        plugin._api = api
        self.addCleanup(setattr, plugin, "_api", orig)
        with self.assertRaises(plugin.JuyingError):
            plugin._retry_api("GET", "/x", "k", context=self.ctx)
        self.assertEqual(len(calls), 1)  # 429 不重试

        calls.clear()

        def api2(method, path, key, body=None, timeout=8, context=None,
                 deadline=None):
            calls.append(timeout)
            raise plugin.JuyingError("NETWORK", "超时")
        plugin._api = api2
        with self.assertRaises(plugin.JuyingError):
            plugin._retry_api("GET", "/x", "k", context=self.ctx,
                              deadline=time.time() - 1)
        self.assertEqual(len(calls), 1)  # 截止已过不重试

        calls.clear()
        with self.assertRaises(plugin.JuyingError):
            plugin._retry_api("GET", "/x", "k", timeout=7,
                              context=self.ctx,
                              deadline=time.time() + 2)
        self.assertTrue(all(t <= 2.01 for t in calls), calls)

    def test_single_concurrency_and_rate_per_key(self):
        orig_open = plugin.urllib.request.urlopen
        entered = []
        release = threading.Event()

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"{}"

        def fake_open(req, timeout=None):
            key = req.get_header("X-api-key")
            self.assertNotIn("X-api-key", req.headers)
            entered.append(key)
            if key == "key-A-secret" and len(entered) == 1:
                release.wait(5)
            return Resp()
        plugin.urllib.request.urlopen = fake_open
        self.addCleanup(setattr, plugin.urllib.request, "urlopen",
                        orig_open)
        # 恢复真实 sleep（限速要用）
        plugin.time.sleep = REAL_SLEEP
        t1 = threading.Thread(
            target=lambda: plugin._request(
                "GET", "/x", "key-A-secret", context=self.ctx))
        t1.start()
        for _ in range(100):
            if entered:
                break
            REAL_SLEEP(0.01)
        t2 = threading.Thread(
            target=lambda: plugin._request(
                "GET", "/x", "key-A-secret", context=self.ctx))
        t2.start()
        REAL_SLEEP(0.3)
        self.assertEqual(entered, ["key-A-secret"],
                         "同 Key 并发请求未串行化")
        release.set()
        t1.join(5)
        t2.join(5)
        self.assertEqual(len(entered), 2)
        # 限速：同 Key 相邻请求间隔约 1 秒（60 次/分）
        start = time.time()
        plugin._request("GET", "/x", "key-A-secret", context=self.ctx)
        self.assertGreaterEqual(time.time() - start, 0.8)


class TestJ3UnifiedDeadline(Base):
    def test_checkin_and_search_share_deadline(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": [resource("https://115.com/s/ok")]}
        orig_budget = plugin.SEARCH_BUDGET
        plugin.SEARCH_BUDGET = 2.0
        self.addCleanup(setattr, plugin, "SEARCH_BUDGET", orig_budget)
        params = dict(PARAMS, auto_checkin=True, checkin_time="00:00")
        ctx = {"data_dir": self.tmp.name, "params": params}
        out = plugin.search_resources(
            {"title": "同名片", "year": 2020, "media_type": "movie"},
            params, ctx)
        self.assertEqual(len(out["items"]), 1, out)
        self.assertTrue(any(c[1] == plugin.KEY_CHECKIN_DO
                            for c in self.calls), self.calls)
        self.assertTrue(all(c[3] <= 2.01 for c in self.calls), self.calls)


class TestR9BusinessFailure(Base):
    """R9：业务失败对象/缺字段不负缓存，仅合法空列表负缓存。"""
    Q = {"title": "同名片", "year": 2020, "media_type": "movie"}

    def test_resource_business_failure_not_cached_recovers(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": {"success": False, "message": "上游异常"}}
        self.assertEqual(self.search(self.Q)["items"], [])
        self.resources = {"2": [resource("https://115.com/s/ok")]}
        out2 = self.search(self.Q)
        self.assertEqual([i["url"] for i in out2["items"]],
                         ["https://115.com/s/ok"], out2)
        self.assertEqual(len(self.movie_calls), 2)
        self.assertEqual(len(self.resource_calls), 2)

    def test_resource_failure_variants_not_cached(self):
        for payload in ({"ok": False, "message": "上游异常"},
                        {"code": 500, "message": "上游异常"},
                        {"error": "上游异常"},
                        {"unexpected": 1},
                        {"success": False,
                         "resources": [resource("https://115.com/s/x")]}):
            with self.subTest(payload=payload):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                self.tmp = tmp
                self.calls = []
                self.movies = [movie(2, "2020")]
                self.resources = {"2": payload}
                self.assertEqual(self.search(self.Q)["items"], [])
                self.resources = {"2": [resource("https://115.com/s/ok")]}
                out2 = self.search(self.Q)
                self.assertEqual([i["url"] for i in out2["items"]],
                                 ["https://115.com/s/ok"], out2)
                self.assertEqual(len(self.movie_calls), 2)

    def test_movies_business_failure_not_cached_recovers(self):
        self.movies = {"success": False, "message": "上游异常"}
        with self.assertRaises(plugin.JuyingError):
            self.search(self.Q)
        self.movies = [movie(2, "2020")]
        self.resources = {"2": [resource("https://115.com/s/ok")]}
        out2 = self.search(self.Q)
        self.assertEqual([i["url"] for i in out2["items"]],
                         ["https://115.com/s/ok"], out2)
        self.assertEqual(len(self.movie_calls), 2)

    def test_movies_missing_field_not_cached_recovers(self):
        self.movies = {"unexpected": []}
        with self.assertRaises(plugin.JuyingError):
            self.search(self.Q)
        self.movies = [movie(2, "2020")]
        self.resources = {"2": []}
        self.assertEqual(self.search(self.Q)["items"], [])
        self.assertEqual(len(self.movie_calls), 2)

    def test_legit_empty_movies_negative_cached(self):
        self.movies = {"success": True, "results": []}
        self.assertEqual(self.search(self.Q)["items"], [])
        self.assertEqual(self.search(self.Q)["items"], [])
        self.assertEqual(len(self.movie_calls), 1)

    def test_legit_empty_resources_nested_negative_cached(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": {"success": True,
                                "data": {"resources": []}}}
        self.assertEqual(self.search(self.Q)["items"], [])
        self.assertEqual(self.search(self.Q)["items"], [])
        self.assertEqual(len(self.movie_calls), 1)
        self.assertEqual(len(self.resource_calls), 1)

    def test_stale_fallback_on_business_failure(self):
        self.movies = [movie(2, "2020")]
        self.resources = {"2": [resource("https://115.com/s/old")]}
        self.assertEqual(len(self.search(self.Q)["items"]), 1)
        cpath = plugin._scoped_path(self.ctx, "search_cache.json",
                                    api_key=PARAMS["api_key"])
        cache = json.loads(cpath.read_text(encoding="utf-8"))
        for v in cache.values():
            v["at"] = time.time() - 400
        cpath.write_text(json.dumps(cache), encoding="utf-8")
        self.resources = {"2": {"success": False, "message": "上游异常"}}
        out = self.search(self.Q)
        self.assertEqual([i["url"] for i in out["items"]],
                         ["https://115.com/s/old"], out)
        self.assertTrue(out.get("stale"), out)


class TestVersion(unittest.TestCase):
    def test_version_and_cache_doc_aligned(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(
            encoding="utf-8"))
        self.assertTrue(manifest["version"])
        self.assertEqual(manifest["author"], "β")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v"+manifest["version"], readme)
        self.assertIn("ttd-juying-v%s.zip"%manifest["version"], readme)
        self.assertIn("5 分钟缓存", readme)
        self.assertIn("15 分钟", readme)
        self.assertNotIn("2 分钟缓存", readme)
        self.assertNotIn("10 分钟内用旧缓存", readme)


if __name__ == "__main__":
    unittest.main()
