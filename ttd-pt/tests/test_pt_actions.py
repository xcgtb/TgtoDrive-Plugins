"""Only in-memory NexusPHP and qB fixtures. No external requests or downloads."""
import hashlib
import importlib.util
from pathlib import Path
from unittest.mock import Mock
import urllib.error

import pytest

spec = importlib.util.spec_from_file_location("pt_actions", Path(__file__).parents[1] / "plugin.py")
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)


def listing(badge, tid="12", name="Freeleech 免费下载"):
    return f"""<table><tr><td><table><tr><td>
    <a title="{name}" href="details.php?id={tid}&amp;hit=1">片名…</a>
    {badge}</td></tr></table><a href="download.php?id=12">下载</a>
    </td><td>4.6<br>GiB</td><td>1,004</td><td>2</td></tr></table>"""


def test_nested_titles_and_exact_id():
    assert not pt.parse_nexusphp(listing("", "123"), "")
    row, = pt.parse_nexusphp(listing('<img class="pro_free">'), "")
    assert row["free"] and row["title"] == "Freeleech 免费下载"
    assert row["size"] == "4.6 GiB" and row["seeders"] == 1004 and row["leechers"] == 2
    assert pt.parse_userdetails("上传量 123.45 GiB")["uploaded"] == "123.45 GiB"


@pytest.mark.parametrize("badge", ["", '<img class="not-free">', '<img class="pro_free50">'])
def test_title_or_partial_marker_never_grants_free(badge):
    row, = pt.parse_nexusphp(listing(badge), "")
    assert not row["free"]


def test_expiry_boundaries():
    absolute = dict(free=True, free_until="1970-1-1 08:01")
    relative = dict(free=True, free_until="剩余1分钟", checked_at=0)
    for item in (absolute, relative):
        assert pt.is_free(item, now=59)
        assert not pt.is_free(item, now=60)


def test_search_filters_expiry_before_sort(monkeypatch):
    raw = listing('<img class="pro_free" title="免费至 2020-01-01 01:00:00">').encode()
    monkeypatch.setattr(pt, "_pt_get", lambda *a, **kw: (raw, "text/html"))
    r = pt.handle_page_action("search", {"kw": "One"}, {"params": {"pt_cookie": "ok"}})
    assert not r["items"][0]["free"]


def test_account_scoped_session(tmp_path):
    ctx = {"data_dir": str(tmp_path / "data")}
    pt._save_state(ctx, {"pt_cookie_cache": "cached", "pt_cookie_base": pt.DEFAULT_PT_BASE,
                         "pt_cookie_user": "one"})
    assert pt._pt_cookie({"pt_username": "one"}, ctx) == "cached"
    assert not pt._pt_cookie({"pt_username": "two"}, ctx)
    assert not pt._pt_cookie({"pt_username": "one", "pt_base": "https://other.invalid"}, ctx)
    assert not pt._pt_cookie({}, ctx)
    assert pt._pt_cookie({"pt_username": "one", "pt_cookie": "manual"}, ctx) == "manual"


def test_no_retry_download_or_denied(monkeypatch):
    opener = Mock(side_effect=OSError("connection lost"))
    monkeypatch.setattr(pt.urllib.request, "urlopen", opener)
    with pytest.raises(OSError):
        pt._pt_get({"pt_cookie": "x"}, "/download.php?id=1")
    assert opener.call_count == 1
    opener.side_effect = urllib.error.HTTPError("https://test.invalid", 403, "no", {}, None)
    with pytest.raises(urllib.error.HTTPError):
        pt._pt_get({"pt_cookie": "x"}, "/index.php")
    assert opener.call_count == 2


def test_info_section_and_name_conflicts():
    info = b"d4:name4:Showe"
    raw = b"d7:comment6:4:info4:info" + info + b"e"
    assert pt.torrent_info(raw) == ("Show", hashlib.sha1(info).hexdigest())
    assert not pt.torrent_name_matches("Other.Show.2026.1080p", "Some Show 2026 1080p")
    assert not pt.torrent_name_matches("海岸线.S02E09", "海岸线 S01E09")
    assert not pt.torrent_name_matches("海岸线.S01E08", "海岸线 S01E09")
    assert not pt.torrent_name_matches("海岸线.2025", "海岸线 2026")


def test_scoped_pending_and_actual_seeding():
    rows = [dict(hash=k, tags=t, category=c, progress=1) for k, t, c in (
        ("A", "pt-free", ""), ("a", "", "pt"), ("b", "not-pt-free", ""),
        ("c", "pt-uploaded, other", "pt"), ("d", "pt, pt-uploaded-old", ""),
        ("e", "", "personal"), ("f", "", "pt"))]
    assert [r["hash"] for r in pt._pending_completed(rows, {"uploaded": ["F"]})] == ["A", "d"]
    assert not pt._seeding({"state": "queuedUP"})
    assert not pt._seeding({"state": "pausedUP"})
    assert pt._seeding({"state": "stalledUP"})


@pytest.fixture
def add(monkeypatch, tmp_path):
    params = {"pt_username": "one", "only_free": True}
    ctx = {"data_dir": str(tmp_path), "params": params}
    payload = {"id": "12", "kw": "Some Show", "title": "Some Show S01E02", "free": True}
    site = Mock(return_value=[payload.copy()])
    monkeypatch.setattr(pt, "pt_search", site)
    name = b"Some.Show.S01E02"
    data = b"d4:infod4:name%d:" % len(name) + name + b"ee"
    download = Mock(return_value=(data, "application/x-bittorrent"))
    monkeypatch.setattr(pt, "_pt_get", download)
    qb = Mock()
    qb.contains.return_value = False
    qb.add_torrent_file.return_value = "Ok."
    monkeypatch.setattr(pt, "_qb", lambda p: qb)

    def submit():
        result = pt.handle_page_action("add", payload, ctx)
        site.assert_called_once_with(params, payload["kw"], ctx)
        return result
    return submit, qb, site, download


def test_add_uses_query_context_and_free_tag(add):
    submit, qb, _, download = add
    assert submit()["ok"]
    assert qb.add_torrent_file.call_args.args[-1]["tags"] == "pt-free"
    assert download.call_count == 1


def test_ended_promotion_never_downloads(add):
    submit, qb, site, download = add
    site.return_value[0]["free_until"] = "2000-01-01"
    assert "error" in submit()
    download.assert_not_called()
    qb.add_torrent_file.assert_not_called()


def test_duplicate_never_submits(add):
    submit, qb, _, _ = add
    qb.contains.return_value = True
    assert submit()["already"]
    qb.add_torrent_file.assert_not_called()


@pytest.mark.parametrize("confirmed", [True, False])
def test_lost_response_is_read_back_once(add, confirmed):
    submit, qb, _, _ = add
    qb.add_torrent_file.side_effect = TimeoutError()
    qb.contains.side_effect = [False, confirmed]
    assert submit()["ok" if confirmed else "uncertain"]
    assert qb.add_torrent_file.call_count == 1 and qb.contains.call_count == 2


def test_proxy_html_never_reports_success(add):
    submit, qb, _, _ = add
    qb.add_torrent_file.return_value = "<html>login</html>"
    assert submit()["uncertain"]
    qb.add_torrent_file.assert_called_once()


def test_qb_login_and_hash_filter(monkeypatch):
    qb = pt.QB({"qb_username": "test"})
    req = Mock(side_effect=[b"<html>login</html>", b"", b'[{"hash":"ABC"}]'])
    monkeypatch.setattr(qb, "_req", req)
    with pytest.raises(ValueError):
        qb.login()
    assert qb.contains("abc")
    req.assert_called_with("/api/v2/torrents/info?hashes=abc")


def test_captcha_cookie_stays_local_and_bound_to_challenge(monkeypatch, tmp_path):
    from unittest.mock import MagicMock
    jar = MagicMock()
    jar.add_cookie_header.side_effect = lambda req: req.add_unredirected_header("Cookie", "session=abc")
    jar.__iter__.return_value = [Mock(value="123")]
    jar.__iter__.return_value[0].name = "c_secure_uid"
    monkeypatch.setattr(pt.http.cookiejar, "CookieJar", lambda: jar)
    opener = Mock()
    monkeypatch.setattr(pt.urllib.request, "build_opener", lambda handler: opener)
    responses = []
    for body in (b'<input name="imagestring"><input name="imagehash" value="hash">',
                 b"image", b"ok", b"logout.php"):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = body
        response.headers.get_content_type.return_value = "image/png"
        responses.append(response)
    opener.open.side_effect = responses
    ctx = {"data_dir": str(tmp_path), "params": {"pt_username": "u", "pt_password": "p"}}
    result = pt.handle_page_action("captcha", {}, ctx)
    assert "session=abc" not in str(result) and result["imagehash"] == "hash"
    jar.add_cookie_header.side_effect = lambda req: req.add_unredirected_header("Cookie", "c_secure_uid=123")
    login = pt.handle_page_action("login", {"imagestring": "xyz", "imagehash": "hash"}, ctx)
    assert login["ok"] and "c_secure_uid" not in str(login)
    assert opener.open.call_args_list[2].args[0].get_header("Cookie") == "session=abc"
    assert "captcha_session" not in pt._load_state(ctx)


def test_port_write_requires_confirmation():
    qb = Mock()
    qb.preferences.return_value = {"listen_port": 1234}
    assert not pt.guard_port({"listen_port_guard": 51413}, qb)["fixed"]
    qb.set_listen_port.assert_called_once_with(51413)
    qb.set_listen_port.reset_mock()
    assert not pt.guard_port({"listen_port_guard": "bad"}, qb)["fixed"]
    qb.set_listen_port.assert_not_called()
