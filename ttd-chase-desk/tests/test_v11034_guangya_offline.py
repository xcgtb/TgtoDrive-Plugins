import importlib.util, json, pathlib
spec=importlib.util.spec_from_file_location("chase", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_version():
    j=json.loads((pathlib.Path(__file__).parents[1]/"plugin.json").read_text())
    assert m.__version__ == j["version"]
def test_juying_offline_guangya():
    # 聚影入池用 _offline_target_ok：磁力/ED2K 均可光鸭，115 不变
    assert m._offline_target_ok("magnet:?xt=1","guangya")
    assert m._offline_target_ok("ed2k://|file|x|","guangya")
    assert m._offline_target_ok("magnet:?xt=1","115")
    assert m._offline_target_ok("ed2k://|file|x|","115")
    assert not m._offline_target_ok("ed2k://|file|x|","123")
def test_haven_offline_guangya():
    ed={"provider":"115","remark":"ED2K离线到115"}
    mg={"provider":"115","remark":"磁力离线到115"}
    assert m._haven_offline_row(ed) and m._haven_offline_kind(ed)=="ed2k"
    assert m._haven_offline_row(mg) and m._haven_offline_kind(mg)=="magnet"
    for row in (ed,mg):
        assert m._haven_offline_target_ok(row,"guangya")
        assert m._haven_offline_target_ok(row,"115")
    assert not m._haven_offline_target_ok(ed,"123")
    assert m._haven_offline_target_ok(mg,"123")
    # 字段在时优先
    assert m._haven_offline_kind({"resource_type":"ed2k"})=="ed2k"
    assert not m._haven_offline_row({"provider":"115","remark":"4K"})
def test_no_hardcoded_115_offline():
    src=(pathlib.Path(__file__).parents[1]/"plugin.py").read_text()
    assert "target != '115'" not in src
    assert "'provider': '115', 'link': url" not in src
    assert "'provider': target, 'link': url" in src
def test_123_unified():
    # 本体 preview 实测：磁力 supported_targets 含123，ED2K 不含
    assert m._offline_target_ok("magnet:?xt=1","123")
    assert not m._offline_target_ok("ed2k://|file|x|","123")
    mg={"provider":"115","remark":"磁力离线到115"}
    ed={"provider":"115","remark":"ED2K离线到115"}
    assert m._haven_offline_target_ok(mg,"123")
    assert not m._haven_offline_target_ok(ed,"123")
    assert not m._haven_offline_target_ok({"remark":"离线到115"},"123")
def test_juying_123_share():
    assert m._juying_provider({"provider":"123","url":"https://www.123pan.com/s/x"})[0]=="123"
    assert m._juying_provider({"url":"https://www.123pan.com/s/x.html"})[0]=="123"
    assert m._juying_provider({"url":"https://www.115.com/s/x"})[0]=="115"
