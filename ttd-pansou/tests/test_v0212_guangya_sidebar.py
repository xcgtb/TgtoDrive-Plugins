import importlib.util, pathlib, json
spec=importlib.util.spec_from_file_location("pansou", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_sidebar_search_normalizes(monkeypatch):
    rows=[{"title":"x","url":"https://www.guangyapan.com/s/abc?pwd=xy12","type":"guangya","remark":"光鸭","_coll":False,"_gb":1},
          {"title":"y","url":"https://115.com/s/abc","type":"115","password":"pw","remark":"115","_coll":False,"_gb":1}]
    monkeypatch.setattr(m,"_fetch",lambda *a,**k:[dict(r) for r in rows])
    out=m.handle_page_action("search",{"kw":"x"}, {"params":{}})["items"]
    assert out[0]["url"]=="https://www.guangyapan.com/s/abc" and out[0]["password"]=="xy12"
    assert "password=pw" in out[1]["url"]
def test_version():
    d=json.loads((pathlib.Path(__file__).parents[1]/"plugin.json").read_text())
    assert d["version"]=="0.2.14" and m.VERSION=="0.2.14"
