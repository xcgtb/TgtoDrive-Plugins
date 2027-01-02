"""PT 账号页和 qB 状态均使用本地模拟响应。"""
import importlib.util
from pathlib import Path
from unittest.mock import Mock
import urllib.error

import pytest

spec = importlib.util.spec_from_file_location("pt_panel", Path(__file__).parents[1] / "plugin.py")
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)


def summary(monkeypatch, pages, manual=False):
    calls = []

    def read(params, path, timeout, context):
        assert context is ctx
        calls.append(path)
        value = pages[path]
        if isinstance(value, Exception):
            raise value
        return value.encode(), "text/html"

    ctx = {"data_dir": "unused"}
    monkeypatch.setattr(pt, "_pt_get", read)
    status = {"cookie_cached": not manual, "cookie_saved": manual}
    return pt._account_summary({}, ctx, status), calls


def test_complete_header_needs_one_request(monkeypatch):
    home = """<table id="info_block"><tr><td>
      <a href="/userdetails.php?id=21">user</a><a href="logout.php">退出</a>
      <font class="color_bonus">憨豆</font>[<a href="mybonus.php">使用</a>]: 11,320.53
      <font class="color_ratio">分享率：</font><b>∞</b>
      <font class="color_uploaded">上传量</font> 1,234.56 GiB
      <font class="color_downloaded">下载量：</font>0 B
    </td></tr></table>"""
    result, calls = summary(monkeypatch, {"/index.php": home})
    assert calls == ["/index.php"]
    assert result == dict(configured=True, session="active", uploaded="1,234.56 GiB",
                          downloaded="0 B", ratio="∞", bonus="11,320.53")


def test_only_logged_in_user_details_link_can_supply_missing_values(monkeypatch):
    home = """<a href='userdetails.php?id=99'>other</a>
              <div id=info_block><a href="userdetails.php?x=1&amp;id=42">own</a>
              <a href='logout.php'>退出</a> 上傳量：2 TiB</div>"""
    detail = "<td>Uploaded 1 TiB</td><td>Downloaded 50 MiB</td>Ratio: 2.6 Bonus: 123"
    result, calls = summary(monkeypatch, {"/index.php": home, "/userdetails.php?id=42": detail})
    assert calls == ["/index.php", "/userdetails.php?id=42"]
    assert result["uploaded"] == "2 TiB" and result["downloaded"] == "50 MiB"
    assert result["ratio"] == "2.6" and result["bonus"] == "123"


def test_partial_account_survives_detail_timeout(monkeypatch):
    home = '<div id=info_block><a href="userdetails.php?id=15">own</a> 分享率 2.500</div>'
    result, _ = summary(monkeypatch, {"/index.php": home, "/userdetails.php?id=15": TimeoutError()})
    assert result["session"] == "active" and result["ratio"] == "2.500"


def test_unknown_stats_not_expired_and_ambiguous_links_ignored(monkeypatch):
    home = """<div id=info_block><a href='userdetails.php?id=123'>a</a>
              <a href='userdetails.php?id=222'>b</a><a href='logout.php'>退出</a></div>
              <p>上传量 500 TiB</p>"""
    result, calls = summary(monkeypatch, {"/index.php": home})
    assert calls == ["/index.php"] and "uploaded" not in result
    assert result["session"] == "active" and "重新登录" not in result["message"]


@pytest.mark.parametrize("response", [TimeoutError(), "<html>站点维护中</html>",
                                      urllib.error.HTTPError("https://example.invalid", 403, "no", {}, None)])
def test_network_errors_are_not_expired(monkeypatch, response):
    result, _ = summary(monkeypatch, {"/index.php": response})
    assert result["session"] == "unknown" and "重新登录" not in result["message"]


@pytest.mark.parametrize("manual", [True, False])
def test_actual_login_required(monkeypatch, manual):
    result, _ = summary(monkeypatch, {"/index.php": '<form action="takelogin.php"></form>'}, manual)
    assert result["session"] == "expired"
    assert ("Cookie" in result["message"]) == manual


def test_qb_status_breakdown_does_not_depend_on_site(monkeypatch, tmp_path):
    qb = Mock()
    qb.torrents.return_value = [{"state": s, "tags": "pt-free"} for s in (
        "uploading", "stalledUP", "forcedUP", "queuedUP", "pausedUP", "stoppedUP",
        "stoppedDL", "checkingUP", "downloading", "missingFiles", "unknown")]
    qb.preferences.return_value = {"listen_port": 51413}
    monkeypatch.setattr(pt, "_qb", lambda params: qb)
    result = pt._panel({}, {"data_dir": str(tmp_path)})
    assert result["account"]["session"] == "missing"
    assert result["seeding_count"] == result["free_seed_count"] == 3
    assert result["task_counts"] == {"做种": 3, "已暂停": 3, "排队": 1, "校验": 1,
                                     "下载任务": 1, "异常": 1, "其他": 1}
    assert result["torrent_count"] == sum(result["task_counts"].values())
    qb.torrents.return_value = [{"state": "stoppedUP"}] * 32
    result = pt._panel({}, {"data_dir": str(tmp_path)})
    assert result["seeding_count"] == 0 and result["task_counts"] == {"已暂停": 32}
