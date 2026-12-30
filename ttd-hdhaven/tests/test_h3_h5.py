"""H3 别名/纯链接、H4 账号隔离、H5 搜索路径/自检 回归测试（模拟接口）。"""
import importlib.util
import json
import pathlib
import tempfile
import time
import unittest
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_hdhaven_plugin_h35",
                                              ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

PARAMS = {"user_token": "token-A-secret", "auto_checkin": False,
          "enable_115": True, "enable_guangya": True,
          "enable_ed2k": True, "enable_magnet": True,
          "notify_checkin": False}
SLUG = "12345678-1234-1234-1234-123456789abc"
SLUG2 = "87654321-4321-4321-4321-cba987654321"


def row(**kw):
    r = {"slug": "slug-a", "pan_type": "115", "title": "作品甲 (2024)",
         "media_title": "作品甲", "tmdb_id": 1111, "media_type": "movie",
         "unlock_points": 5, "is_unlocked": False,
         "share_size": "10 GB", "user": {"nickname": "alice"}}
    r.update(kw)
    return r


def text_msg(pan_label="115网盘", provider="115", links=None, text=None):
    if text is None:
        text = ("[%s] 《作品甲 (2024)》\nTMDB: 1111\n大小：10 GB\n"
                "分享人：alice\n直达链接" % pan_label)
    return {"text": text, "provider": provider, "links": links or []}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctx = {"data_dir": self.tmp.name, "params": dict(PARAMS)}
        self.calls = []
        self.rows = []
        self.detail = {}
        self.rows_by_token = {}
        self.quota_tokens = set()
        orig = plugin._api
        plugin._api = self.fake_api
        self.addCleanup(setattr, plugin, "_api", orig)

    def fake_api(self, method, path, token, body=None, timeout=10,
                 context=None):
        self.calls.append((method, path, token, body, timeout))
        if token in self.quota_tokens and path.startswith("/resources"):
            raise plugin.HavenError("DAILY_QUOTA_EXCEEDED", "额度满")
        if method == "POST" and path.endswith("/unlock"):
            return {"url": "https://115.com/s/%s" % token,
                    "access_code": "1234", "points_left": 95}
        if method == "POST" and path.startswith("/checkin"):
            return {"earned": 5, "points": 100, "checkin_streak": 2}
        if method == "GET" and path == "/me":
            return {"nickname": token, "points": 100,
                    "checkin_today": True, "api_daily_limit": 300}
        if method == "GET" and path.startswith("/resources?"):
            return {"items": list(self.rows_by_token.get(token, self.rows))}
        if method == "GET" and path.startswith("/resources/"):
            return dict(self.detail)
        raise AssertionError("unexpected %s %s" % (method, path))

    @property
    def unlock_calls(self):
        return [c for c in self.calls if c[1].endswith("/unlock")]

    def ctx_for(self, token):
        return {"data_dir": self.tmp.name,
                "params": dict(PARAMS, user_token=token)}


class TestH3AliasAndLinks(Base):
    def test_pan_type_aliases_claimed(self):
        for pan in ("光鸭", "guangya", "GuangYa", "GUANGYA", "光鸭网盘"):
            with self.subTest(pan=pan):
                self.calls = []
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                ctx = {"data_dir": tmp.name, "params": dict(PARAMS)}
                self.rows = [row(pan_type=pan)]
                result = plugin.handle_message(
                    text_msg("光鸭", "guangya"), ctx)
                self.assertEqual(result["item"]["provider"], "guangya",
                                 result)
                self.assertEqual(self.unlock_calls, [])

    def test_english_guangya_text_and_provider_alias(self):
        self.rows = [row(pan_type="光鸭")]
        result = plugin.handle_message(
            text_msg("guangya", "光鸭"), self.ctx)
        self.assertEqual(result["item"]["provider"], "guangya", result)

    def test_search_provider_alias(self):
        for provider in ("光鸭", "GUANGYA", "guangya"):
            with self.subTest(provider=provider):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                ctx = {"data_dir": tmp.name, "params": dict(PARAMS)}
                self.rows = [row(pan_type="GuangYa"), row(slug="slug-115")]
                out = plugin.search_resources(
                    {"tmdb_id": 1111, "media_type": "movie",
                     "provider": provider}, dict(PARAMS), ctx)
                self.assertEqual([i["provider"] for i in out["items"]],
                                 ["guangya"], out)

    def test_pure_media_link_unique_claimed(self):
        self.rows = [row(media_type="tv")]
        msg = {"text": "", "provider": "",
               "links": ["https://hdhaven.com/media/tv/1111"]}
        result = plugin.handle_message(msg, self.ctx)
        self.assertIsNotNone(result)
        self.assertEqual(result["item"]["slug"], "slug-a", result)
        self.assertEqual(self.unlock_calls, [])

    def test_pure_media_link_multiple_not_claimed(self):
        self.rows = [row(media_type="tv"),
                     row(slug="slug-b", media_type="tv",
                         user={"nickname": "bob"})]
        msg = {"text": "", "provider": "",
               "links": ["https://hdhaven.com/media/tv/1111"]}
        result = plugin.handle_message(msg, self.ctx)
        self.assertTrue(result.get("claimed"))
        self.assertNotIn("item", result, result)
        self.assertEqual(self.unlock_calls, [])

    def test_multi_link_slug_not_first(self):
        self.detail = row(slug=SLUG)
        msg = text_msg(links=["https://hdhaven.com/media/movie/1111",
                              "https://hdhaven.com/resource/115/" + SLUG])
        result = plugin.handle_message(msg, self.ctx)
        self.assertEqual(result["item"]["slug"], SLUG, result)

    def test_conflicting_slug_links_not_claimed(self):
        self.detail = row(slug=SLUG)
        msg = text_msg(links=["https://hdhaven.com/resource/115/" + SLUG,
                              "https://hdhaven.com/resource/115/" + SLUG2])
        result = plugin.handle_message(msg, self.ctx)
        self.assertTrue(result.get("claimed"))
        self.assertNotIn("item", result, result)
        self.assertEqual(self.unlock_calls, [])

    def test_slug_vs_media_link_conflict_not_claimed(self):
        self.detail = row(slug=SLUG, tmdb_id=2222)
        msg = {"text": "", "provider": "",
               "links": ["https://hdhaven.com/media/movie/1111",
                         "https://hdhaven.com/resource/115/" + SLUG]}
        result = plugin.handle_message(msg, self.ctx)
        self.assertTrue(result.get("claimed"))
        self.assertNotIn("item", result, result)

    def test_offline_disabled_english_text_no_search(self):
        for label, key in (("magnet", "enable_magnet"),
                           ("ED2K", "enable_ed2k")):
            with self.subTest(label=label):
                self.calls = []
                params = dict(PARAMS, **{key: False})
                ctx = {"data_dir": self.tmp.name, "params": params}
                result = plugin.handle_message(
                    text_msg(label, ""), ctx)
                self.assertTrue(result.get("claimed"), result)
                self.assertNotIn("item", result)
                self.assertIn("关闭", result.get("summary") or "")
                self.assertEqual(self.calls, [])


class TestH4AccountIsolation(Base):
    def item(self, **kw):
        it = {"slug": "slug-a", "provider": "115", "title": "作品甲",
              "points_known": True, "unlock_points": 5,
              "is_unlocked": False, "remark": "解锁需 5 积分 · 115"}
        it.update(kw)
        return it

    def resolve(self, token):
        ctx = self.ctx_for(token)
        ctx["max_points"] = 10
        return plugin.resolve_resource(self.item(), "transfer", ctx)

    def test_unlocked_cache_isolated_a_b_a(self):
        out_a = self.resolve("token-A-secret")
        self.assertIn("token-A-secret", out_a["share_url"])
        out_b = self.resolve("token-B-secret")
        self.assertIn("token-B-secret", out_b["share_url"], out_b)
        self.assertEqual(len(self.unlock_calls), 2)
        out_a2 = self.resolve("token-A-secret")
        self.assertIn("token-A-secret", out_a2["share_url"])
        self.assertEqual(len(self.unlock_calls), 2)  # A 仍读自己的缓存
        for p in pathlib.Path(self.tmp.name).iterdir():
            self.assertNotIn("token-A-secret", p.name)
            self.assertNotIn("token-B-secret", p.name)

    def test_legacy_unlocked_cache_not_reused(self):
        pathlib.Path(self.tmp.name, "unlocked.json").write_text(
            json.dumps({"slug-a": {"url": "https://115.com/s/legacy",
                                   "access_code": "9999"}}),
            encoding="utf-8")
        out = self.resolve("token-B-secret")
        self.assertIn("token-B-secret", out["share_url"], out)
        self.assertEqual(len(self.unlock_calls), 1)

    def test_search_cache_isolated(self):
        self.rows_by_token = {
            "token-A-secret": [row(slug="slug-a")],
            "token-B-secret": [row(slug="slug-b")]}
        q = {"tmdb_id": 1111, "media_type": "movie"}
        out_a = plugin.search_resources(
            q, dict(PARAMS), self.ctx_for("token-A-secret"))
        out_b = plugin.search_resources(
            q, dict(PARAMS, user_token="token-B-secret"),
            self.ctx_for("token-B-secret"))
        self.assertEqual(out_a["items"][0]["slug"], "slug-a")
        self.assertEqual(out_b["items"][0]["slug"], "slug-b", out_b)

    def test_detail_cache_isolated(self):
        # 价格未知走详情：A 详情 5 分，B 详情 6 分，B 必须重新查详情
        prices = {"token-A-secret": 5, "token-B-secret": 6}
        orig = plugin._api

        def api(method, path, token, body=None, timeout=10, context=None):
            self.calls.append((method, path, token, body, timeout))
            if path.endswith("/unlock"):
                return {"url": "https://115.com/s/x", "points_left": 90}
            return row(unlock_points=prices[token])
        plugin._api = api
        self.addCleanup(setattr, plugin, "_api", orig)
        for token in prices:
            ctx = self.ctx_for(token)
            ctx["max_points"] = 10
            plugin.resolve_resource(
                self.item(points_known=False, unlock_points=0),
                "transfer", ctx)
        detail_calls = [c for c in self.calls
                        if c[0] == "GET" and c[1].startswith("/resources/")]
        self.assertEqual(len(detail_calls), 2, self.calls)
        caps = [c[3]["max_points"] for c in self.unlock_calls]
        self.assertEqual(caps, [5, 6], self.calls)

    def test_checkin_isolated(self):
        for token in ("token-A-secret", "token-B-secret"):
            msg = plugin._checkin(dict(PARAMS, user_token=token),
                                  self.ctx_for(token), scheduled=False)
            self.assertIn("成功", msg, msg)
        posts = [c for c in self.calls if c[1].startswith("/checkin")]
        self.assertEqual(len(posts), 2, self.calls)

    def test_quota_meltdown_isolated(self):
        self.quota_tokens = {"token-A-secret"}
        self.rows = [row()]
        q = {"tmdb_id": 1111, "media_type": "movie"}
        out_a = plugin.search_resources(
            q, dict(PARAMS), self.ctx_for("token-A-secret"))
        self.assertEqual(out_a.get("error_code"), "quota_exceeded")
        out_b = plugin.search_resources(
            q, dict(PARAMS, user_token="token-B-secret"),
            self.ctx_for("token-B-secret"))
        self.assertEqual(len(out_b["items"]), 1, out_b)
        # A 当天仍熔断、不再发请求
        n = len(self.calls)
        out_a2 = plugin.search_resources(
            q, dict(PARAMS), self.ctx_for("token-A-secret"))
        self.assertEqual(out_a2.get("error_code"), "quota_exceeded")
        self.assertEqual(len(self.calls), n)

    def test_logout_then_other_account_no_reuse(self):
        pathlib.Path(self.tmp.name, "token.json").write_text(
            json.dumps({"access_token": "token-A-secret"}),
            encoding="utf-8")
        self.resolve("token-A-secret")
        plugin.logout_oauth(self.ctx)
        out_b = self.resolve("token-B-secret")
        self.assertIn("token-B-secret", out_b["share_url"], out_b)


class TestH5SearchPathAndSelfCheck(Base):
    def _settings_ctx(self, action="authorize"):
        parent = pathlib.Path(self.tmp.name)
        data = parent / "data"
        data.mkdir(exist_ok=True)
        (parent / "settings.json").write_text(
            json.dumps({"params": dict(PARAMS, action=action)}),
            encoding="utf-8")
        return {"data_dir": str(data), "params": dict(PARAMS)}

    def _saved_action(self):
        doc = json.loads(pathlib.Path(
            self.tmp.name, "settings.json").read_text(encoding="utf-8"))
        return doc["params"].get("action")

    def test_search_does_not_retry_pending(self):
        queue = [{"key": "k1", "text": "旧消息", "links": [],
                  "at": int(time.time()), "queued_date": "2020-01-01"}]
        qpath = pathlib.Path(self.tmp.name, "pending_queue.json")
        qpath.write_text(json.dumps(queue), encoding="utf-8")
        self.rows = [row()]
        params = dict(PARAMS, ttd_token="ttd-dummy")
        out = plugin.search_resources(
            {"tmdb_id": 1111, "media_type": "movie"}, params, self.ctx)
        self.assertEqual(len(out["items"]), 1)
        self.assertEqual(json.loads(qpath.read_text(encoding="utf-8")),
                         queue)

    def test_retry_pending_attempt_and_time_budget(self):
        queue = [{"key": "k%d" % i, "text": "旧消息%d" % i, "links": [],
                  "at": int(time.time()), "queued_date": "2020-01-01"}
                 for i in range(30)]
        scoped = getattr(plugin, "_scoped_path", None)
        if scoped:
            qpath = scoped(self.ctx, "pending_queue.json",
                           token=PARAMS["user_token"])
        else:
            qpath = pathlib.Path(self.tmp.name, "pending_queue.json")
        qpath.write_text(json.dumps(queue), encoding="utf-8")
        attempts = []
        orig_open = plugin.urllib.request.urlopen

        def fake_open(req, timeout=None):
            attempts.append(timeout)
            time.sleep(0.05)
            raise urllib.error.URLError("down")
        plugin.urllib.request.urlopen = fake_open
        self.addCleanup(setattr, plugin.urllib.request, "urlopen",
                        orig_open)
        params = dict(PARAMS, ttd_token="ttd-dummy")
        try:
            plugin._retry_pending(params, self.ctx, budget=0.12)
        except TypeError:
            plugin._retry_pending(params, self.ctx)
        self.assertLessEqual(len(attempts), 4, attempts)
        self.assertTrue(all(t <= 10 for t in attempts), attempts)
        remain = json.loads(qpath.read_text(encoding="utf-8"))
        self.assertEqual(len(remain), 30)

    def test_maybe_checkin_quick_timeouts(self):
        self.rows = [row()]
        params = dict(PARAMS, auto_checkin=True, checkin_time="00:00")
        ctx = {"data_dir": self.tmp.name, "params": params}
        plugin.search_resources(
            {"tmdb_id": 1111, "media_type": "movie"}, params, ctx)
        checkin = [c for c in self.calls if c[1].startswith("/checkin")]
        me = [c for c in self.calls if c[1] == "/me"]
        self.assertEqual(len(checkin), 1, self.calls)
        self.assertLessEqual(checkin[0][4], 4)
        if me:
            self.assertLessEqual(me[0][4], 2)

    def test_run_authorize_resets_saved_action(self):
        ctx = self._settings_ctx("authorize")
        plugin.run(dict(PARAMS, action="authorize"), ctx)
        self.assertEqual(self._saved_action(), "scheduled")
        self.assertFalse(pathlib.Path(
            ctx["data_dir"], "heartbeat.json").exists())

    def test_run_error_resets_saved_action(self):
        ctx = self._settings_ctx("checkin")
        with self.assertRaises(Exception):
            plugin.run({"action": "checkin", "user_token": ""}, ctx)
        self.assertEqual(self._saved_action(), "scheduled")

    def test_page_status_not_claim_corrected_when_not(self):
        lines = plugin._page_status(dict(PARAMS, action="authorize"),
                                    self.ctx)
        line = [x for x in lines if "运行动作" in x][0]
        self.assertIn("✗", line, line)
        self.assertNotIn("已自动纠正", line)

    def test_reset_failure_warned(self):
        parent = pathlib.Path(self.tmp.name)
        data = parent / "data"
        data.mkdir()
        (parent / "settings.json").mkdir()  # 写不进去
        ctx = {"data_dir": str(data), "params": dict(PARAMS)}
        result = plugin.run(dict(PARAMS, action="authorize"), ctx)
        self.assertIn("未能自动纠正", result["message"])


class TestVersion(unittest.TestCase):
    def test_version_aligned(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(
            encoding="utf-8"))
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("v0.7.17", readme)
        self.assertIn("__HDHAVEN_CLIENT_ID__",
                      (ROOT / "plugin.py").read_text(encoding="utf-8"))

    def test_checkin_mode_default_normal(self):
        manifest = json.loads((ROOT / "plugin.json").read_text(
            encoding="utf-8"))
        mode = [i for i in manifest["inputs"]
                if i["name"] == "checkin_mode"][0]
        self.assertEqual(mode["default"], "normal")


if __name__ == "__main__":
    unittest.main()
