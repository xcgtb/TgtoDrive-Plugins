"""HHClub 的公开页面结构模拟。无真实站点请求。"""
from pathlib import Path
import importlib.util
import urllib.parse

import pytest

spec = importlib.util.spec_from_file_location("pt_hh", Path(__file__).parents[1] / "plugin.py")
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)


def card(tid, promo="promotion-tag-free", download=None):
    return f"""
    <div class="w-full torrent-table-sub-info">
      <div class="torrent-title"><a href="details.php?id={tid}&amp;hit=1"><b>隐秘而伟大 S01E01</b></a>
        <div class="torrent-info-text-small_name">免费下载 Freeleech</div></div>
      <div><span class="{promo}"></span>
        <a href="download.php?id={download or tid}&amp;other=unneeded">下载</a></div>
      <div class="torrent-info-text torrent-info-text-size">4.2<br>GiB</div>
      <div class="torrent-info-text torrent-info-text-leechers">3</div>
      <div class="torrent-info-text torrent-info-text-seeders"><a>1,020</a></div>
    </div>"""


def search(monkeypatch, body):
    def fetch(params, path, **kwargs):
        args = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        assert args["search"] == ["隐秘而伟大"] and args["incldead"] == ["0"]
        return body.encode(), "text/html"
    monkeypatch.setattr(pt, "_pt_get", fetch)
    return pt.handle_page_action("search", {"kw": "隐秘而伟大"}, {"params": {"pt_cookie": "test"}})


def test_hh_cards_and_promo_isolation(monkeypatch):
    page = ('<div class="w-full torrents-table">' + card(1) + card(2, "promotion-tag-50pctdown")
            + card(3, "promotion-tag-free2up") + card(4, "promotion-tag-2up") + "</div>")
    results = search(monkeypatch, page)
    items = results["items"]
    assert [(x["id"], x["free"]) for x in items] == [
        ("1", True), ("3", True), ("2", False), ("4", False)]
    assert items[0]["title"] == "隐秘而伟大 S01E01"
    assert items[0]["size"] == "4.2 GiB"
    assert items[0]["seeders"] == 1020 and items[0]["leechers"] == 3
    assert "unneeded" not in str(results)


def test_older_layout_and_no_seeds(monkeypatch):
    page = """<div class="w-full">
      <div class="torrent-title"><a href="/details.php?id=10">隐秘而伟大</a></div>
      <a href="download.php?id=10">下载</a>
      <div class="torrent-info-text">8 GB</div><div class="torrent-info-text">昨天</div>
      <div class="torrent-info-text">0</div><div class="torrent-info-text">12</div>
    </div>"""
    result, = search(monkeypatch, page)["items"]
    assert (result["size"], result["seeders"], result["leechers"]) == ("8 GB", 0, 12)


def test_empty_vs_mismatched_or_unknown_response(monkeypatch):
    assert "error" not in search(monkeypatch, "<p>没有找到符合条件的种子</p>")
    assert "未能配对" in search(monkeypatch, card(10, download=20))["error"]
    assert "未识别" in search(monkeypatch, "<p>请先阅读公告</p>")["error"]


def test_hh_expired_free(monkeypatch):
    page = card(7).replace('class="promotion-tag-free"',
                           'class="promotion-tag-free" title="免费至 2020-01-01 00:00"')
    assert not search(monkeypatch, page)["items"][0]["free"]


@pytest.mark.parametrize("profile", [
    '<a class="User_Name" href="/userdetails.php?id=61">模拟用户</a>',
    '<a href="userdetails.php?id=61"><b>模拟用户</b></a>',
])
def test_hh_account_icon_and_own_profile(monkeypatch, profile):
    home = f"""<div>{profile}<a href="logout.php">退出</a>
        <img src="images/icon-user-upload.svg"> 1.42 TB
        <img src="images/icon-user-download.svg"><span>181.3 GB</span>
        <img src="images/icon-now-upload.svg">24</div>
        <div id="mainContent"><a class="User_Name" href="userdetails.php?id=62">作者</a></div>"""
    pages = {"/index.php": home, "/userdetails.php?id=61": """
      <span>实际上传量</span><span>8 TB</span>
      <span>分享率</span><span>8.02</span><span>憨豆</span><div>1,230.5</div>"""}
    monkeypatch.setattr(pt, "_pt_get", lambda params, path, **kw: (pages[path].encode(), "text/html"))
    r = pt._account_summary({}, {}, {"cookie_saved": True})
    assert r == dict(configured=True, session="active", uploaded="1.42 TB",
                     downloaded="181.3 GB", ratio="8.02", bonus="1,230.5")


def test_profile_ambiguity_keeps_icons_only(monkeypatch):
    home = """<a href='logout.php'>退出</a>
        <a class='User_Name' href='userdetails.php?id=11'>A</a>
        <a class='User_Name' href='userdetails.php?id=12'>B</a>
        <img src='icon-user-upload.svg'> 121 GiB"""
    def get(params, path, **kwargs):
        assert path == "/index.php"
        return home.encode(), "text/html"
    monkeypatch.setattr(pt, "_pt_get", get)
    result = pt._account_summary({}, {}, {"cookie_saved": True})
    assert result["uploaded"] == "121 GiB" and "bonus" not in result


def test_subtitle_cannot_grant_free(monkeypatch):
    page = card(15, "promotion-tag-50pctdown").replace("免费下载 Freeleech", "免费至 2099-01-01")
    assert not search(monkeypatch, page)["items"][0]["free"]


def test_seeders_anchor_does_not_replace_title():
    page = """<div class="torrent-table-sub-info"><div>
      <a href='details.php?id=38513&hit=1'>Secretly Greatly 2013 1080p</a></div>
      <div class="torrent-info-text torrent-info-text-size">10.00 GB</div>
      <div class="torrent-info-text torrent-info-text-seeders">
      <a href="details.php?id=38513&dllist=1#seeders">37</a></div>
      <div class="torrent-info-text torrent-info-text-leechers">0</div>
      <a href="download.php?id=38513">下载</a></div>"""
    items = pt.parse_nexusphp(page, "https://hhanclub.net")
    assert len(items) == 1
    assert items[0]["title"].startswith("Secretly Greatly")
    assert items[0]["seeders"] == 37


def test_user_info_panel_stats():
    page = """<div id="user-info-panel">
      <a href="userdetails.php?id=28825"><b>u</b></a>
      <img src="styles/HHan/icons/icon-ratio.svg" alt="分享率">
      <div>[分享率]:&nbsp;<font>0.360</font></div>
      <div>[签到得憨豆]</div><div>[邀请]: 0</div>
      <img src="styles/HHan/icons/icon-bean.svg" alt="憨豆">
      <a href="mybonus.php"><div>11,409</div></a>
      <div><img alt="上传">&nbsp;60.48 GB</div>
      <div><img alt="下载">&nbsp;167.80 GB</div>
      <a href="logout.php">退出登录</a></div>"""
    h = pt._AccountHeader(True); h.feed(page); h.close()
    stats = pt.parse_userdetails(pt._html.escape(" ".join(h.parts + h.icon_parts)))
    assert stats == {"uploaded": "60.48 GB", "downloaded": "167.80 GB",
                     "ratio": "0.360", "bonus": "11,409"}
