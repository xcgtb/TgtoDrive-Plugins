import importlib.util, json, pathlib, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('chase', ROOT / 'plugin.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
MSG = ('Re0·《测试剧》→115：候选3条 最新E12 已有E11；Re0已转存E12 3分（实扣，x）\n'
       '栖影·《测试剧》→115：候选2条 最新E12 已有E12；无新集')
def test_structured_events_stored():
    with tempfile.TemporaryDirectory() as d:
        ctx = {'data_dir': d}
        mod._record_history(ctx, MSG, run_id='r1')
        rows = json.loads((pathlib.Path(d) / 'chase_history.json').read_text())
        assert rows[0]['events'][0]['title'] == '测试剧'
        assert rows[0]['events'][0]['points_actual'] == 3
        assert rows[0]['stats']['actual_spent'] == 3
        assert '实扣3分' in rows[0]['stats']['summary']
def test_unconfirmed_points_not_listed():
    st = mod._run_stats('栖影·《测试剧》→115：候选2条 最新E12 已有E11；栖影已转存E12 5分 分享者甲 已有E11')
    assert '实扣待确认' in st['summary'] and '5分' not in st['summary']
def test_frontend_cards_no_ledger_tab():
    js = (ROOT / 'page.js').read_text(); css = (ROOT / 'page.css').read_text()
    assert '资源账本' not in js and 'cd-hist-cards' in js
    assert "['done', '有转存']" in js and "['attention', '失败']" in js
    assert '预计 ' not in js.split('function histDetail')[1].split('function historyOutcome')[0]
    assert 'repeat(2,minmax(0,1fr))' in css
