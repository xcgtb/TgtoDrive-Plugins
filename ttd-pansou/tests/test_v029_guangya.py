import importlib.util, pathlib, json
spec=importlib.util.spec_from_file_location("pansou", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_code():
    assert m._normalize_share("https://www.guangyapan.com/s/abc","guangya","xy12")==("https://www.guangyapan.com/s/abc","xy12")
    assert m._normalize_share("https://www.guangyapan.com/s/abc?pwd=old","guangya","")==("https://www.guangyapan.com/s/abc","old")
def test_types_and_search(monkeypatch):
    assert "guangya" in m._types({})
    assert "guangya" not in m._types({"enable_guangya":False})
    rows=[{"title":"x","url":"https://www.guangyapan.com/s/abc","type":"guangya","password":"xy12","remark":"光鸭"},
          {"title":"y","url":"https://115.com/s/abc","type":"115","remark":"115"}]
    monkeypatch.setattr(m,"_fetch",lambda *a,**k:[dict(r) for r in rows])
    out=m.search_resources({"title":"x","provider":"guangya"},{},None)["items"]
    assert len(out)==1 and out[0]["provider"]=="guangya" and out[0]["resource_type"]=="guangya"
    assert out[0]["url"]=="https://www.guangyapan.com/s/abc" and out[0]["password"]=="xy12"
def test_manifest():
    d=json.loads((pathlib.Path(__file__).parents[1]/"plugin.json").read_text())
    assert m.VERSION == d["version"]
    assert any(i["name"]=="enable_guangya" and i["default"] is True for i in d["inputs"])
