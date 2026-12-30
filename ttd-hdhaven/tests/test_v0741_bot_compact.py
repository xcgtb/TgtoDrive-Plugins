"""Telegram 搜索指令离线测试。"""
import importlib.util
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("bot", Path(__file__).resolve().parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ctx = {"params": {"api_key": "fake"}}


def test_raw_paging_and_unchanged_quote():
    rows = [{"slug": str(i), "url": "https://115.com/s/test%d" % i,
             "title": "金色 第1季 第%d集" % i, "provider": "115",
             "resolution": "2160p", "points_known": True, "unlock_points": 4}
            for i in range(1, 24)]
    with mock.patch.object(m, "_tmdb_candidates", side_effect=AssertionError), \
            mock.patch.object(m, "search_resources", return_value={"items": rows}) as search:
        out = m.handle_command("hdhaven", "原词 金色 第2页", ctx)
    query, _, context = search.call_args.args
    assert query["title"] == "金色" and not query["tmdb_id"]
    assert context["read_only"] and context["max_points"] == 0
    assert [i["slug"] for i in out["items"]] == ["21", "22", "23"]
    assert out["items"][0]["title"] == "1. 金色 S01E21 · 4K"
    assert "金色 S01E21" in out["summary"]
    assert out["items"][0]["unlock_points"] == 4


def test_long_name_keeps_offline_type_and_year():
    item = {"title": "片名 E08", "resource_type": "ed2k", "provider": "115",
            "resolution": "1080p", "source_tags": ["WEB-DL"], "size": "15 GB"}
    title = m._bot_title(item, "很长的片名" * 8, "tv", "2024", grouped=True)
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
        m.handle_command("hdhaven", "同名", ctx)
    # v0.7.45 同名多组并行检索：各组共用整条 deadline，不再串行切分
    assert ends == [111.5, 111.5]

def test_price_unknown_never_hidden_by_long_details():
    item = {"provider": "115", "resource_type": "magnet", "points_known": False,
            "title": "金色 E01-E40", "resolution": "1080p", "source_tags": ["WEB-DL"]}
    title = m._bot_title(item, "很长的片名" * 8, "tv", "2024", grouped=True)
    assert "价格未知" in title and "磁力" in title and m._bot_width(title) <= 28

def test_strict_year_and_numbered_summary():
    items=[{"slug":"a","provider":"115","resource_type":"magnet","title":"金色(2026) 全13集 · 4K 磁力 ✓","unlock_points":0,"points_known":True,"is_unlocked":True}]
    out,text=m._bot_numbered(items,"金色","栖影","hdhaven")
    assert "磁力(1)" in text and "1. [磁力] 金色(2026) 全13集" in text
    assert out[0]["title"].startswith("1. 金色(2026)")
    assert m._bot_args("原词：金色")==("金色",True,1)
