import json, pathlib
root = pathlib.Path(__file__).parents[1]

def test_version():
    j = json.loads((root / 'plugin.json').read_text())
    assert (root / "README.md").read_text().splitlines()[0] == f"# 追更订阅 v{j['version']}"

def test_poster_click_opens_sub_history():
    js = (root / 'page.js').read_text()
    assert 'data-poster-sub="' in js
    assert "role=\"button\" tabindex=\"0\"" in js
    assert 'function openSubHistory(id)' in js
    assert "histSub = { id: x.id, title: x.title }" in js
    assert "root.querySelector('[data-tab=\"history\"]')" in js
    assert 'openSubHistory(Number(poster.dataset.posterSub))' in js
    assert "e.key === 'Enter'" in js

def test_history_filtered_by_sub_with_clear():
    js = (root / 'page.js').read_text()
    assert 'function histMatchesSub(it)' in js
    assert '.filter(histMatchesSub)' in js
    assert '(it.ledger || {}).subscription_id === histSub.id' in js
    assert 'st.titles.includes(histSub.title)' in js
    assert 'data-hist-clear' in js
    assert 'histSub = null' in js
    css = (root / 'page.css').read_text()
    assert '.cd-poster[data-poster-sub]{cursor:pointer}' in css

def test_only_that_title_and_renamed():
    js = (root / 'page.js').read_text()
    html = (root / 'page.html').read_text()
    assert 'data-tab="history">追更记录<' in html
    assert '运行记录' not in js and '运行记录' not in html
    assert 'st.titles.includes(histSub.title)' in js
    assert 'r.title === onlyTitle' in js  # 多部同轮只留该部行
    assert "n.includes('《' + onlyTitle + '》')" in js

def test_grouped_by_title_rounds_merged():
    js = (root / 'page.js').read_text()
    assert 'function mergeHistRounds(items)' in js
    assert 'function expandHistByTitle(items)' in js
    assert 'mergedBody' in js and '追更+本体' not in js
    assert 'cd-hist-group' in js
    assert 'winStart' in js and 'slots.has(slot)' in js  # 只并入本轮窗口、每轮每剧一份，不串轮
