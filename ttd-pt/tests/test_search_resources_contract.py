import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pt_plugin", ROOT / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

ITEM = {"id": "1", "title": "Demo S01 2160p", "detail_url": "https://pt.example/details.php?id=1",
        "download_url": "https://pt.example/download.php?id=1", "size": "10 GB",
        "seeders": 37, "free": True, "free_until": ""}


def test_page_contract(monkeypatch):
    monkeypatch.setattr(plugin, "_pt_configured", lambda p, c=None: True)
    monkeypatch.setattr(plugin, "pt_search", lambda p, kw, c=None: [ITEM])
    out = plugin.search_resources({"title": "Demo"}, {}, None)["items"]
    assert out == [{"title": ITEM["title"], "url": ITEM["detail_url"],
                    "link_type": "page", "size": "10 GB",
                    "remark": "PT · 免费 · 做种 37"}]


def test_not_logged_in_raises():
    with pytest.raises(ValueError, match="未登录"):
        plugin.search_resources({"title": "Demo"}, {}, None)


def test_parse_error_propagates(monkeypatch):
    monkeypatch.setattr(plugin, "_pt_configured", lambda p, c=None: True)
    def boom(p, kw, c=None):
        raise ValueError("站点有资源记录，未能配对种子信息")
    monkeypatch.setattr(plugin, "pt_search", boom)
    with pytest.raises(ValueError, match="未能配对"):
        plugin.search_resources({"title": "Demo"}, {}, None)


def test_no_result_empty_and_provider_filter(monkeypatch):
    monkeypatch.setattr(plugin, "_pt_configured", lambda p, c=None: True)
    monkeypatch.setattr(plugin, "pt_search", lambda p, kw, c=None: [])
    assert plugin.search_resources({"title": "Demo"}, {}, None) == {"items": []}
    assert plugin.search_resources({"title": "Demo", "provider": "115"}, {}, None) == {"items": []}
