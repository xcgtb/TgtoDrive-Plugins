import json, pathlib, subprocess
ROOT = pathlib.Path(__file__).resolve().parent.parent

def classify(cases):
    s = (ROOT / "page.js").read_text()
    fn = s[s.index("function classify"):s.index("var kindBtns")]
    js = fn + f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map(classify)))"
    return json.loads(subprocess.check_output(["node", "-e", js], text=True))

def test_classify():
    cases = ["广州风云 S01E15", "某剧 第12集", "第二季 全30集", "[001-050TV]",
             "沙丘2 电影 2160p", "某动画 剧场版", "金色 1080p", "更新至24集"]
    assert classify(cases) == ["tv","tv","tv","tv","movie","movie","unknown","tv"]

def test_ui():
    html = (ROOT / "page.html").read_text()
    js = (ROOT / "page.js").read_text()
    for k in ["all", "movie", "tv", "unknown"]:
        assert f'data-k="{k}"' in html
    assert "renderItems" in js and "updateKindCounts" in js
    version = json.loads((ROOT / "plugin.json").read_text())["version"]
    assert (ROOT / "README.md").read_text().splitlines()[0] == f"# 盘搜 PanSou v{version}"
