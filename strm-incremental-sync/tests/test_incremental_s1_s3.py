"""STRM 增量同步 S1-S3 回归测试（模拟本体接口，断言调用次数与请求体）。

运行：python3 -m unittest discover -s strm-incremental-sync/tests -v
不连接真实 TTD。
"""
import importlib.util
import json
import threading
import unittest
from pathlib import Path
from urllib.parse import urlparse, parse_qs

PLUGIN_PATH = Path(__file__).resolve().parent.parent / "plugin.py"
spec = importlib.util.spec_from_file_location("strm_incremental", PLUGIN_PATH)
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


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

    def run_plugin(self, handler, **kw):
        fake = FakeRequests(handler)
        plugin.requests = fake
        params = {"provider": "115", "only": "", "token": "t", "wait_seconds": 300}
        params.update(kw)
        return plugin.run(params, {}), fake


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


if __name__ == "__main__":
    unittest.main()
