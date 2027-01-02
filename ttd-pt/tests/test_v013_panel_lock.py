import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import plugin

ROOT = pathlib.Path(__file__).resolve().parents[1]

def test_version():
    import json
    assert plugin.VERSION == json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))["version"]

def test_page_serializes_calls_no_concurrent_status():
    js = (ROOT / "page.js").read_text()
    assert "TTD.call('status'" not in js
    assert "chain = chain.then(run, run)" in js
    assert "正在运行|409" in js
    assert js.count("TTD.call") == 2  # only inside queued call()

def test_login_not_ip_bound():
    f = plugin.build_login_fields({"pt_username": "u", "pt_password": "p"})
    assert f["securelogin"] == "no" and f["ssl"] == "no"

def test_pt_get_retries(monkeypatch):
    calls = []
    class R:
        headers = type("H", (), {"get_content_type": lambda s: "text/html"})()
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def read(self): return b"ok"
    def flaky(req, timeout=0):
        calls.append(1)
        if len(calls) < 3:
            raise OSError("SSL EOF")
        return R()
    monkeypatch.setattr(plugin.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(plugin.time, "sleep", lambda s: None)
    raw, _ = plugin._pt_get({"pt_base": "https://x.example"}, "/index.php")
    assert raw == b"ok" and len(calls) == 3
