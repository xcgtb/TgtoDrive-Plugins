"""转盘模拟测试：海报缓存/合并、历史排除键、实际数量、多服务器标识。"""
import importlib.util
import json
import pathlib
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ttd_wheel_plugin", ROOT / "plugin.py")
wheel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wheel)


def item(title, tmdb_id="", media_type="movie", year="2020", poster_url=""):
    return {"title": title, "type": "剧集" if media_type == "tv" else "电影",
            "media_type": media_type, "tmdb_id": tmdb_id, "year": year,
            "genres": [], "libraries": [], "created_at": "2026-12-27",
            "image_id": "img", "server_id": "srv", "overview": "",
            "score": None, "poster_url": poster_url}


class FakeResp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b"x" * 100


class WheelTest(unittest.TestCase):
    def setUp(self):
        wheel._poster_cache.clear()
        wheel._poster_inflight.clear()

    def test_poster_cache_and_concurrent_merge(self):
        calls = []

        def fake_open(req, timeout=0):
            calls.append(req.full_url)
            time.sleep(0.05)
            return FakeResp()

        url = "https://image.tmdb.org/t/p/w500/a.jpg"
        with mock.patch.object(wheel.urllib.request, "urlopen", fake_open):
            results = []
            threads = [threading.Thread(target=lambda: results.append(wheel._poster_data(url)))
                       for _ in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            again = wheel._poster_data(url)  # 换批命中缓存
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(r.startswith("data:image/jpeg;base64,") for r in results))
        self.assertEqual(again, results[0])

    def test_poster_cache_capacity_and_expiry(self):
        with mock.patch.object(wheel.urllib.request, "urlopen",
                               lambda req, timeout=0: FakeResp()):
            for i in range(wheel.POSTER_CACHE_MAX + 5):
                wheel._poster_data("https://image.tmdb.org/t/p/w500/%d.jpg" % i)
        self.assertLessEqual(len(wheel._poster_cache), wheel.POSTER_CACHE_MAX)
        # 过期条目重新下载
        url = "https://image.tmdb.org/t/p/w500/expired.jpg"
        wheel._poster_cache[url] = (time.time() - 1, "data:old")
        with mock.patch.object(wheel.urllib.request, "urlopen",
                               lambda req, timeout=0: FakeResp()):
            self.assertNotEqual(wheel._poster_data(url), "data:old")

    def test_poster_failure_fallback_short_cached(self):
        calls = []

        def boom(req, timeout=0):
            calls.append(1)
            raise OSError("down")

        url = "https://image.tmdb.org/t/p/w500/b.jpg"
        with mock.patch.object(wheel.urllib.request, "urlopen", boom):
            self.assertEqual(wheel._poster_data(url),
                             "https://image.tmdb.org/t/p/w185/b.jpg")
            wheel._poster_data(url)
        self.assertEqual(len(calls), 1)

    def test_exclude_by_tmdb_not_title_and_legacy_compat(self):
        remake_old = item("同名", "111", year="1990")
        remake_new = item("同名", "222", year="2020")
        keys, legacy = wheel._parse_exclude([{"key": "movie:111"}])
        self.assertTrue(wheel._is_excluded(remake_old, keys, legacy))
        self.assertFalse(wheel._is_excluded(remake_new, keys, legacy))
        # 旧历史只有片名：兼容按片名排（两部都排，与旧行为一致）
        keys, legacy = wheel._parse_exclude(["同名"])
        self.assertTrue(wheel._is_excluded(remake_new, keys, legacy))
        # 无 TMDB 时片名+年份精确排
        keys, legacy = wheel._parse_exclude([{"title": "同名", "year": "1990"}])
        self.assertTrue(wheel._is_excluded(item("同名", "", year="1990"), keys, legacy))
        self.assertFalse(wheel._is_excluded(item("同名", "", year="2020"), keys, legacy))

    def test_pool_actual_count_and_batch_dedupe(self):
        pool = [item("片%d" % i, str(i), poster_url="https://image.tmdb.org/t/p/w500/same.jpg")
                for i in range(3)]
        calls = []

        def fake_open(req, timeout=0):
            calls.append(1)
            return FakeResp()

        with mock.patch.object(wheel, "_pool", lambda: pool), \
                mock.patch.object(wheel.urllib.request, "urlopen", fake_open):
            out = wheel.handle_page_action("pool", {"exclude": []}, None)
        self.assertEqual(len(out["picks"]), 3)
        self.assertEqual(len(calls), 1)  # 同批同图只下一次
        self.assertEqual(out["picks"][0]["key"], "movie:%s" % out["picks"][0]["tmdb_id"])
        with mock.patch.object(wheel, "_pool", lambda: pool):
            result = wheel.run({}, None)
        self.assertIn("本轮 3 部", result["ui"][-2]["text"])
        with mock.patch.object(wheel, "_pool", lambda: []):
            self.assertEqual(wheel.handle_page_action("pool", {}, None)["picks"], [])

    def test_pool_server_and_image_fallback_from_db(self):
        with tempfile.TemporaryDirectory() as td:
            db = pathlib.Path(td) / "inv.db"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE inventory_servers (id TEXT)")
            conn.execute("INSERT INTO inventory_servers VALUES ('first-srv')")
            conn.execute("CREATE TABLE inventory_works "
                         "(title_sort TEXT, type TEXT, year TEXT, created_at TEXT, data TEXT, image_id TEXT)")
            conn.execute("INSERT INTO inventory_works VALUES (?,?,?,?,?,?)",
                         ("甲", "movie", "2020", "2026-12-27",
                          json.dumps({"title": "甲", "tmdb_id": 1, "server_id": "srv-b"}), "col-img"))
            conn.execute("INSERT INTO inventory_works VALUES (?,?,?,?,?,?)",
                         ("乙", "tv", "2021", "2026-12-26",
                          json.dumps({"title": "乙", "tmdb_id": 2}), "col-img-2"))
            conn.commit()
            conn.close()
            with mock.patch.dict("os.environ", {"TTD_WHEEL_INVENTORY_DB": str(db),
                                                "TTD_WHEEL_DISCOVERY_DB": str(pathlib.Path(td) / "none.db")}):
                pool = wheel._pool()
        by_title = {p["title"]: p for p in pool}
        self.assertEqual(by_title["甲"]["server_id"], "srv-b")   # 作品自带服务器优先
        self.assertEqual(by_title["甲"]["image_id"], "col-img")  # data 缺失用列值
        self.assertEqual(by_title["乙"]["server_id"], "first-srv")  # 缺失回退第一条

    def test_page_js_uses_actual_count_angle(self):
        js = (ROOT / "page.js").read_text()
        self.assertIn("360/list.length", js)
        self.assertIn("360/picks.length", js)
        self.assertNotIn("win*45", js)
        self.assertNotIn("i*45", js)


    def test_wheel_fills_mobile(self):
        css = (ROOT / "page.css").read_text()
        js = (ROOT / "page.js").read_text()
        self.assertIn("width:100vw", css)
        self.assertIn("width:20%", css)
        self.assertIn("translateY(-118%)", js)
        self.assertEqual(json.loads((ROOT / "plugin.json").read_text())["version"], "0.7.7")
        # 内容上移适配手机导航：不靠底部留白
        self.assertIn("min-height:0;padding:2px 0 10px", css)
        self.assertIn("width:min(94vw,calc(100dvh - 340px))", css)
        self.assertNotIn("126px", css)


if __name__ == "__main__":
    unittest.main()
