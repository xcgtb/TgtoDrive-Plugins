"""STRM 增量同步 S1-S3 回归测试（模拟本体接口，断言调用次数与请求体）。

运行：python3 -m unittest discover -s strm-incremental-sync/tests -v
不连接真实 TTD。
"""
import importlib.util
import json
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path
from urllib.parse import urlparse, parse_qs

PLUGIN_PATH = Path(__file__).resolve().parent.parent / "plugin.py"
spec = importlib.util.spec_from_file_location("strm_incremental", PLUGIN_PATH)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class MergeWindowTests(unittest.TestCase):
    def test_last_rerun_and_summary_do_not_accept_requests(self):
        replies = []
        combine = plugin._combine_rounds

        def simulate(params, context, *args, **kwargs):
            replies.append(plugin.run(params, context)["success"])
            return {"success": True, "message": "ok", "结果": [
                {"组ID": 1, "目录": "A", "状态": "已触发", "结果": "成功"}]}

        def summary(*args):
            replies.append(plugin.run({}, {})["success"])
            return combine(*args)

        with mock.patch.object(plugin, "_run_once", simulate), \
                mock.patch.object(plugin, "_combine_rounds", summary):
            plugin.run({}, {})
        self.assertEqual(replies, [True, True, False, False])
        self.assertFalse(plugin._run_registry)


class FakeResp:
    def __init__(self, status, data=None, text=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else json.dumps(data or {}, ensure_ascii=False)

    def json(self):
        if self._data is None:
            raise ValueError("not json")
        return self._data


class FakeRequests:
    """handler(method, path, body) -> FakeResp 或抛异常。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []  # (method, path, body)

    def get(self, url, headers=None, timeout=None, allow_redirects=None):
        path = urlparse(url).path + ("?" + urlparse(url).query if urlparse(url).query else "")
        self.calls.append(("GET", path, None, timeout))
        return self.handler("GET", path, None)

    def post(self, url, headers=None, json=None, timeout=None, allow_redirects=None):
        path = urlparse(url).path
        self.calls.append(("POST", path, json, timeout))
        return self.handler("POST", path, json)

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]


def groups_resp(names=("US", "AV合集", "FC2")):
    return FakeResp(200, {"success": True, "groups": [
        {"id": "g%d" % i, "folder_name": n, "folder_id": str(100 + i),
         "strm_dir": "/app/strm/115网盘"} for i, n in enumerate(names)],
        "tasks": {}})


class IncrementalTest(unittest.TestCase):
    def setUp(self):
        self._orig_requests = plugin.requests
        self._orig_sleep = getattr(plugin, "_sleep", None)
        self._orig_mono = getattr(plugin, "_monotonic", None)
        self.sleeps = []
        if hasattr(plugin, "_sleep"):
            plugin._sleep = lambda s: self.sleeps.append(s)

    def tearDown(self):
        plugin.requests = self._orig_requests
        if self._orig_sleep is not None:
            plugin._sleep = self._orig_sleep
        if self._orig_mono is not None:
            plugin._monotonic = self._orig_mono

    def run_plugin(self, handler, context=None, **kw):
        fake = FakeRequests(handler)
        plugin.requests = fake
        params = {"provider": "115", "only": "", "token": "t", "wait_seconds": 300}
        params.update(kw)
        return plugin.run(params, context or {}), fake


class TestS1BusinessValidation(IncrementalTest):
    def test_success_false_not_counted(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            return FakeResp(200, {"success": False, "message": "拒绝"})
        out, fake = self.run_plugin(h)
        self.assertFalse(out["success"])
        self.assertEqual(out["已触发组数"], 0)
        self.assertEqual(len(fake.posts()), 1)
        self.assertEqual(fake.posts()[0][2], {"provider": "115", "id": "g0"})

    def test_non_json_200_not_counted(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            return FakeResp(200, None, text="<html>ok</html>")
        out, _ = self.run_plugin(h)
        self.assertFalse(out["success"])
        self.assertEqual(out["已触发组数"], 0)

    def test_empty_dict_200_not_counted(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            return FakeResp(200, {})
        out, _ = self.run_plugin(h)
        self.assertEqual(out["已触发组数"], 0)

    def test_success_true_with_task_id_counted(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US", "CN"))
            return FakeResp(200, {"success": True, "message": "已触发",
                                  "task_id": "t-" + body["id"]})
        out, fake = self.run_plugin(h)
        self.assertTrue(out["success"])
        self.assertEqual(out["已触发组数"], 2)
        self.assertEqual([c[2]["id"] for c in fake.posts()], ["g0", "g1"])
        self.assertEqual(out["结果"][0]["task_id"], "t-g0")

    def test_groups_malformed_raises(self):
        def h(method, path, body):
            return FakeResp(200, {"success": True, "groups": "oops"})
        with self.assertRaises(Exception):
            self.run_plugin(h)

    def test_token_required(self):
        with self.assertRaises(Exception):
            plugin.run({"provider": "115", "token": ""}, {})


class TestS2GroupIsolation(IncrementalTest):
    def test_middle_group_timeout_others_continue(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US", "AV合集", "FC2"))
            if body["id"] == "g1":
                raise TimeoutError("timed out")
            return FakeResp(200, {"success": True, "message": "已触发",
                                  "task_id": "t-" + body["id"]})
        out, fake = self.run_plugin(h)
        self.assertEqual([c[2]["id"] for c in fake.posts()], ["g0", "g1", "g2"])
        self.assertEqual(out["总组数"], 3)
        self.assertEqual(out["已触发组数"], 2)
        self.assertFalse(out["success"])
        self.assertEqual(len(out["结果"]), 3)
        self.assertIn("未知", out["结果"][1]["结果"])

    def test_group_without_id_skipped_others_run(self):
        def h(method, path, body):
            if method == "GET":
                r = groups_resp(("US", "CN"))
                r._data["groups"][0].pop("id")
                return r
            return FakeResp(200, {"success": True, "task_id": "t1"})
        out, fake = self.run_plugin(h)
        self.assertEqual([c[2]["id"] for c in fake.posts()], ["g1"])
        self.assertEqual(out["已触发组数"], 1)
        self.assertEqual(len(out["结果"]), 2)


class TestS3BudgetAndMerge(IncrementalTest):
    def test_wait_seconds_clamped_and_page_range(self):
        # 设置页上限不得超过插件超时留余量
        field = [f for f in plugin._PAGE_FIELDS if f[0] == "wait_seconds"][0]
        self.assertLessEqual(field[3][1], 540)
        # 传入 86400 也被钳制：409 持续时总等待不超过上限
        now = [1000.0]
        plugin._monotonic = lambda: now[0]
        plugin._sleep = lambda s: (self.sleeps.append(s), now.__setitem__(0, now[0] + s))
        def h(method, path, body):
            if method == "GET":
                r = groups_resp(("US",))
                r._data["tasks"] = {"x": {"status": "running"}}
                return r
            return FakeResp(409, {"success": False, "message": "已有任务"})
        out, fake = self.run_plugin(h, wait_seconds=86400)
        self.assertEqual(out["已触发组数"], 0)
        self.assertLessEqual(sum(self.sleeps), 540)
        self.assertIn("超时", out["结果"][0]["结果"])

    def test_zero_wait_no_sleep(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            return FakeResp(409, {"success": False, "message": "已有任务"})
        out, fake = self.run_plugin(h, wait_seconds=0)
        self.assertEqual(self.sleeps, [])
        self.assertEqual(len(fake.posts()), 1)
        self.assertEqual(out["已触发组数"], 0)

    def test_409_then_success_after_task_done(self):
        state = {"posts": 0}
        def h(method, path, body):
            if method == "GET":
                r = groups_resp(("US",))
                if state["posts"] >= 1:
                    r._data["tasks"] = {}  # 任务已结束
                else:
                    r._data["tasks"] = {"x": {"status": "running"}}
                return r
            state["posts"] += 1
            if state["posts"] == 1:
                return FakeResp(409, {"success": False, "message": "已有任务"})
            return FakeResp(200, {"success": True, "task_id": "t9"})
        out, fake = self.run_plugin(h, wait_seconds=60)
        self.assertTrue(out["success"])
        self.assertEqual(len(fake.posts()), 2)

    def test_running_tasks_query_failure_keeps_waiting(self):
        # 查询任务状态返回 success=false 不能当作“无任务在跑”去重复触发
        state = {"posts": 0, "gets": 0}
        def h(method, path, body):
            if method == "GET":
                state["gets"] += 1
                if state["gets"] == 1:
                    return groups_resp(("US",))
                if state["gets"] == 2:
                    return FakeResp(200, {"success": False, "message": "查失败"})
                r = groups_resp(("US",))
                r._data["tasks"] = {}
                return r
            state["posts"] += 1
            if state["posts"] == 1:
                return FakeResp(409, {"success": False, "message": "已有任务"})
            return FakeResp(200, {"success": True, "task_id": "t9"})
        out, fake = self.run_plugin(h, wait_seconds=60)
        self.assertTrue(out["success"])
        self.assertEqual(len(fake.posts()), 2)
        self.assertGreaterEqual(state["gets"], 3)

    def test_request_timeout_bounded(self):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            return FakeResp(200, {"success": True, "task_id": "t1"})
        out, fake = self.run_plugin(h)
        for call in fake.calls:
            self.assertLessEqual(call[3][1], 30)

    def test_concurrent_same_provider_merged_with_one_rerun(self):
        entered = threading.Event()
        release = threading.Event()
        counts = {"gets": 0, "posts": 0}
        lock = threading.Lock()
        def h(method, path, body):
            if method == "GET":
                with lock:
                    counts["gets"] += 1
                return groups_resp(("US",))
            with lock:
                counts["posts"] += 1
                first = counts["posts"] == 1
            if first:
                entered.set()
                release.wait(5)
            return FakeResp(200, {"success": True, "task_id": "t1"})
        fake = FakeRequests(h)
        plugin.requests = fake
        params = {"provider": "115", "only": "", "token": "t", "wait_seconds": 60}
        result = {}
        t = threading.Thread(
            target=lambda: result.__setitem__("out", plugin.run(dict(params), {})))
        t.start()
        self.assertTrue(entered.wait(5))
        merged = plugin.run(dict(params), {})  # 运行中重复触发应合并返回
        self.assertIn("合并", merged.get("message", ""))
        release.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        # 首轮 + 补跑一轮，各触发一次，不多不少
        self.assertEqual(counts["posts"], 2)
        self.assertTrue(result["out"]["success"])

    def test_concurrent_other_provider_independent(self):
        entered = threading.Event()
        release = threading.Event()
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            if body["provider"] == "115":
                entered.set()
                release.wait(5)
            return FakeResp(200, {"success": True, "task_id": "t1"})
        fake = FakeRequests(h)
        plugin.requests = fake
        base = {"only": "", "token": "t", "wait_seconds": 60}
        result = {}
        t = threading.Thread(target=lambda: result.__setitem__(
            "out", plugin.run({**base, "provider": "115"}, {})))
        t.start()
        self.assertTrue(entered.wait(5))
        out123 = plugin.run({**base, "provider": "123"}, {})
        self.assertTrue(out123["success"])
        release.set()
        t.join(5)
        self.assertFalse(t.is_alive())


class TestR10ExplicitFailure(IncrementalTest):
    """R10：明确失败优先于 message/task_id；结果不明不盲目重发。"""

    def _one_group(self, payload):
        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            return FakeResp(200, payload)
        with tempfile.TemporaryDirectory() as td:
            return self.run_plugin(h, context={"data_dir": td})

    def test_ok_false_with_failure_message_is_fail(self):
        out, fake = self._one_group({"ok": False, "message": "触发失败"})
        self.assertFalse(out["success"])
        self.assertEqual(out["已触发组数"], 0)
        self.assertEqual(out["结果"][0]["状态"], "失败")
        self.assertEqual(len(fake.posts()), 1)  # 不重发

    def test_negative_receipt_never_counted_or_retried(self):
        for receipt in ({"code": False}, {"status": False},
                        {"code": 200, "data": {"success": False, "message": "拒绝"}},
                        {"ok": True, "data": {"status": "failed"}},
                        {"success": True, "data": False}):
            with self.subTest(receipt=receipt):
                out, fake = self._one_group(receipt)
                self.assertEqual(out["已触发组数"], 0)
                self.assertEqual(len(fake.posts()), 1)

    def test_code_500_with_failure_message_is_fail(self):
        for code in (500, "500"):
            with self.subTest(code=code):
                out, fake = self._one_group(
                    {"code": code, "message": "触发失败"})
                self.assertEqual(out["已触发组数"], 0)
                self.assertEqual(out["结果"][0]["状态"], "失败")
                self.assertEqual(len(fake.posts()), 1)

    def test_explicit_failure_beats_success_and_task_id(self):
        for payload in (
                {"success": True, "ok": False, "task_id": "t1",
                 "message": "已触发"},
                {"success": True, "code": 500, "task_id": "t1",
                 "message": "已触发"},
                {"success": True, "error": "boom", "task_id": "t1"},
                {"status": "error", "task_id": "t1", "message": "已触发"}):
            with self.subTest(payload=payload):
                out, fake = self._one_group(payload)
                self.assertEqual(out["已触发组数"], 0)
                self.assertEqual(out["结果"][0]["状态"], "失败")
                self.assertEqual(len(fake.posts()), 1)

    def test_message_only_is_unknown_no_resend(self):
        for payload in ({"message": "已触发"}, {"message": "触发失败"}):
            with self.subTest(payload=payload):
                out, fake = self._one_group(payload)
                self.assertEqual(out["已触发组数"], 0)
                self.assertEqual(out["未知组数"], 1)
                self.assertEqual(out["结果"][0]["状态"], "未知")
                self.assertEqual(len(fake.posts()), 1)  # 不盲目重发

    def test_success_code_variants_counted(self):
        for payload in ({"code": 200, "message": "已触发"},
                        {"code": 0, "task_id": "t1"},
                        {"ok": True},
                        {"success": True, "code": 200, "task_id": "t1"}):
            with self.subTest(payload=payload):
                out, _ = self._one_group(payload)
                self.assertTrue(out["success"], out)
                self.assertEqual(out["已触发组数"], 1)

    def test_groups_explicit_failure_raises_no_trigger(self):
        for payload in ({"ok": False, "groups": groups_resp()._data["groups"]},
                        {"code": 500,
                         "groups": groups_resp()._data["groups"]}):
            with self.subTest(payload=payload):
                def h(method, path, body):
                    return FakeResp(200, payload)
                with tempfile.TemporaryDirectory() as td:
                    with self.assertRaises(Exception):
                        self.run_plugin(h, context={"data_dir": td})

    def test_unknown_group_not_persisted_for_auto_resend(self):
        with tempfile.TemporaryDirectory() as td:
            def h(method, path, body):
                if method == "GET":
                    return groups_resp(("US",))
                return FakeResp(200, {"message": "已触发"})
            out, _ = self.run_plugin(h, context={"data_dir": td})
            self.assertEqual(out["未知组数"], 1)
            pending = Path(td) / "pending_groups.json"
            if pending.exists():
                self.assertNotIn("g0", pending.read_text(encoding="utf-8"))


class TestR11SharedBudget(IncrementalTest):
    """R11：补跑共享总预算，未完成组持久化、下一轮优先续跑。"""

    def _sim_clock(self):
        now = [0.0]
        plugin._monotonic = lambda: now[0]
        plugin._sleep = lambda s: now.__setitem__(0, now[0] + s)
        return now

    def test_25_groups_total_within_budget_and_pending_priority(self):
        now = self._sim_clock()
        names = tuple("组%d" % i for i in range(25))

        def slow(method, path, body):
            now[0] += 30  # 每次请求耗时 30 秒
            if method == "GET":
                return groups_resp(names)
            return FakeResp(200, {"success": True, "task_id": "t"})
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            out, fake = self.run_plugin(slow, context=ctx)
            self.assertLessEqual(now[0], plugin.RUN_BUDGET_SECONDS,
                                 "总模拟时长超预算：%s" % now[0])
            self.assertFalse(out["success"])
            pending_ids = [r["组ID"] for r in out["结果"]
                           if r["状态"] == "待续"]
            self.assertTrue(pending_ids, out)
            self.assertEqual(out["已触发组数"] + len(pending_ids), 25)
            saved = (Path(td) / "pending_groups.json").read_text(
                encoding="utf-8")
            for gid in pending_ids:
                self.assertIn(gid, saved)
            # 下一轮（新预算、请求变快）：待续组优先，其余随后，全部触发
            def fast(method, path, body):
                if method == "GET":
                    return groups_resp(names)
                return FakeResp(200, {"success": True, "task_id": "t"})
            out2, fake2 = self.run_plugin(fast, context=ctx)
            self.assertTrue(out2["success"], out2)
            posted = [c[2]["id"] for c in fake2.posts()]
            self.assertEqual(posted[:len(pending_ids)], pending_ids)
            self.assertEqual(len(posted), 25)
            saved2 = (Path(td) / "pending_groups.json").read_text(
                encoding="utf-8")
            for gid in pending_ids:
                self.assertNotIn(gid, saved2)

    def test_merged_rerun_shares_budget(self):
        now = self._sim_clock()
        names = tuple("组%d" % i for i in range(25))
        entered = threading.Event()
        release = threading.Event()
        state = {"posts": 0}
        lock = threading.Lock()

        def slow(method, path, body):
            if method == "GET":
                now[0] += 30
                return groups_resp(names)
            with lock:
                state["posts"] += 1
                first = state["posts"] == 1
            if first:
                entered.set()
                release.wait(5)
            now[0] += 30
            return FakeResp(200, {"success": True, "task_id": "t"})
        fake = FakeRequests(slow)
        plugin.requests = fake
        params = {"provider": "115", "only": "", "token": "t",
                  "wait_seconds": 300}
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            result = {}
            t = threading.Thread(target=lambda: result.__setitem__(
                "out", plugin.run(dict(params), ctx)))
            t.start()
            self.assertTrue(entered.wait(5))
            merged = plugin.run(dict(params), ctx)  # 合并补跑请求
            self.assertIn("合并", merged.get("message", ""))
            release.set()
            t.join(5)
            self.assertFalse(t.is_alive())
            self.assertLessEqual(now[0], plugin.RUN_BUDGET_SECONDS,
                                 "首轮+补跑总模拟时长超预算：%s" % now[0])
            out = result["out"]
            self.assertFalse(out["success"])
            self.assertTrue(any(r["状态"] == "待续" for r in out["结果"]),
                            out)


class TestRecheckDUnknownOnMerge(IncrementalTest):
    """第二轮复查 D：首轮回执未知时，合并补跑不得重发该组，
    未知记录保留不被覆盖，整体不报成功。"""

    PARAMS = {"provider": "115", "only": "", "token": "t",
              "wait_seconds": 60}

    def test_unknown_on_merge_not_resent(self):
        # 附录 D 原样场景：首轮 POST 未返回时同条件再次 run 合并，
        # 首轮返回 HTTP 200 只有 message（回执不明确）。
        posts = []

        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            posts.append(body["id"])
            if len(posts) == 1:
                merged = plugin.run(dict(self.PARAMS), {})
                self.assertIn("合并", merged.get("message", ""))
                return FakeResp(200, {"message": "回执不明确"})
            return FakeResp(200, {"success": True, "task_id": "second"})

        out, fake = self.run_plugin(h)
        self.assertEqual(posts, ["g0"], out)  # 补跑不再次 POST 该组
        self.assertEqual(out["未知组数"], 1)
        self.assertFalse(out["success"])
        # 未知记录保留不被覆盖，汇总提示可能重复
        self.assertEqual(out["结果"][0]["状态"], "未知")
        self.assertIn("回执不明确", out["结果"][0]["结果"])
        self.assertIn("未知", out.get("message", ""))
        self.assertIn("可能重复", out.get("message", ""))
        # 同一次外层 run 保留每轮结果
        self.assertEqual(len(out["各轮结果"]), 2)
        self.assertEqual(out["各轮结果"][0]["结果"][0]["状态"], "未知")
        self.assertIn("回执不明确",
                      out["各轮结果"][0]["结果"][0]["结果"])

    def test_unknown_group_skipped_other_groups_rerun(self):
        # US 首轮未知、CN 首轮已确认：补跑只重发 CN，US 跳过。
        posts = []

        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US", "CN"))
            posts.append(body["id"])
            if len(posts) == 1:
                plugin.run(dict(self.PARAMS), {})  # 合并补跑请求
                return FakeResp(200, {"message": "回执不明确"})
            return FakeResp(200, {"success": True,
                                  "task_id": "t-" + body["id"]})

        out, fake = self.run_plugin(h)
        self.assertEqual(posts, ["g0", "g1", "g1"], out)
        self.assertEqual(out["未知组数"], 1)
        self.assertEqual(out["已触发组数"], 1)
        self.assertEqual(out["总组数"], 2)
        self.assertFalse(out["success"])
        by_id = {r["组ID"]: r for r in out["结果"]}
        self.assertEqual(by_id["g0"]["状态"], "未知")
        self.assertIn("回执不明确", by_id["g0"]["结果"])
        self.assertEqual(by_id["g1"]["状态"], "已触发")
        self.assertEqual(len(out["各轮结果"]), 2)
        self.assertIn("可能重复", out.get("message", ""))

    def test_unknown_in_rerun_skipped_in_next_merge(self):
        # 首轮已确认、补跑轮变未知、再合并一轮：未知组不再重发。
        posts = []

        def h(method, path, body):
            if method == "GET":
                return groups_resp(("US",))
            posts.append(body["id"])
            if len(posts) == 1:
                plugin.run(dict(self.PARAMS), {})
                return FakeResp(200, {"success": True, "task_id": "t1"})
            if len(posts) == 2:
                plugin.run(dict(self.PARAMS), {})
                return FakeResp(200, {"message": "回执不明确"})
            return FakeResp(200, {"success": True, "task_id": "third"})

        out, fake = self.run_plugin(h)
        self.assertEqual(posts, ["g0", "g0"], out)
        self.assertEqual(out["未知组数"], 1)
        self.assertFalse(out["success"])
        self.assertEqual(len(out["各轮结果"]), 3)
        self.assertIn("可能重复", out.get("message", ""))


if __name__ == "__main__":
    unittest.main()
