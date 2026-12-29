import json, pathlib
root=pathlib.Path(__file__).resolve().parents[1]
def test_page_assets_complete():
    j=json.loads((root/"plugin.json").read_text())
    assert j["version"]=="1.10.53"
    sb=j["sidebar"][0]
    for k in ("page_html","page_js","page_css"):
        f=root/sb[k]
        assert f.stat().st_size>500, (k, f.stat().st_size)
    assert 'id="cd-main"' in (root/"page.html").read_text()
    assert (root/"README.md").read_text().startswith("# 追更订阅 v1.10.53")
