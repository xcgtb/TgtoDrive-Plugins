import importlib.util, json, pathlib
spec=importlib.util.spec_from_file_location("chase", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_default_off():
    assert m._offline_on({}) is False
    assert m._offline_on({"offline_enabled": True}) is True
    j=json.loads((pathlib.Path(__file__).parents[1]/"plugin.json").read_text())
    inp=[i for i in j["inputs"] if i["name"]=="offline_enabled"][0]
    assert inp["default"] is False and j["version"]=="1.10.29"
def test_share_before_offline_same_ep():
    info={"season":1,"start":1,"end":5,"is_complete":False}
    assert m._pool_key(1,info,0,{},offline=False) < m._pool_key(1,info,0,{},offline=True)
    newer={"season":1,"start":1,"end":6,"is_complete":False}
    assert m._pool_key(1,newer,0,{},offline=True) < m._pool_key(1,info,0,{},offline=False)
def test_offline_row():
    assert m._is_offline_row({"share_url":"magnet:?xt=1"})
    assert m._is_offline_row({"remark":"ED2K离线到115"})
    assert not m._is_offline_row({"share_url":"https://115.com/s/x"})
