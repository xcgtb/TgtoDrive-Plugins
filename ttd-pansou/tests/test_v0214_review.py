import importlib.util, io, json, pathlib
spec = importlib.util.spec_from_file_location(
    "pansou", pathlib.Path(__file__).parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

H1 = "0123456789abcdef0123456789abcdef01234567"
H2 = "89abcdef0123456789abcdef0123456789abcdef"
H3 = "fedcba9876543210fedcba9876543210fedcba98"

def _fake_upstream(monkeypatch, merged):
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    payload = json.dumps({"data": {"merged_by_type": merged}}).encode()
    monkeypatch.setattr(m.urllib.request, "urlopen",
                        lambda req, timeout=0: R(payload))

def test_magnet_dedup_by_xt(monkeypatch):
    # 三个不同哈希不同标题 -> 三条；同哈希不同 tracker -> 一条
    rows = [
        {"url": "magnet:?xt=urn:btih:%s&dn=A&tr=udp://t1" % H1, "note": "片A"},
        {"url": "magnet:?xt=urn:btih:%s&dn=B" % H2, "note": "片B"},
        {"url": "magnet:?xt=urn:btih:%s&dn=C" % H3, "note": "片C"},
        {"url": "magnet:?xt=urn:btih:%s&tr=udp://t2&dn=A2" % H1.upper(),
         "note": "片A 另一来源"},
    ]
    _fake_upstream(monkeypatch, {"magnet": rows})
    items = m._fetch_base("https://x.example", {}, "片", ["magnet"])
    assert len(items) == 3
    assert {i["title"] for i in items} == {"片A", "片B", "片C"}

def test_same_title_different_links_kept(monkeypatch):
    rows = [{"url": "https://115.com/s/aaa", "note": "同名片"},
            {"url": "https://115.com/s/bbb", "note": "同名片"},
            {"url": "https://115.com/s/aaa?password=<redacted>", "note": "同名片"}]
    _fake_upstream(monkeypatch, {"115": rows})
    items = m._fetch_base("https://x.example", {}, "片", ["115"])
    assert len(items) == 2

def test_dedup_key_protocols():
    assert m._dedup_key("magnet:?xt=urn:btih:%s&tr=x" % H1) == \
        m._dedup_key("magnet:?dn=y&xt=urn:btih:%s" % H1.upper())
    assert m._dedup_key("magnet:?xt=urn:btih:%s" % H1) != \
        m._dedup_key("magnet:?xt=urn:btih:%s" % H2)
    # 无 xt 的磁力保留原链，不误合并
    assert m._dedup_key("magnet:?dn=a") != m._dedup_key("magnet:?dn=b")
    # ED2K 同哈希同大小不同文件名合并，不同哈希不合并
    assert m._dedup_key("ed2k://|file|a.mkv|100|%s|/" % H1) == \
        m._dedup_key("ed2k://|file|b.mkv|100|%s|/" % H1.upper())
    assert m._dedup_key("ed2k://|file|a.mkv|100|%s|/" % H1) != \
        m._dedup_key("ed2k://|file|a.mkv|100|%s|/" % H2)
    # 分享只剥提取码，其余 query 区分不同资源
    assert m._dedup_key("https://115.com/s/abc?password=<redacted>") == \
        m._dedup_key("https://115.com/s/abc")
    assert m._dedup_key("https://x.example/s?id=1") != \
        m._dedup_key("https://x.example/s?id=2")

def _transfer(monkeypatch, receipt):
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(m.urllib.request, "urlopen",
                        lambda req, timeout=0: R(json.dumps(receipt).encode()))
    return m.handle_page_action(
        "transfer", {"url": "https://115.com/s/abc", "type": "115"},
        {"params": {"token": "t"}})

def test_receipt_failure_formats(monkeypatch):
    for receipt in ({"ok": False, "message": "失败"},
                    {"code": 500, "message": "失败"},
                    {"success": False, "message": "失败"},
                    {"error": "令牌失效"}):
        out = _transfer(monkeypatch, receipt)
        assert out.get("error") and not out.get("ok"), receipt

def test_receipt_success_and_unknown(monkeypatch):
    for receipt in ({"success": True}, {"ok": True}, {"code": 0},
                    {"code": 200, "data": {}}, {"data": {"id": 1}}):
        assert _transfer(monkeypatch, receipt).get("ok") is True, receipt
    out = _transfer(monkeypatch, {})
    assert "无法确认" in out["error"] and not out.get("ok")

def test_version():
    d = json.loads((pathlib.Path(__file__).parents[1] / "plugin.json").read_text())
    assert d["version"] == "0.2.17" and m.VERSION == "0.2.17"
