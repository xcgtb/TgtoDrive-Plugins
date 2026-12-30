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
    items = [
        {"slug": "a", "provider": "115",
         "title": "蜘蛛侠：崭新之日(2026) 4K DV", "unlock_points": 0,
         "points_known": True, "is_unlocked": True},
        {"slug": "b", "provider": "115", "resource_type": "magnet",
         "title": "蜘蛛侠(2017) 全25集 4K 磁力", "unlock_points": 0,
         "points_known": True, "is_unlocked": True},
    ]
    out, _text = m._bot_numbered(items, "蜘蛛侠", "聚影", "juying")
    titles = [i["title"] for i in out]
    assert titles[0] == "1. 蜘蛛侠：崭新之日(2026) 4K DV"
    assert titles[1] == "2. 蜘蛛侠(2017) 全25集 4K 磁力"
    for t in titles:
        assert m._bot_width(t) <= 32


def test_tv_single_work_still_shows_year():
    item = {"title": "蜘蛛侠 全25集", "resource_type": "magnet",
            "provider": "115", "resolution": "2160p"}
    title = m._bot_title(item, "115", "蜘蛛侠", "tv", "2017")
    assert "(2017)" in title and "全25集" in title and "磁力" in title
    assert m._bot_width(title) <= 28
    assert "115" not in title
