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
            for bad in ("null", "[]", "42"):
                conn.execute("INSERT INTO inventory_works VALUES (?,?,?,?,?,?)",
                             ("坏缓存" + bad, "movie", "2023", "2026-01-01", bad, "img"))
            conn.commit()
            conn.close()
            with mock.patch.dict("os.environ", {"TTD_WHEEL_INVENTORY_DB": str(db),
                                                "TTD_WHEEL_DISCOVERY_DB": str(pathlib.Path(td) / "none.db")}):
                pool = wheel._pool()
        by_title = {p["title"]: p for p in pool}
        self.assertIn("坏缓存null", by_title)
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
        version = json.loads((ROOT / "plugin.json").read_text())["version"]
        self.assertEqual((ROOT / "README.md").read_text().splitlines()[0], f"# 随机选片转盘 v{version}")
        # 内容上移适配手机导航：不靠底部留白
        self.assertIn("min-height:0;padding:2px 0 10px", css)
        self.assertIn("width:min(94vw,calc(100dvh - 340px))", css)
        self.assertNotIn("126px", css)
        # v0.7.9 背景铺满全屏：固定深色层铺到导航下方，内容尺寸不变、不隐藏导航
        self.assertIn(".tw-scope{isolation:isolate;background:transparent", css)
        self.assertIn(".tw-scope::before{content:\"\";position:fixed;inset:0;z-index:-1", css)
        self.assertIn(".tw-scope::after{content:\"\";position:fixed;inset:0;z-index:-1", css)
        self.assertIn(":host{background:#07031a}", css)
        self.assertIn("env(safe-area-inset-bottom,0px)", css)
        # 霓虹彩带保留：彩虹标题/灯泡/彩带烟花/风车朝外不丢
        for keep in ("tw-blink", "tw-confetti", "tw-fire", "drop-shadow(0 0 12px #ec489966)"):
            self.assertIn(keep, css)
        self.assertIn("rotate('+a+'deg) translateY(-118%)", js)


    def test_no_token_config_residue(self):
        # 只读不转存、无需令牌：manifest 只有运行动作，前后端无令牌配置/状态残留
        manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertEqual([i["name"] for i in manifest["inputs"]], ["action"])
        for name in ("plugin.json", "plugin.py", "page.js", "page.html"):
            text = (ROOT / name).read_text().lower()
            for bad in ("openapi", "api_key", "apikey", "access_token", "auth_token"):
                self.assertNotIn(bad, text, "%s 残留 %s" % (name, bad))
        js = (ROOT / "page.js").read_text()
        self.assertIn("histOpen:histOpen", js)  # 状态只存偏好/历史，不存令牌
        # 未获用户答复前不擅自隐藏底部导航：页面 CSS 不含导航隐藏规则
        css = (ROOT / "page.css").read_text()
        for bad in ("bottom-nav", "tab-bar", "tabbar"):
            self.assertNotIn(bad, css)

    def test_source_label_dynamic_actual_pool_size(self):
        pool = [item("片%d" % i, str(i)) for i in range(3)]
        with mock.patch.object(wheel, "_pool", lambda: pool):
            out = wheel.handle_page_action("pool", {"exclude": []}, None)
        self.assertEqual(out["pool_size"], 3)       # 实际片池数，不是写死的上限
        self.assertEqual(out["pool_limit"], 50)
        self.assertEqual(out["pick_count"], 3)
        self.assertEqual(out["source_label"], "最近入库")
        # 排除后片池数仍报排除前实际数，文案不缩水造假
        with mock.patch.object(wheel, "_pool", lambda: pool):
            out = wheel.handle_page_action("pool", {"exclude": [{"key": "movie:0"}]}, None)
        self.assertEqual(out["pool_size"], 3)
        with mock.patch.object(wheel, "_pool", lambda: []):
            out = wheel.handle_page_action("pool", {}, None)
        self.assertEqual((out["pool_size"], out["pick_count"]), (0, 0))
        js = (ROOT / "page.js").read_text()
        self.assertIn("data.pool_size", js)
        self.assertIn("data.source_label", js)
        self.assertNotIn("最近入库 50 部", js)      # 页头不写死来源部数
        self.assertNotIn("抽 '+(skeleton?8", js)    # 骨架屏不假报抽 8 部

    def test_settings_at_bottom_and_history_state_preserved(self):
        js = (ROOT / "page.js").read_text()
        # 一次偏好（音效/排除）在历史之后、页面最下面；主操作区只剩换一批
        self.assertLess(js.index('id="tw-hist"'), js.index('class="tw-settings"'))
        self.assertLess(js.index('data-tw="reload"'), js.index('data-tw="sound"'))
        self.assertIn(".tw-settings", (ROOT / "page.css").read_text())
        # 历史展开状态：持久化 + 首次渲染前恢复，刷新不闪折叠
        self.assertIn("histOpen=s.histOpen!==false", js)
        self.assertIn("histOpen:histOpen", js)
        self.assertIn('data-tw="histtoggle"', js)
        self.assertLess(js.index("histOpen=s.histOpen"), js.index("\n load();"))
        # 文案一句重点：manifest 描述/提示均为单句
        manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertTrue(manifest["description"].endswith("。"))
        self.assertEqual(manifest["description"].count("。"), 1)
        alert = manifest["ui"]["components"][0]["text"]
        self.assertEqual(alert.count("。"), 1)

    def test_tmdb_button_not_dead_blank_link(self):
        js = (ROOT / "page.js").read_text()
        css = (ROOT / "page.css").read_text()
        # sandbox=allow-scripts 无 allow-popups，target=_blank 点了没反应：改按钮+复制兜底
        self.assertNotIn('target="_blank"', js)
        self.assertIn('data-tw="tmdb"', js)
        self.assertIn("openTmdb", js)
        self.assertIn("copyText", js)
        self.assertIn("已复制链接", js)
        # 短胶囊：不吃 .tw-btn 的 flex 长条
        self.assertIn(".tw-detail .tw-links .tw-tmdb{flex:none;width:auto", css)


if __name__ == "__main__":
    unittest.main()
