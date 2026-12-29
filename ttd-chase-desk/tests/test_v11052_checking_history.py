import importlib.util, json, pathlib, tempfile
root = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_version():
    j = json.loads((root / 'plugin.json').read_text())
    assert j['version'] == '1.10.52' and m.__version__ == '1.10.52'
    assert (root / 'README.md').read_text().startswith('# 追更订阅 v1.10.52')

def test_running_then_update_no_dup():
    with tempfile.TemporaryDirectory() as d:
        ctx = {'data_dir': d}
        rid = m._record_history(ctx, '全部检查中：《广州风云》', status='running')
        rows = json.loads((pathlib.Path(d) / 'chase_history.json').read_text())
        assert len(rows) == 1 and rows[0]['status'] == 'running'
        items = m._history_items(rows, [], [], {})
        assert items[0]['status'] == 'running' and items[0]['changed']
        m._record_history(ctx, '《广州风云》无新集', run_id=rid)
        rows = json.loads((pathlib.Path(d) / 'chase_history.json').read_text())
        assert len(rows) == 1 and rows[0]['status'] == 'done'
        assert '无新集' in rows[0]['message']

def test_frontend_poll():
    js = (root / 'page.js').read_text()
    assert 'pollHistorySoon' in js and "it.status === 'running'" in js
    assert '检查中，正在查四路来源' in js
    src = (root / 'plugin.py').read_text()
    assert src.count("status='running'") >= 2
    assert "_history_run_id" in src
