"""v1.2.25 审查回归：满页页缓存/截断不覆盖完整缓存/翻页提示。"""
import importlib.util
import tempfile
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "bot", Path(__file__).resolve().parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
CTX = {"params": {"api_key": "fake"}}


def test_full_page_cached_by_account_query_and_range():
    movie = {"id": 1, "title": "测试片", "release_year": 2024,
             "movie_type": "movie"}
    resources = [{"share_link": "https://115.com/s/%d" % i,
                  "title": "测试片 4K"} for i in range(30)]
    calls = {"movies": 0, "resources": 0}

    def fake_retry(method, path, key, body=None, timeout=7,
                   context=None, deadline=None):
        calls["movies"] += 1
        return {"results": [movie]}

    def fake_resources(mid, key, context=None, deadline=None):
        calls["resources"] += 1
        return resources

    query = {"title": "测试片"}
    with tempfile.TemporaryDirectory() as td, \
            mock.patch.object(m, "_retry_api", side_effect=fake_retry), \
            mock.patch.object(m, "_fetch_resources",
                              side_effect=fake_resources):
        ctx = {"data_dir": td, "read_only": True, "_bot_limit": 21}
        out = m.search_resources(query, {"api_key": "k1"}, ctx,
                                 keep_slug=True)
        assert len(out["items"]) == 21
        assert calls == {"movies": 1, "resources": 1}
        # 连续同查询同页范围：命中页缓存，不重复上游调用
        out = m.search_resources(query, {"api_key": "k1"}, dict(ctx),
                                 keep_slug=True)
        assert len(out["items"]) == 21
        assert calls == {"movies": 1, "resources": 1}
        # 不同页范围不复用该页缓存
        out = m.search_resources(query, {"api_key": "k1"},
                                 {**ctx, "_bot_limit": 10}, keep_slug=True)
        assert len(out["items"]) == 10
        assert calls == {"movies": 2, "resources": 2}
        # 截断页没有覆盖探索完整缓存：探索仍打上游并拿到完整 30 条
        out = m.search_resources(query, {"api_key": "k1"},
                                 {"data_dir": td, "read_only": True})
        assert len(out["items"]) == 30
        assert calls == {"movies": 3, "resources": 3}
        # 换账号不复用页/完整缓存
        out = m.search_resources(query, {"api_key": "k2"}, dict(ctx),
                                 keep_slug=True)
        assert len(out["items"]) == 21
        assert calls == {"movies": 4, "resources": 4}


def _item(i):
    return {"slug": str(i), "url": "https://115.com/s/test%d" % i,
            "title": "金色 第1季 第%d集" % i, "provider": "115",
            "resolution": "2160p", "points_known": True,
            "unlock_points": 0}


def test_paging_hint_only_with_next_page_and_raw_mode():
    def run(args, n):
        rows = [_item(i) for i in range(1, n + 1)]
        with mock.patch.object(m, "_tmdb_candidates", return_value=[]), \
                mock.patch.object(m, "search_resources",
                                  return_value={"items": rows}) as search:
            out = m.handle_command("juying", args, CTX)
        return out, search

    out, search = run("原词 金色", 21)
    assert len(out["items"]) == 20
    assert "翻页 /juying 原词 金色 第2页" in out["summary"]
    # 多取 1 条探下一页
    assert search.call_args.args[2]["_bot_limit"] == 21
    out, _search = run("原词 金色", 20)
    assert "翻页" not in out["summary"]
    out, _search = run("金色", 21)
    assert "翻页 /juying 金色 第2页" in out["summary"]
    assert "原词直搜 /juying 原词 片名" in out["summary"]
    out, search = run("原词 金色 第5页", 120)
    assert search.call_args.args[2]["_bot_limit"] == 100  # 第5页不探第6页
    assert [i["slug"] for i in out["items"]] == [str(i) for i in range(81, 101)]
    assert "第6页" not in out["summary"] and "翻页" not in out["summary"]
    _items, text = m._bot_numbered([_item(1)], "金色", "聚影", "juying",
                                   page=5, has_next=True, raw=True)
    assert "第6页" not in text
