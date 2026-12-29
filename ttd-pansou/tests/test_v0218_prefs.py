import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
def test_prefs_restore():
    js = (ROOT / "page.js").read_text()
    assert "savedPrefs.types.indexOf(b.dataset.t)" in js
    assert "savedPrefs.kind" in js
    assert js.count("savePrefs()") >= 3  # 定义外：来源点击 + 类型点击
    assert json.loads((ROOT / "plugin.json").read_text())["version"] == "0.2.19"
def test_no_grid():
    css = (ROOT / "page.css").read_text()
    assert "border-left:1px solid var(--ps-line)" not in css
    assert ".ps-filters" in css
