"""Telegram 搜索指令离线测试。"""
import importlib.util
from pathlib import Path
from unittest import mock
import pytest

spec = importlib.util.spec_from_file_location("bot", Path(__file__).resolve().parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ctx = {"params": {"api_key": "fake"}}


def test_raw_paging_and_unchanged_quote():
    rows = [{"slug": str(i), "url": "https://115.com/s/test%d" % i,
             "title": "金色 第1季 第%d集" % i, "provider": "115",
             "resolution": "2160p", "points_known": True, "unlock_points": 0}
            for i in range(1, 24)]
    with mock.patch.object(m, "_tmdb_candidates", side_effect=AssertionError), \
            mock.patch.object(m, "search_resources", return_value={"items": rows}) as search:
        out = m.handle_command("juying", "原词 金色 第2页", ctx)
    query, _, context = search.call_args.args
    assert query["title"] == "金色" and not query["tmdb_id"]
    assert context["read_only"] and context["max_points"] == 0
    assert [i["slug"] for i in out["items"]] == ["21", "22", "23"]
    assert out["items"][0]["title"] == "1. 金色 S01E21 · 4K"
    assert "金色 S01E21" in out["summary"]
    assert out["items"][0]["unlock_points"] == 0


def test_long_name_keeps_offline_type_and_year():
    item = {"title": "片名 E08", "resource_type": "ed2k", "provider": "115",
            "resolution": "1080p", "source_tags": ["WEB-DL"], "size": "15 GB"}
    title = m._bot_title(item, "115", "很长的片名" * 8, "tv", "2024", grouped=True)
    assert m._bot_width(title) <= 28
    assert "2024" in title and "ED2K" in title and "E08" in title
    assert "115" not in title


def test_command_time_includes_tmdb_and_multiple_titles():
    works = [{"title": "同名", "tmdb_id": i, "aliases": [], "year": str(2020+i),
              "media_type": "tv", "exact": True} for i in (1, 2)]
    ends = []
    def search(q, params, context, **kw):
        ends.append(context["_bot_deadline"])
        return {"items": []}
    with mock.patch.object(m, "_tmdb_candidates", return_value=works), \
            mock.patch.object(m, "search_resources", search), \
            mock.patch.object(m.time, "time", side_effect=[100, 104, 109]):
        m.handle_command("juying", "同名", ctx)
    assert 104 < ends[0] < ends[1] <= 111.5

def test_failed_lookup_does_not_transfer_the_movie_web_page():
    with mock.patch.object(m, "_decode_slug", return_value=("", "")), pytest.raises(RuntimeError):
        m.resolve_resource({"slug": "j1.1.2", "url": "https://jying.top/movie/1#abc"},
                           "transfer", ctx)


def test_slow_search_reports_safe_error():
    with mock.patch.object(m, "search_resources", side_effect=m.JuyingError("NETWORK", "private")):
        out = m.handle_command("juying", "原词 蜘蛛侠", ctx)
    assert out["error_code"] == "search_failed"
    assert "private" not in out["summary"]

def test_numbered_summary():
    items=[{"slug":"a","provider":"115","resource_type":"magnet","title":"金色(2026) 全13集 · 4K 磁力","unlock_points":0,"points_known":True,"is_unlocked":True}]
    out,text=m._bot_numbered(items,"金色","聚影","juying")
    assert "磁力(1)" in text and out[0]["title"].startswith("1. 金色(2026)")
