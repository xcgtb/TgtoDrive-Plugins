"""v0.2.23 P1#4：错误回执不得误报已提交，HTTP 错误不裸抛。"""
import importlib.util, io, json, pathlib, urllib.error
spec = importlib.util.spec_from_file_location(
    "pansou", pathlib.Path(__file__).parents[1] / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


def _transfer(monkeypatch, receipt=None, exc=None, raw=None):
    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake(req, timeout=0):
        if exc is not None:
            raise exc(req)
        return R(raw if raw is not None else json.dumps(receipt).encode())
    monkeypatch.setattr(m.urllib.request, "urlopen", fake)
    return m.handle_page_action(
        "transfer", {"url": "https://115.com/s/abc", "type": "115"},
        {"params": {"token": "t"}})


def test_error_receipt_with_data_not_success(monkeypatch):
    for receipt in ({"error": "转存失败", "data": {"id": 1}},
                    {"success": True, "error": "部分失败", "data": {"id": 1}},
                    {"status": "error", "message": "失败", "data": {}},
                    {"state": False, "message": "失败", "data": {}},
                    {"data": {"success": False, "message": "内层失败"}},
                    {"code": 500, "data": {"id": 1}}):
        out = _transfer(monkeypatch, receipt)
        assert out.get("error") and not out.get("ok"), receipt


def test_http_error_receipt_returns_error(monkeypatch):
    def exc(req):
        return urllib.error.HTTPError(
            req.full_url, 401, "Unauthorized", {},
            io.BytesIO(json.dumps({"message": "令牌失效"}).encode()))
    out = _transfer(monkeypatch, exc=exc)
    assert "令牌失效" in out["error"] and not out.get("ok")


def test_non_json_receipt_unknown_not_success(monkeypatch):
    out = _transfer(monkeypatch, raw=b"<html>ok</html>")
    assert "无法确认" in out["error"] and not out.get("ok")


def test_uncertain_distinct_from_confirmed_failure(monkeypatch):
    for receipt in ({}, {"data": {}}, None):
        assert _transfer(monkeypatch, receipt).get("uncertain") is True
    for status in (408, 502, 504):
        def error(req):
            return urllib.error.HTTPError(req.full_url, status, "timeout", {}, io.BytesIO(b"{}"))
        assert _transfer(monkeypatch, exc=error)["uncertain"] is True
    out = _transfer(monkeypatch, {"ok": False, "message": "拒绝"})
    assert out["error"] == "拒绝" and not out.get("uncertain")


def test_success_receipt_still_ok(monkeypatch):
    for receipt in ({"success": True, "data": {"id": 1}},
                    {"code": 0, "data": {}}, {"status": "ok"}):
        assert _transfer(monkeypatch, receipt).get("ok") is True, receipt


def test_empty_or_negative_receipts_cannot_confirm_transfer(monkeypatch):
    for receipt in ({"code": False}, {"status": False}, {"data": False},
                    {"data": {}}, {"data": {"status": False, "id": 1}},
                    {"data": [], "code": ""}):
        out = _transfer(monkeypatch, receipt)
        assert out.get("error") and not out.get("ok"), receipt


def test_explore_filter_applies_before_result_limit(monkeypatch):
    def fetch(base, params, kw, types, context):
        rows = [{"type": "115", "url": "https://115.com/s/%s" % i}
                for i in range(60)] if "115" in types else []
        rows.append({"type": "magnet", "url": "magnet:?xt=urn:btih:" + "a"*40})
        return rows[:60]
    monkeypatch.setattr(m, "_fetch_base", fetch)
    out = m.search_resources({"title": "电影", "provider": "magnet"}, {}, {})
    assert len(out["items"]) == 1
    assert out["items"][0]["link"] == out["items"][0]["url"]
