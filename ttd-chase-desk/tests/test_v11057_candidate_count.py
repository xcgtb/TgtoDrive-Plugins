import importlib.util, json, pathlib, subprocess
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("chase", root / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
js = (root / "page.js").read_text()
src = (root / "plugin.py").read_text()

def test_version():
    j = json.loads((root / "plugin.json").read_text())
    assert j["version"] == "1.10.57" and m.__version__ == "1.10.57"
    assert (root / "README.md").read_text().startswith("# 追更订阅 v1.10.57")

def test_rounds_not_merged_candidates_not_summed():
    # 1分钟连查3轮，每轮候选60，显示不能累加成180
    assert "(a.candidates || 0) + (b.candidates || 0)" not in js
    assert "seenIds" in js
    start = js.index("function histAt")
    end = js.index("function expandHistByTitle")
    snippet = "let data={subs:[]}; let histSub=null;\n" + js[start:end] + """
const mk=(id,at)=>({kind:'chase',id,at,changed:false,
  stats:{titles:['广州风云'],candidates:60,rows:[{title:'广州风云',candidates:60}]}});
const out=mergeHistRounds([mk('a',1000),mk('b',1030),mk('c',1060),mk('c',1060)]);
console.log(JSON.stringify(out.map(x=>[x.id,x.stats.candidates,x.stats.rows.length])));
"""
    r = subprocess.run(["node", "-e", snippet], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [["c", 60, 1], ["b", 60, 1], ["a", 60, 1]]

def test_timeout_not_pretend_checked_all():
    msg = ("追更完成：\nRe0·《广州风云》→115网盘：来源Re0，候选37条，"
           "最新S01第20集，已有S01第30集，上限10分；无新集，跳过：已有同集\n"
           "盘搜查询超时，已跳过该路")
    st = m._run_stats(msg)
    assert "未查全" in st["summary"] and st["failed"] >= 1
    assert any("查询超时" in n for n in st["notes"])

def test_manual_check_bypasses_candidate_cache():
    # 手动检查不复用盘搜/聚影/栖影候选缓存，新集不被缓存挡住
    assert "900 if manual" not in src
    assert src.count("if not manual and hit.get('rows') is not None") == 2
    assert "手动检查不复用栖影缓存" in src

if __name__ == "__main__":
    test_version(); test_rounds_not_merged_candidates_not_summed()
    test_timeout_not_pretend_checked_all()
    test_manual_check_bypasses_candidate_cache()
    print("candidate count ok")
