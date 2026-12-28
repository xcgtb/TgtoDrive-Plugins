import importlib.util, pathlib
spec=importlib.util.spec_from_file_location("pansou", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_code():
    assert m._share_url_with_code("https://www.123pan.com/s/abc.html","123","xy12").endswith("pwd=xy12")
    assert "pwd=old" in m._share_url_with_code("https://www.123pan.com/s/abc.html?pwd=old","123","new")
    assert m._share_url_with_code("https://115.com/s/abc","115","xy").endswith("password=xy")
def test_search_123(monkeypatch):
    rows=[{"title":"x","url":"https://www.123pan.com/s/abc.html","type":"123","password":"xy12","remark":"123"},
          {"title":"y","url":"magnet:?xt=1","type":"magnet","remark":"磁力"}]
    monkeypatch.setattr(m,"_fetch",lambda *a,**k:[dict(r) for r in rows])
    out=m.search_resources({"title":"x","provider":"123"},{},None)["items"]
    assert len(out)==1 and out[0]["provider"]=="123" and out[0]["resource_type"]=="123"
    assert out[0]["url"].endswith("pwd=xy12")
    out=m.search_resources({"title":"x"},{},None)["items"]
    assert out[1]["resource_type"]=="magnet" and out[1]["link_type"]=="offline"
