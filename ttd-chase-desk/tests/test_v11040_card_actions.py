import json, pathlib
root=pathlib.Path(__file__).parents[1]
def test_version():
    j=json.loads((root/"plugin.json").read_text())
    assert j["version"]=="1.10.66"
    assert (root/"README.md").read_text().startswith("# 追更订阅 v1.10.66")
def test_card_actions_no_wrap():
    css=(root/"page.css").read_text()
    assert ".cd-card-actions{flex-wrap:nowrap;gap:6px}" in css
    assert "white-space:nowrap" in css.split("v1.10.40 海报卡按钮")[1]
    assert '.cd-card-actions .cd-btn[data-act="check"]{flex:1.6 1 0}' in css
    assert ".cd-more-wrap{flex:none}" in css
    assert ".cd-badge{white-space:normal" in css
