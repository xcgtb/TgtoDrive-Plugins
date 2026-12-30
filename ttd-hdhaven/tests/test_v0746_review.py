"""v0.7.46 审查回归：原词实际命名/失效统一过滤/额度并行合并/翻页提示。"""
import importlib.util
import tempfile
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "bot", Path(__file__).resolve().parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
CTX = {"params": {"user_token": "fake"}}


def _item(i, **kw):
    row = {"slug": str(i), "provider": "115",
           "title": "金色 第1季 第%d集" % i, "resolution": "2160p",
           "points_known": True, "unlock_points": 4}
    row.update(kw)
    return row


def test_raw_buttons_named_by_actual_work_year_type():
    rows = [
        _item(1, title="作品甲 4K", media_title="作品甲", year="2024",
              media_type="movie"),
        _item(2, title="作品乙 E01 4K", media_title="作品乙", year="2023",
              media_type="tv"),
    ]
    with mock.patch.object(m, "search_resources",
                           return_value={"items": rows}):
        out = m.handle_command("hdhaven", "原词 金", CTX)
    titles = [i["title"] for i in out["items"]]
    assert titles[0].startswith("1. 作品甲(2024)")
    assert "电影" in titles[0] and "4K" in titles[0]
    assert titles[1].startswith("2. 作品乙(2023)")
    assert "剧集" in titles[1] and "E01" in titles[1]
    assert not any(t.split(". ", 1)[1].startswith("金 ") for t in titles)


def test_quote_propagates_identity_and_search_filters_invalid():
    def row(slug, validate):
        return {"slug": slug, "pan_type": "115", "title": "作品甲 4K",
                "media_title": "作品甲", "media_type": "movie",
                "release_year": 2024, "tmdb_id": 123,
                "unlock_points": 5, "validate_status": validate}
    rows = [row("a", " Invalid "), row("b", "EXPIRED"), row("c", " dead"),
            row("d", "in valid"), row("e", " Valid ")]
    with tempfile.TemporaryDirectory() as td, \
            mock.patch.object(m, "_raw_rows", return_value=rows):
        out = m.search_resources(
            {"title": "作品甲"}, {"user_token": "fake"},
            {"data_dir": td, "read_only": True})
    assert [i["slug"] for i in out["items"]] == ["e"]
    item = out["items"][0]
    assert item["media_title"] == "作品甲"
    assert item["movie_title"] == "作品甲"
    assert item["media_type"] == "movie" and item["year"] == "2024"
    assert item["tmdb_id"] == 123 and item["validate_status"] == "valid"
    for bad in ("invalid", " Expired", "DEAD ", "in valid"):
        assert m._quote_item(row("x", bad), {}) is None


def test_resolve_invalid_blocked_before_unlock():
    with tempfile.TemporaryDirectory() as td:
        ctx = {"data_dir": td, "params": {"user_token": "fake"},
               "max_points": 10}
        item = {"slug": "x", "provider": "115", "points_known": True,
                "unlock_points": 5, "validate_status": " Expired "}
        with mock.patch.object(m, "_api") as api:
            out = m.resolve_resource(item, "transfer", ctx)
        assert out["error"] == "resource_invalid"
        assert out["points_spent"] == 0 and api.call_count == 0
        # 价格未知先查详情，详情失效同样不发解锁请求
        item2 = {"slug": "y", "provider": "115", "points_known": False}
        detail = {"slug": "y", "pan_type": "115", "unlock_points": 5,
                  "validate_status": "DEAD"}
        with mock.patch.object(m, "_detail_cached", return_value=detail), \
                mock.patch.object(m, "_api") as api:
            out = m.resolve_resource(item2, "transfer", ctx)
        assert out["error"] == "resource_invalid" and api.call_count == 0


def test_parallel_quota_keeps_other_group_results():
    works = [{"title": "同名", "tmdb_id": i, "aliases": [],
              "year": str(2020 + i), "media_type": "tv", "exact": True}
             for i in (1, 2)]

    def search(q, params, context, **kw):
        if q["tmdb_id"] == 1:
            return m._quota_search_result()
        return {"items": [_item(9, title="同名 E01")]}

    with mock.patch.object(m, "_tmdb_candidates", return_value=works), \
            mock.patch.object(m, "search_resources", side_effect=search) as s:
        out = m.handle_command("hdhaven", "同名", CTX)
    assert [i["slug"] for i in out["items"]] == ["9"]
    assert "error_code" not in out
    assert "部分分组今日额度用完" in out["summary"]
    assert s.call_count == 2  # 不为补齐失败组新增调用

    with mock.patch.object(m, "_tmdb_candidates", return_value=works), \
            mock.patch.object(m, "search_resources",
                              return_value=m._quota_search_result()):
        out = m.handle_command("hdhaven", "同名", CTX)
    assert out["items"] == [] and out["error_code"] == "quota_exceeded"


def test_paging_hint_only_with_next_page_and_raw_mode():
    def run(args, n):
        rows = [_item(i) for i in range(1, n + 1)]
        with mock.patch.object(m, "_tmdb_candidates", return_value=[]), \
                mock.patch.object(m, "search_resources",
                                  return_value={"items": rows}):
            return m.handle_command("hdhaven", args, CTX)

    out = run("原词 金色", 25)
    assert "翻页 /hdhaven 原词 金色 第2页" in out["summary"]
    out = run("原词 金色", 20)
    assert "翻页" not in out["summary"]
    out = run("金色", 21)
    assert "翻页 /hdhaven 金色 第2页" in out["summary"]
    assert "原词直搜 /hdhaven 原词 片名" in out["summary"]
    out = run("原词 金色 第5页", 120)
    assert [i["slug"] for i in out["items"]] == [str(i) for i in range(81, 101)]
    assert "第6页" not in out["summary"] and "翻页" not in out["summary"]
    # 直接调用 numbered 时第5页即使 has_next 也不提示无法解析的第6页
    _items, text = m._bot_numbered([_item(1)], "金色", "栖影", "hdhaven",
                                   page=5, has_next=True, raw=True)
    assert "第6页" not in text
