import importlib.util, pathlib, json
spec=importlib.util.spec_from_file_location("chase", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def test_guangya_bare_plus_password():
    assert m._normalize_share("https://www.guangyapan.com/s/abc?pwd=old&x=1","guangya","")==("https://www.guangyapan.com/s/abc?x=1","old")
    assert m._normalize_share("https://www.guangyapan.com/s/abc?password=old","guangya","new")==("https://www.guangyapan.com/s/abc","old")
    assert m._normalize_share("https://www.guangyapan.com/s/abc","guangya","xy12")==("https://www.guangyapan.com/s/abc","xy12")
    assert m._normalize_share("https://www.guangyapan.com/s/abc?code=old","光鸭","")==("https://www.guangyapan.com/s/abc","old")
def test_115_123_params_kept():
    u,c=m._normalize_share("https://115.com/s/abc","115","pw"); assert "password=pw" in u and c=="pw"
    u,c=m._normalize_share("https://123pan.com/s/abc","123","pw"); assert "pwd=pw" in u and c=="pw"
    assert m._normalize_share("magnet:?xt=1","guangya","")==("magnet:?xt=1","")
def test_unlock_second_line_code():
    assert m._unlock_url_code("https://www.guangyapan.com/s/abc\n提取码: xy12","")==("https://www.guangyapan.com/s/abc","xy12")
    assert m._unlock_url_code("https://www.guangyapan.com/s/abc\n提取码: xy12","zz99")[1]=="zz99"
def test_version():
    j=json.loads((pathlib.Path(__file__).parents[1]/"plugin.json").read_text())
    assert j["version"]=="1.10.45" and m.__version__=="1.10.45"
