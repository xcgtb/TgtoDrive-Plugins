import importlib.util, json, pathlib, tempfile, time
root = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_version():
    j = json.loads((root / 'plugin.json').read_text())
    assert j['version'] == '1.10.63' and m.__version__ == '1.10.63'
    assert (root / 'README.md').read_text().startswith('# 追更订阅 v1.10.63')

def test_expire_over_5min_only():
    now = int(time.time())
    rows = [
        {'id': 'old', 'at': now - 301, 'status': 'running', 'message': '《广州风云》检查中'},
        {'id': 'new', 'at': now - 299, 'status': 'running', 'message': '检查中'},
        {'id': 'done', 'at': now - 9999, 'status': 'done', 'message': '无新集'},
    ]
    assert m._expire_stale_running(rows, now=now)
    assert rows[0]['status'] == 'failed' and rows[0]['timed_out']
    assert '已中断' in rows[0]['message'] and '广州风云' in rows[0]['message']
    assert rows[1]['status'] == 'running'
    assert rows[2]['status'] == 'done'
    assert not m._expire_stale_running(rows, now=now)

def test_history_file_expires_and_saves():
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / 'chase_history.json'
        p.write_text(json.dumps([{'id': 'x', 'at': int(time.time()) - 3600,
            'status': 'running', 'message': '全部检查中：《广州风云》'}]))
        m._expire_stale_history({'data_dir': d})
        rows = json.loads(p.read_text())
        assert rows[0]['status'] == 'failed' and '请重新检查' in rows[0]['message']

def test_frontend_failed_summary():
    js = (root / 'page.js').read_text()
    assert '检查失败 · 已中断，请重新检查' in js

def test_checking_text_dynamic_sources():
    assert m._enabled_sources({}) == ['Re0', '栖影', '盘搜']
    assert m._checking_text({}) == '正在查3路来源（Re0/栖影/盘搜）…'
    assert m._checking_text({'juying_enabled': True}) == '正在查4路来源（Re0/栖影/盘搜/聚影）…'
    assert m._checking_text({'hdhaven_enabled': False, 'pansou_enabled': False}) == '正在查1路来源（Re0）…'
    src = (root / 'plugin.py').read_text()
    assert '正在查四路来源' not in src
    js = (root / 'page.js').read_text()
    assert '四路来源' not in js and '路来源（' in js

def test_source_and_lock_timeout_guards():
    src = (root / 'plugin.py').read_text()
    assert 'timeout=30' in src and '_deadline = _t2.time() + 90' in src
    assert '_ALL_CHECK_STARTED' in src and '_CHECK_STARTED' in src
    assert '旧线程超5分钟视为中断，换锁放行' in src
