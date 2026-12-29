"""守门插件 G1-G5 回归测试（模拟 115/本体接口，断言移动/删除调用次数与目标 ID）。

运行：python3 -m unittest discover -s ttd-share-gate/tests -v
不连接真实 TTD/115/Emby。
"""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from urllib.parse import urlparse, parse_qs

PLUGIN_PATH = Path(__file__).resolve().parent.parent / "plugin.py"
spec = importlib.util.spec_from_file_location("share_gate", PLUGIN_PATH)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def dir_item(name, cid):
    return {"n": name, "cid": str(cid), "t": "1700000000"}


def file_item(name, fid, size=100):
    return {"n": name, "fid": str(fid), "s": size, "t": "1700000000"}


class FakeCtx(plugin.Ctx):
    """用内存目录树模拟 115；tree: {cid: [item,...]}，fail: {cid: 响应dict或异常}。"""

    # 类级注入（run() 内部构造 Ctx 时取用）
    tree = {}
    fail = {}
    recognize = {}
    details = {}
    staging_name = "影视媒体库"
    moves = []
    deletes = []
    triggers = []
    detail_calls = []
    list_hooks = {}   # cid -> callable(call_count_for_cid, fake) 在返回前执行
    raw_pages = None  # 自定义分页响应 callable(cid, offset) -> dict
    trigger_result = {"message": "ok"}  # 本体分享扫描响应 dict 或异常
    move_exc = None
    delete_exc = None

    def __init__(self, params, context):
        self.p = params or {}
        self.data_dir = Path(context["data_dir"])
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token = "test-token"
        self.cookie = "x"
        self._list_counts = {}

    def api(self, method, path, body=None, timeout=60):
        if path.startswith("/api/directory-selector/resolve"):
            return {"item": {"name": FakeCtx.staging_name}}
        if path.startswith("/api/directory-selector/list"):
            return {"items": []}
        if path.startswith("/api/manual-strm-groups"):
            return {"groups": []}
        if path.startswith("/api/115-self-share-strm/run"):
            FakeCtx.triggers.append(path)
            if isinstance(FakeCtx.trigger_result, Exception):
                raise FakeCtx.trigger_result
            return dict(FakeCtx.trigger_result)
        if path.startswith("/api/ai-media-parser/recognize"):
            fn = (body or {}).get("filename", "")
            r = FakeCtx.recognize.get(fn) or FakeCtx.recognize.get("*") or {}
            return dict(r)
        if path.startswith("/api/media/details/tmdb/"):
            kind, tid = path.split("/")[-2:]
            FakeCtx.detail_calls.append((kind, tid))
            d = FakeCtx.details.get((kind, tid))
            if isinstance(d, Exception):
                raise d
            return {"data": dict(d) if d else {}}
        raise AssertionError("未模拟的本体接口: " + path)

    def api115(self, method, url, data=None):
        parsed = urlparse(url)
        if method == "GET" and parsed.path == "/files":
            q = parse_qs(parsed.query)
            cid = q["cid"][0]
            offset = int(q["offset"][0])
            self._list_counts[cid] = self._list_counts.get(cid, 0) + 1
            hook = FakeCtx.list_hooks.get(cid)
            if hook:
                hook(self._list_counts[cid], self)
            if FakeCtx.raw_pages is not None:
                return FakeCtx.raw_pages(cid, offset)
            if cid in FakeCtx.fail:
                r = FakeCtx.fail[cid]
                if isinstance(r, Exception):
                    raise r
                return r
            items = FakeCtx.tree.get(cid, [])
            page = items[offset:offset + 1000]
            return {"state": True, "count": len(items), "data": [dict(x) for x in page]}
        if method == "POST" and parsed.path == "/files/move":
            FakeCtx.moves.append(dict(data))
            if FakeCtx.move_exc is not None:
                raise FakeCtx.move_exc
            return {"state": True}
        if method == "POST" and parsed.path == "/rb/delete":
            FakeCtx.deletes.append(dict(data))
            if FakeCtx.delete_exc is not None:
                raise FakeCtx.delete_exc
            return {"state": True}
        raise AssertionError("未模拟的115接口: %s %s" % (method, url))


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "data"
        self.data_dir.mkdir()
        self.local_root = Path(self.tmp.name) / "strm"
        self.local_root.mkdir()
        FakeCtx.tree = {"100": [], "200": []}
        FakeCtx.fail = {}
        FakeCtx.recognize = {}
        FakeCtx.details = {}
        FakeCtx.staging_name = "影视媒体库"
        FakeCtx.moves = []
        FakeCtx.deletes = []
        FakeCtx.triggers = []
        FakeCtx.detail_calls = []
        FakeCtx.list_hooks = {}
        FakeCtx.raw_pages = None
        FakeCtx.trigger_result = {"message": "ok"}
        FakeCtx.move_exc = None
        FakeCtx.delete_exc = None
        plugin._TMDB_CACHE.clear()
        self._orig_ctx = plugin.Ctx
        plugin.Ctx = FakeCtx
        self._orig_tmdb = plugin.tmdb_tv_seasons
        plugin.tmdb_tv_seasons = lambda tid: None

    def tearDown(self):
        plugin.Ctx = self._orig_ctx
        plugin.tmdb_tv_seasons = self._orig_tmdb
        self.tmp.cleanup()

    def params(self, **kw):
        p = {"action": "check", "token": "t", "staging_folder_id": "100",
             "target_folder_id": "200", "enabled": True,
             "check_completeness": True, "cleanup_enabled": True,
             "cleanup_delay_minutes": 10, "dry_run": False,
             "local_strm_root": str(self.local_root)}
        p.update(kw)
        return p

    def run_gate(self, **kw):
        return plugin.run(self.params(**kw), {"data_dir": str(self.data_dir)})

    def seed_ledger(self, led):
        base = {"records": [], "released": {}, "last_check": 0, "last_trigger": 0,
                "no_video_state": {}, "cleaned_local": {}, "cleaned_115": {},
                "judge_cache": {}}
        base.update(led)
        (self.data_dir / "ledger.json").write_text(
            json.dumps(base, ensure_ascii=False), encoding="utf-8")
        return base

    def ledger(self):
        return json.loads((self.data_dir / "ledger.json").read_text(encoding="utf-8"))

    def tv_item(self, cid="101", name="某剧 (2024) {tmdb-11}", eps=(1, 2), season=1):
        FakeCtx.tree["100"].append(dir_item(name, cid))
        FakeCtx.tree[cid] = [file_item("Show.S%02dE%02d.mkv" % (season, e),
                                       "%s%d" % (cid, e)) for e in eps]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Returning Series", "number_of_episodes": 12,
            "number_of_seasons": 2,
            "seasons": [{"season_number": 1, "episode_count": 2},
                        {"season_number": 2, "episode_count": 10}],
            "next_episode_to_air": {"season_number": 2, "episode_number": 1}}


class TestG1ListValidation(GateTest):
    def ctx(self):
        return FakeCtx(self.params(), {"data_dir": str(self.data_dir)})

    def test_state_false_without_error_raises(self):
        FakeCtx.fail = {"101": {"state": False, "message": "临时失败"}}
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_missing_state_raises(self):
        FakeCtx.fail = {"101": {"data": []}}
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_data_not_list_raises(self):
        FakeCtx.fail = {"101": {"state": True, "data": {"x": 1}}}
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_item_without_id_raises(self):
        FakeCtx.fail = {"101": {"state": True, "count": 1, "data": [{"n": "x.mkv"}]}}
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_pagination_second_page_failure_raises(self):
        def pages(cid, offset):
            if offset == 0:
                return {"state": True, "count": 1500,
                        "data": [file_item("f%d.mkv" % i, 10000 + i) for i in range(1000)]}
            return {"state": False, "message": "分页失败"}
        FakeCtx.raw_pages = pages
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_pagination_short_of_count_raises(self):
        def pages(cid, offset):
            if offset == 0:
                return {"state": True, "count": 1500,
                        "data": [file_item("f%d.mkv" % i, 10000 + i) for i in range(1000)]}
            return {"state": True, "count": 1500,
                    "data": [file_item("g%d.mkv" % i, 20000 + i) for i in range(400)]}
        FakeCtx.raw_pages = pages
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_timeout_raises(self):
        FakeCtx.fail = {"101": TimeoutError("timed out")}
        with self.assertRaises(Exception):
            self.ctx().list115("101")

    def test_item_read_failure_no_move_no_delete_and_resets_timer(self):
        name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["100"] = [dir_item(name, "101")]
        FakeCtx.fail = {"101": {"state": False, "message": "临时失败"}}
        fp = plugin.content_fingerprint(name, [])
        self.seed_ledger({"no_video_state": {
            "101": {"name": name, "fp": fp, "since": int(time.time()) - 3600}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertNotIn("101", self.ledger().get("no_video_state", {}))

    def test_target_read_failure_stops_round(self):
        self.tv_item()
        FakeCtx.fail = {"200": {"state": False, "message": "中转读失败"}}
        # 已放行片目的本地清理也不应发生
        name = "旧片 {tmdb-99}"
        d = self.local_root / name
        d.mkdir()
        (d / "a.strm").write_text("http://x/play115/1", encoding="utf-8")
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertTrue((d / "a.strm").exists())

    def test_delete_recheck_content_changed_no_delete(self):
        name = "空片 {tmdb-12}"
        FakeCtx.tree["100"] = [dir_item(name, "101")]
        FakeCtx.tree["101"] = []
        fp = plugin.content_fingerprint(name, [])
        self.seed_ledger({"no_video_state": {
            "101": {"name": name, "fp": fp, "since": int(time.time()) - 3600}}})
        # 判定 walk 列101(1)、删除前复查 walk 列101(2) 时冒出视频
        # （G7 后收集阶段不下钻 tmdb 片目，比旧版少列一次）
        def hook(count, fake):
            if count >= 2:
                FakeCtx.tree["101"] = [file_item("new.mkv", "555")]
        FakeCtx.list_hooks = {"101": hook}
        self.run_gate()
        self.assertEqual(FakeCtx.deletes, [])
        self.assertNotIn("101", self.ledger().get("no_video_state", {}))

    def test_true_empty_after_delay_deletes_exact_id(self):
        name = "空片 {tmdb-12}"
        FakeCtx.tree["100"] = [dir_item(name, "101")]
        FakeCtx.tree["101"] = []
        fp = plugin.content_fingerprint(name, [])
        self.seed_ledger({"no_video_state": {
            "101": {"name": name, "fp": fp, "since": int(time.time()) - 3600}}})
        self.run_gate()
        self.assertEqual(len(FakeCtx.deletes), 1)
        self.assertEqual(FakeCtx.deletes[0]["fid[]"], "101")
        self.assertEqual(FakeCtx.deletes[0]["pid"], "100")


class TestG2MixedRoot(GateTest):
    def test_mixed_root_moves_files_not_root(self):
        FakeCtx.tree["100"] = [file_item("MovieA.mkv", "301"),
                               file_item("MovieB.mkv", "302"),
                               file_item("memo.docx", "303")]
        FakeCtx.recognize = {
            "MovieA.mkv": {"recognized": True, "tmdb_id": "1", "media_type": "MOVIE",
                           "standard_title": "甲"},
            "MovieB.mkv": {"recognized": True, "tmdb_id": "2", "media_type": "MOVIE",
                           "standard_title": "乙"}}
        self.run_gate()
        moved_ids = sorted(m["fid[]"] for m in FakeCtx.moves)
        self.assertEqual(moved_ids, ["301", "302"])
        self.assertNotIn("100", moved_ids)
        self.assertEqual(FakeCtx.deletes, [])

    def test_root_tmdb_not_moved_without_single_item_option(self):
        FakeCtx.staging_name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["100"] = [file_item("Show.S01E01.mkv", "401"),
                               file_item("Show.S01E02.mkv", "402")]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Returning Series", "number_of_episodes": 2,
            "number_of_seasons": 1,
            "seasons": [{"season_number": 1, "episode_count": 2}],
            "next_episode_to_air": None}
        FakeCtx.recognize = {"*": {"recognized": True, "tmdb_id": "11",
                                   "media_type": "TV", "standard_title": "某剧"}}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_single_item_option_moves_root(self):
        FakeCtx.staging_name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["100"] = [file_item("Show.S01E01.mkv", "401"),
                               file_item("Show.S01E02.mkv", "402")]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Returning Series", "number_of_episodes": 2,
            "number_of_seasons": 1,
            "seasons": [{"season_number": 1, "episode_count": 2}],
            "next_episode_to_air": None}
        self.run_gate(single_item_mode=True)
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["100"])

    def test_target_inside_staging_rejected(self):
        self.tv_item()
        FakeCtx.tree["100"].append(dir_item("中转", "200"))
        FakeCtx.tree["200"] = []
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertEqual(FakeCtx.triggers, [])

    def test_staging_inside_target_rejected(self):
        FakeCtx.tree["200"] = [dir_item("上层", "150")]
        FakeCtx.tree["150"] = [dir_item("影视媒体库", "100")]
        self.tv_item()
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])
        self.assertEqual(FakeCtx.triggers, [])

    def test_staging_equals_target_rejected(self):
        with self.assertRaises(Exception):
            self.run_gate(target_folder_id="100")
        self.assertEqual(FakeCtx.moves, [])

    def test_category_layer_not_moved_item_moved(self):
        FakeCtx.tree["100"] = [dir_item("剧集", "110")]
        FakeCtx.tree["110"] = [dir_item("某剧 (2024) {tmdb-11}", "101")]
        FakeCtx.tree["101"] = [file_item("Show.S01E01.mkv", "1011"),
                               file_item("Show.S01E02.mkv", "1012")]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Returning Series", "number_of_episodes": 12,
            "number_of_seasons": 2,
            "seasons": [{"season_number": 1, "episode_count": 2},
                        {"season_number": 2, "episode_count": 10}],
            "next_episode_to_air": {"season_number": 2, "episode_number": 1}}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])


class TestG3LocalCleanup(GateTest):
    def make_dir(self, name, files):
        d = self.local_root / name
        d.mkdir(parents=True)
        for fn, content in files.items():
            p = d / fn
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return d

    def test_no_strm_real_video_and_doc_kept(self):
        d = self.make_dir("某片 {tmdb-5}", {"raw.mkv": "v", "memo.docx": "d"})
        desc = plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertTrue((d / "raw.mkv").exists())
        self.assertTrue((d / "memo.docx").exists())
        self.assertNotIn("已删", desc or "")

    def test_ordinary_strm_whitelist_deleted(self):
        d = self.make_dir("某片 {tmdb-5}", {
            "a.strm": "http://x/play115/1", "a.srt": "s",
            "poster.jpg": "j", "movie.nfo": "n", "mediainfo.json": "{}"})
        desc = plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertIn("已删", desc)
        self.assertFalse(d.exists())

    def test_share_strm_mixed_kept(self):
        d = self.make_dir("某片 {tmdb-5}", {
            "a.strm": "http://x/play115/1", "b.strm": "http://x/play115share/2"})
        plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertTrue((d / "a.strm").exists())
        self.assertTrue((d / "b.strm").exists())

    def test_unknown_file_kept(self):
        d = self.make_dir("某片 {tmdb-5}", {
            "a.strm": "http://x/play115/1", "notes.txt": "t"})
        plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertTrue((d / "a.strm").exists())
        self.assertTrue((d / "notes.txt").exists())

    def test_unconfirmed_strm_kept(self):
        d = self.make_dir("某片 {tmdb-5}", {"a.strm": "http://other/1"})
        plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertTrue((d / "a.strm").exists())

    def test_symlink_kept(self):
        d = self.make_dir("某片 {tmdb-5}", {"a.strm": "http://x/play115/1"})
        outside = Path(self.tmp.name) / "outside.txt"
        outside.write_text("o", encoding="utf-8")
        os.symlink(outside, d / "link.srt")
        plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertTrue((d / "a.strm").exists())
        self.assertTrue(outside.exists())

    def test_library_root_never_deleted(self):
        (self.local_root / "a.strm").write_text("http://x/play115/1", encoding="utf-8")
        plugin.clean_local([self.local_root], self.local_root.name, False)
        self.assertTrue((self.local_root / "a.strm").exists())

    def test_outside_root_index_hit_refused(self):
        outside = Path(self.tmp.name) / "elsewhere" / "某片 {tmdb-5}"
        outside.mkdir(parents=True)
        (outside / "a.strm").write_text("http://x/play115/1", encoding="utf-8")
        index = {"tag": {"{tmdb-5}": [outside]}, "name": {}}
        plugin.clean_local([self.local_root], "某片 {tmdb-5}", False, index)
        self.assertTrue((outside / "a.strm").exists())

    def test_multi_dir_ambiguity_kept(self):
        d1 = self.make_dir("甲 {tmdb-5}", {"a.strm": "http://x/play115/1"})
        sub = self.local_root / "分类"
        sub.mkdir()
        d2 = sub / "乙 {tmdb-5}"
        d2.mkdir()
        (d2 / "a.strm").write_text("http://x/play115/1", encoding="utf-8")
        plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        self.assertTrue((d1 / "a.strm").exists())
        self.assertTrue((d2 / "a.strm").exists())

    def test_reingested_same_tmdb_not_cleaned(self):
        # 已放行旧项目同 tmdb 重新入库且仍在监控（未集齐留监控）：本地目录不删
        self.tv_item(eps=(1,))
        name = "某剧 (2024) {tmdb-11}"
        d = self.make_dir(name, {"a.strm": "http://x/play115/1"})
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertTrue((d / "a.strm").exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))

    def test_mediainfo_shell_sweep_and_protection(self):
        name = "某片 {tmdb-5}"
        d = self.make_dir(name, {"mediainfo.json": "{}"})
        led = {"released": {"1": {"name": name}}, "cleaned_115": {}}
        n, _ = plugin.sweep_local_shells([self.local_root], led, {name}, {"5"}, False)
        self.assertEqual(n, 0)
        self.assertTrue(d.exists())
        n, _ = plugin.sweep_local_shells([self.local_root], led, set(), set(), False)
        self.assertEqual(n, 1)
        self.assertFalse(d.exists())


class TestG4Judge(GateTest):
    def judge(self, top, names, recognize=None, details=None, path_hint=""):
        FakeCtx.recognize = recognize or {}
        FakeCtx.details = details or {}
        FakeCtx.detail_calls = []
        ctx = FakeCtx(self.params(), {"data_dir": str(self.data_dir)})
        videos = [{"name": n, "path": n} for n in names]
        return plugin.judge(ctx, top, videos, path_hint=path_hint)

    def tv_rec(self):
        return {"*": {"recognized": True, "tmdb_id": "11", "media_type": "TV",
                      "standard_title": "某剧"}}

    def test_tv_unparseable_episode_stays(self):
        ok, detail, _ = self.judge("某剧", ["01.mkv"], self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 1, "number_of_seasons": 1,
                            "seasons": [{"season_number": 1, "episode_count": 1}]}})
        self.assertFalse(ok)

    def test_total_equal_but_season_mismatch_stays(self):
        names = ["Show.S01E01.mkv", "Show.S01E02.mkv", "Show.S01E03.mkv",
                 "Show.S02E01.mkv"]
        ok, _, _ = self.judge("某剧", names, self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 4, "number_of_seasons": 2,
                            "seasons": [{"season_number": 1, "episode_count": 2},
                                        {"season_number": 2, "episode_count": 2}]}})
        self.assertFalse(ok)

    def test_single_complete_season_releases(self):
        ok, _, _ = self.judge("某剧", ["Show.S01E01.mkv", "Show.S01E02.mkv"],
            self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Returning Series",
                            "number_of_episodes": 12, "number_of_seasons": 2,
                            "seasons": [{"season_number": 1, "episode_count": 2},
                                        {"season_number": 2, "episode_count": 10}],
                            "next_episode_to_air": {"season_number": 2,
                                                    "episode_number": 1}}})
        self.assertTrue(ok)

    def test_next_episode_in_same_season_stays(self):
        ok, _, _ = self.judge("某剧", ["Show.S01E01.mkv", "Show.S01E02.mkv"],
            self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Returning Series",
                            "number_of_episodes": 3, "number_of_seasons": 1,
                            "seasons": [{"season_number": 1, "episode_count": 2}],
                            "next_episode_to_air": {"season_number": 1,
                                                    "episode_number": 3}}})
        self.assertFalse(ok)

    def test_no_season_metadata_stays(self):
        ok, _, _ = self.judge("某剧", ["Show.S01E01.mkv", "Show.S01E02.mkv"],
            self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 2, "number_of_seasons": 1}})
        self.assertFalse(ok)

    def test_unknown_season_multi_season_stays_single_season_releases(self):
        names = ["第1集.mkv", "第2集.mkv"]
        ok, _, _ = self.judge("某剧", names, self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 4, "number_of_seasons": 2,
                            "seasons": [{"season_number": 1, "episode_count": 2},
                                        {"season_number": 2, "episode_count": 2}]}})
        self.assertFalse(ok)
        ok, _, _ = self.judge("某剧", names, self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 2, "number_of_seasons": 1,
                            "seasons": [{"season_number": 1, "episode_count": 2}]}})
        self.assertTrue(ok)

    def test_specials_only_stays_specials_plus_complete_releases(self):
        det = {("tv", "11"): {"name": "某剧", "status": "Returning Series",
                              "number_of_episodes": 12, "number_of_seasons": 2,
                              "seasons": [{"season_number": 0, "episode_count": 3},
                                          {"season_number": 1, "episode_count": 2},
                                          {"season_number": 2, "episode_count": 10}],
                              "next_episode_to_air": {"season_number": 2,
                                                      "episode_number": 1}}}
        ok, _, _ = self.judge("某剧", ["Show.S00E01.mkv"], self.tv_rec(), det)
        self.assertFalse(ok)
        ok, _, _ = self.judge("某剧",
                              ["Show.S00E01.mkv", "Show.S01E01.mkv", "Show.S01E02.mkv"],
                              self.tv_rec(), det)
        self.assertTrue(ok)

    def test_movie_explicit_releases_unknown_type_stays(self):
        ok, _, _ = self.judge("某片", ["Movie.mkv"],
            {"*": {"recognized": True, "tmdb_id": "3", "media_type": "MOVIE",
                   "standard_title": "某片"}})
        self.assertTrue(ok)
        ok, _, _ = self.judge("某片", ["Movie.mkv"],
            {"*": {"recognized": True, "tmdb_id": "3", "media_type": "",
                   "standard_title": "某片"}})
        self.assertFalse(ok)

    def test_movie_type_with_episode_markers_stays(self):
        ok, _, _ = self.judge("某片", ["Show.S01E01.mkv"],
            {"*": {"recognized": True, "tmdb_id": "3", "media_type": "MOVIE",
                   "standard_title": "某片"}})
        self.assertFalse(ok)

    def test_folder_tmdb_movie_tv_404_releases(self):
        # 沙丘2：movie 查到、tv 同编号 404，404 不挡电影放行
        err404 = urllib.error.HTTPError("u", 404, "Not Found", None, None)
        ok, detail, info = self.judge(
            "沙丘2 (2024) {tmdb-693134}", ["Dune.Part.Two.2024.mkv"], {},
            {("tv", "693134"): err404,
             ("movie", "693134"): {"title": "沙丘2"}})
        self.assertTrue(ok, detail)
        self.assertEqual(info.get("type"), "电影")

    def test_folder_tmdb_movie_tv_wrapped_502_404_releases(self):
        # 本体把上游 TMDB 404 包成 502，错误体带 404 Client Error
        import io
        body = io.BytesIO(b'{"code":"TMDB_REQUEST_FAILED","error":'
                          b'"TMDB 404 Client Error: Not Found for url: x"}')
        err = urllib.error.HTTPError("u", 502, "BAD GATEWAY", None, body)
        ok, detail, info = self.judge(
            "沙丘2 (2024) {tmdb-693134}", ["Dune.Part.Two.2024.mkv"], {},
            {("tv", "693134"): err,
             ("movie", "693134"): {"title": "沙丘2"}})
        self.assertTrue(ok, detail)
        self.assertEqual(info.get("type"), "电影")
        self.assertNotIn("404 Client Error", detail)

    def test_folder_tmdb_movie_tv_500_stays_retry(self):
        err500 = urllib.error.HTTPError("u", 500, "Server Error", None, None)
        ok, detail, _ = self.judge(
            "某片 (2024) {tmdb-693134}", ["Movie.mkv"], {},
            {("tv", "693134"): err500,
             ("movie", "693134"): {"title": "某片"}})
        self.assertFalse(ok)
        self.assertIn("下一轮重试", detail)

    def test_folder_tmdb_both_404_falls_back_recognize(self):
        err404 = urllib.error.HTTPError("u", 404, "Not Found", None, None)
        ok, detail, _ = self.judge(
            "某片 (2024) {tmdb-999999}", ["Movie.mkv"],
            {"*": {"recognized": True, "tmdb_id": "3", "media_type": "MOVIE",
                   "standard_title": "某片"}},
            {("tv", "999999"): err404, ("movie", "999999"): err404})
        self.assertTrue(ok, detail)

    def test_folder_tmdb_season_eps_tv_404_stays_review(self):
        err404 = urllib.error.HTTPError("u", 404, "Not Found", None, None)
        ok, detail, _ = self.judge(
            "某剧 (2024) {tmdb-693134}", ["Show.S01E01.mkv"], {},
            {("tv", "693134"): err404})
        self.assertFalse(ok)
        self.assertIn("查不到剧集详情", detail)

    def test_movie_dir_only_queries_movie(self):
        # 电影目录只查 movie：同编号 tv 也存在不挡、不双查（盗梦空间类）
        ok, detail, info = self.judge(
            "盗梦空间 (2010) {tmdb-27205}", ["Inception.2010.mkv"], {},
            {("tv", "27205"): {"name": "同编号剧"},
             ("movie", "27205"): {"title": "盗梦空间"}},
            path_hint="电影/欧美电影/盗梦空间 (2010) {tmdb-27205}")
        self.assertTrue(ok, detail)
        self.assertEqual(info.get("type"), "电影")
        self.assertEqual(FakeCtx.detail_calls, [("movie", "27205")])

    def test_tv_dir_only_queries_tv(self):
        ok, detail, _ = self.judge(
            "某剧 (2024) {tmdb-11}", ["Show.S01E01.mkv", "Show.S01E02.mkv"], {},
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 2, "number_of_seasons": 1,
                            "seasons": [{"season_number": 1, "episode_count": 2}]},
             ("movie", "11"): {"title": "同编号电影"}},
            path_hint="剧集/国产剧/某剧 (2024) {tmdb-11}")
        self.assertTrue(ok, detail)
        self.assertEqual(FakeCtx.detail_calls, [("tv", "11")])

    def test_anime_dir_tv_no_eps_only_queries_tv(self):
        ok, detail, _ = self.judge(
            "某番 (2024) {tmdb-11}", ["01.mkv"], {},
            {("tv", "11"): {"name": "某番", "status": "Ended",
                            "number_of_episodes": 1, "number_of_seasons": 1,
                            "seasons": [{"season_number": 1, "episode_count": 1}]}},
            path_hint="动漫/国产动漫/某番 (2024) {tmdb-11}")
        self.assertFalse(ok)  # 无季集标记留复核，但只查 tv
        self.assertEqual(FakeCtx.detail_calls, [("tv", "11")])

    def test_movie_dir_movie_404_stays_no_tv_query(self):
        err404 = urllib.error.HTTPError("u", 404, "Not Found", None, None)
        ok, detail, _ = self.judge(
            "某片 (2024) {tmdb-999999}", ["Movie.mkv"], {},
            {("movie", "999999"): err404,
             ("tv", "999999"): {"name": "同编号剧"}},
            path_hint="电影/国产电影/某片 (2024) {tmdb-999999}")
        self.assertFalse(ok)
        self.assertIn("查不到电影详情", detail)
        self.assertEqual(FakeCtx.detail_calls, [("movie", "999999")])

    def test_unknown_dir_still_double_queries(self):
        ok, detail, _ = self.judge(
            "某片 (2024) {tmdb-27205}", ["Movie.mkv"], {},
            {("tv", "27205"): {"name": "同编号剧"},
             ("movie", "27205"): {"title": "某片"}},
            path_hint="收藏/某片 (2024) {tmdb-27205}")
        self.assertFalse(ok)  # 类型不明双查、两边都有留复核
        self.assertEqual(sorted(FakeCtx.detail_calls),
                         [("movie", "27205"), ("tv", "27205")])

    def test_missing_episode_number_stays(self):
        ok, _, _ = self.judge("某剧", ["Show.S01E01.mkv", "Show.S01E03.mkv"],
            self.tv_rec(),
            {("tv", "11"): {"name": "某剧", "status": "Ended",
                            "number_of_episodes": 3, "number_of_seasons": 1,
                            "seasons": [{"season_number": 1, "episode_count": 3}]}})
        self.assertFalse(ok)


class TestG5DryIsolationAndRecheck(GateTest):
    def test_dry_does_not_pollute_formal_state_then_deleted_episode_blocked(self):
        self.tv_item()
        self.seed_ledger({"last_check": 12345})
        self.run_gate(dry_run=True)
        self.assertEqual(FakeCtx.moves, [])
        led = self.ledger()
        self.assertEqual(led.get("last_check"), 12345)
        ok_cache = [c for c in led.get("judge_cache", {}).values()
                    if c.get("result") == "ok"]
        self.assertEqual(ok_cache, [])
        # 演练后删掉第2集，正式运行必须重新判定并拦截
        FakeCtx.tree["101"] = FakeCtx.tree["101"][:1]
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_dry_cleanup_timer_not_advanced(self):
        name = "空片 {tmdb-12}"
        FakeCtx.tree["100"] = [dir_item(name, "101")]
        FakeCtx.tree["101"] = []
        self.run_gate(dry_run=True)
        self.assertNotIn("101", self.ledger().get("no_video_state", {}))
        self.run_gate()
        self.assertEqual(FakeCtx.deletes, [])  # 正式首次观察，不删

    def test_cached_ok_reverified_before_move(self):
        self.tv_item(eps=(1,))  # 实际只剩第1集
        unit = {"fid": "101", "name": "某剧 (2024) {tmdb-11}",
                "path": "某剧 (2024) {tmdb-11}", "parent_id": "100",
                "meta": plugin._item_meta(dir_item("某剧 (2024) {tmdb-11}", "101"))}
        self.seed_ledger({"judge_cache": {"101": {
            "name": unit["name"], "path": unit["path"],
            "fp": plugin.unit_fingerprint(unit), "result": "ok",
            "detail": "旧判定集齐", "video_count": 2,
            "info": {"title": "某剧", "tmdb_id": "11", "type": "剧集",
                     "eps": [[1, 1], [1, 2]]},
            "judged_at": int(time.time()), "logic_version": plugin.LOGIC_VERSION,
            "check_completeness": True, "cleanup_enabled": True}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertNotEqual(self.ledger()["judge_cache"]["101"]["result"], "ok")

    def test_expired_ok_cache_rejudged_and_released(self):
        self.tv_item()
        unit = {"fid": "101", "name": "某剧 (2024) {tmdb-11}",
                "path": "某剧 (2024) {tmdb-11}", "parent_id": "100",
                "meta": plugin._item_meta(dir_item("某剧 (2024) {tmdb-11}", "101"))}
        self.seed_ledger({"judge_cache": {"101": {
            "name": unit["name"], "path": unit["path"],
            "fp": plugin.unit_fingerprint(unit), "result": "ok",
            "detail": "旧判定", "video_count": 2,
            "info": {"title": "某剧", "tmdb_id": "11", "type": "剧集",
                     "eps": [[1, 1], [1, 2]]},
            "judged_at": int(time.time()) - 25 * 3600,
            "logic_version": plugin.LOGIC_VERSION,
            "check_completeness": True, "cleanup_enabled": True}}})
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
        self.assertTrue(FakeCtx.detail_calls)  # 过期后确实重新判定

    def test_duplicate_complete_second_copy_skips(self):
        # v0.3.12：已集齐不再重复生成，同轮第二份同片跳过（防重复分享违规）
        for cid in ("101", "102"):
            FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", cid))
            FakeCtx.tree[cid] = [file_item("Movie.mkv", cid + "1")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_release_batch_limit_20(self):
        for i in range(25):
            cid = str(1000 + i)
            FakeCtx.tree["100"].append(dir_item("片%d {tmdb-%d}" % (i, 100 + i), cid))
            FakeCtx.tree[cid] = [file_item("Movie.mkv", cid + "1")]
            FakeCtx.details[("movie", str(100 + i))] = {"title": "片%d" % i}
        self.run_gate()
        self.assertEqual(len(FakeCtx.moves), 20)




class TestExtraEdges(GateTest):
    def test_unknown_subdir_inside_item_no_move_no_delete(self):
        FakeCtx.tree["100"] = [dir_item("某剧", "101")]
        FakeCtx.tree["101"] = [dir_item("Season 1", "111"),
                               file_item("Show.S01E01.mkv", "1011")]
        FakeCtx.fail = {"111": {"state": False, "message": "子目录读失败"}}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_season_dirs_under_root_not_moved_without_single_item(self):
        FakeCtx.tree["100"] = [dir_item("Season 1", "111")]
        FakeCtx.tree["111"] = [file_item("Show.S01E01.mkv", "401"),
                               file_item("Show.S01E02.mkv", "402")]
        FakeCtx.recognize = {"*": {"recognized": True, "tmdb_id": "11",
                                   "media_type": "TV", "standard_title": "某剧"}}
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Ended", "number_of_episodes": 2,
            "number_of_seasons": 1,
            "seasons": [{"season_number": 1, "episode_count": 2}]}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_mixed_subfolder_two_movies_not_moved(self):
        FakeCtx.tree["100"] = [dir_item("合集", "101")]
        FakeCtx.tree["101"] = [file_item("MovieA.mkv", "301"),
                               file_item("MovieB.mkv", "302")]
        FakeCtx.recognize = {"*": {"recognized": True, "tmdb_id": "1",
                                   "media_type": "MOVIE", "standard_title": "甲"}}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_empty_root_no_delete(self):
        FakeCtx.tree["100"] = [file_item("memo.docx", "303")]
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_judge_batch_limit_60(self):
        for i in range(70):
            cid = str(1000 + i)
            FakeCtx.tree["100"].append(dir_item("片%d {tmdb-%d}" % (i, 100 + i), cid))
            FakeCtx.tree[cid] = [file_item("Movie.mkv", cid + "1")]
            FakeCtx.details[("movie", str(100 + i))] = {"title": "片%d" % i}
        self.run_gate()
        self.assertEqual(len(FakeCtx.moves), 20)
        # 判定60个、放行20个移出缓存，剩40个ok排队；未判10个无缓存
        self.assertEqual(len(self.ledger()["judge_cache"]), 40)

    def test_dry_released_not_written_to_formal(self):
        self.tv_item()
        self.run_gate(dry_run=True)
        led = self.ledger()
        self.assertEqual(led.get("released", {}), {})
        self.assertEqual(led.get("cleaned_local", {}), {})
        self.assertEqual(FakeCtx.moves, [])

    def test_check_completeness_off_releases_incomplete_tv_item(self):
        self.tv_item(eps=(1,))
        self.run_gate(check_completeness=False)
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_unreadable_strm_kept(self):
        d = self.local_root / "某片 {tmdb-5}"
        d.mkdir()
        (d / "a.strm").write_text("http://x/play115/1", encoding="utf-8")
        orig = Path.read_text
        def boom(self_path, *a, **kw):
            if self_path.name == "a.strm":
                raise PermissionError("denied")
            return orig(self_path, *a, **kw)
        Path.read_text = boom
        try:
            plugin.clean_local([self.local_root], "某片 {tmdb-5}", False)
        finally:
            Path.read_text = orig
        self.assertTrue((d / "a.strm").exists())


if __name__ == "__main__":
    unittest.main()
