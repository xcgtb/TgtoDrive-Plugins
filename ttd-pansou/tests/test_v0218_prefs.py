import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
def test_prefs_memory_removed():
    # v0.2.23 起来源/筛选选择不再本地记忆（v0.2.18 的记忆已去掉）
    js = (ROOT / "page.js").read_text()
    html = (ROOT / "page.html").read_text()
    assert "savedPrefs" not in js and "savePrefs" not in js
    assert "localStorage.removeItem('ttd-pansou-prefs-v1')" in js
    assert "var kindFilter = 'all'" in js  # 电影/剧集每次默认全部
    assert "记住" not in html
    version = json.loads((ROOT / "plugin.json").read_text())["version"]
    assert (ROOT / "README.md").read_text().splitlines()[0] == f"# 盘搜 PanSou v{version}"
def test_no_grid():
    css = (ROOT / "page.css").read_text()
    assert "border-left:1px solid var(--ps-line)" not in css
    assert ".ps-filters" in css
