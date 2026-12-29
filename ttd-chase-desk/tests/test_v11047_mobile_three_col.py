import json, pathlib
root=pathlib.Path(__file__).parents[1]

def test_version():
    j=json.loads((root/'plugin.json').read_text())
    assert j['version']=='1.10.63'
    assert (root/'README.md').read_text().startswith('# 追更订阅 v1.10.63')

def test_mobile_posters_three_columns():
    css=(root/'page.css').read_text()
    tail=css.split('v1.10.47 手机海报缩小三列')[1]
    assert '@media(max-width:640px)' in tail
    assert '.cd-grid{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}' in tail
    assert '.cd-card-actions .cd-btn[data-act="check"]{flex:1 1 100%}' in tail
    assert '.cd-title{display:block;font-size:13px' in tail
    assert '.cd-state{top:6px;left:6px' in tail
