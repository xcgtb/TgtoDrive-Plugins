"""按钮标题自带片名年份：本体不渲染 summary 正文（实测截图）。"""
import importlib.util
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "bot", Path(__file__).resolve().parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ctx = {"params": {"api_key": "fake"}}


def test_button_title_has_name_year_spec():
    rows = [
        {"slug": "a", "provider": "115", "title": "蜘蛛侠：崭新之日 4K DV",
         "resolution": "2160p", "points_known": True, "unlock_points": 5},
        {"slug": "b", "provider": "115", "resource_type": "magnet",
         "title": "蜘蛛侠 全25集 4K", "resolution": "2160p",
         "points_known": True, "unlock_points": 0},
    ]
    works = [
        {"title": "蜘蛛侠：崭新之日", "tmdb_id": 1, "aliases": [],
         "year": "2026", "media_type": "movie", "exact": True},
        {"title": "蜘蛛侠", "tmdb_id": 2, "aliases": [], "year": "2017",
         "media_type": "tv", "exact": True},
    ]
    def search(q, params, context, **kw):
        return {"items": [rows[0]] if q["tmdb_id"] == 1 else [rows[1]]}
    with mock.patch.object(m, "_tmdb_candidates", return_value=works), \
            mock.patch.object(m, "search_resources", search):
        out = m.handle_command("hdhaven", "蜘蛛侠", ctx)
    titles = [i["title"] for i in out["items"]]
    assert titles[0].startswith("1. 蜘蛛侠：崭新之日(2026)")
    assert "4K" in titles[0] and "DV" in titles[0]
    assert titles[1].startswith("2. 蜘蛛侠(2017)")
    assert "全25集" in titles[1] and "磁力" in titles[1]
    for t in titles:
        assert m._bot_width(t) <= 32
        assert "积分" not in t and not t.split(". ", 1)[1].startswith("115")


def test_tv_single_work_still_shows_year():
    item = {"title": "蜘蛛侠 全25集", "resource_type": "magnet",
            "provider": "115", "resolution": "2160p"}
    title = m._bot_title(item, "蜘蛛侠", "tv", "2017")
    assert "(2017)" in title and "全25集" in title and "磁力" in title
    assert m._bot_width(title) <= 28
