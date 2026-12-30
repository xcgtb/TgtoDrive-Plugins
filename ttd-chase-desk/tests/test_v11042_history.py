import importlib.util, json, pathlib
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

def test_version():
    j = json.loads((root / "plugin.json").read_text())
    assert mod.__version__ == j["version"]
    assert (root / "README.md").read_text().splitlines()[0] == f"# 追更订阅 v{j['version']}"

def test_run_stats():
    msg = ('追更完成：\nRe0·《广州风云》→115 网盘：来源Re0，候选17条，'
           '最新S01E28，已有S01E28，上限10分；无新集，跳过：已有同集×17\n'
           '栖影·《广州风云》→115 网盘：来源栖影，候选5条，最新S01E29，'
           '已有S01E28；栖影已转存S01E29，8分：已转存\n'
           '聚影联动已关闭，跳过')
    st = mod._run_stats(msg)
    assert st['candidates'] == 22 and st['transferred'] == 1
    assert st['points_spent'] == 8 and st['skipped'] >= 2
    assert st['sources'] == ['Re0', '栖影', '聚影']
    kinds = [x['kind'] for x in st['segments']]
    assert '转存' in kinds and '跳过' in kinds

def test_items_merged_desc_category():
    rows = [{'at': 100, 'message': '追更完成：\n无候选，跳过'}]
    body = [{'started_at': '2026-12-29T10:00:00+08:00', 'status': 'success',
             'title': '广州风云', 'message': 'ok', 'selected_count': 3,
             'transferred_count': 1, 'trigger_type': 'scheduled',
             'details': [{'status_raw': 'transferred', 'points_num': 4,
                          'source': 'Re0'},
                         {'status_raw': 'skipped', 'points_num': 0,
                          'source': 'Re0'}]}]
    ledger = [{'at': 9999999999, 'target': '115', 'points': 8,
               'transferred': True, 'subscription_id': 26}]
    items = mod._history_items(rows, ledger, body, {26: '广州风云'})
    assert [x['category'] for x in items] == ['栖影解锁', '本体检查', '追更检查']
    assert items[1]['stats']['points_spent'] == 4
    assert items[1]['stats']['skipped'] == 1 and items[1]['changed']
    assert not items[2]['changed']

def test_cand_detail_rich():
    c = {'status': 'skipped', 'candidate': {
        'source': 'hdhive', 'season': 1, 'episode_start': 1,
        'episode_end': 28, 'is_complete': False, 'unlock_points': 8,
        'target_provider': '115', 'provider': '115',
        'technical_tags': ['2160p', '杜比视界'], 'size': '128.08G',
        'sharer': '某人', 'remark': '4K WEB-DL', 'title': '广州风云'}}
    d = mod._cand_detail(c)
    assert d['source'] == 'Re0' and d['points_num'] == 8
    assert '2160p' in d['quality'] and d['size'].endswith('GB')
    assert d['sharer'] == '某人' and d['status_raw'] == 'skipped'

def test_frontend_merged():
    js = (root/'page.js').read_text(); css = (root/'page.css').read_text()
    assert 'data-hist-filter' in js and 'cd-table' in js
    assert '分' in js and '本体订阅检查记录' not in js
    assert 'cd-hist-filters' in css and 'cd-table' in css

def test_due_status_hint_and_frontend():
    import tempfile, time, json as _json
    orig_req, orig_guard = mod._page_req, mod._enforce_guard
    subs = [{'id': 26, 'title': '广州风云', 'enabled': True,
             'interval_minutes': 360}]
    mod._page_req = lambda *a, **k: {'data': subs}
    mod._enforce_guard = lambda raw, patch, ctx: raw
    try:
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / 'chase_state.json'
            p.write_text(_json.dumps(
                {'last_check': {'26': int(time.time()) - 600}}))
            due, hint = mod._due_status({}, {'data_dir': td})
            assert due == 0 and '暂无到期订阅' in hint
            assert '广州风云' in hint and '立即检查' in hint
            p.write_text(_json.dumps(
                {'last_check': {'26': int(time.time()) - 400 * 60}}))
            due, hint = mod._due_status({}, {'data_dir': td})
            assert due == 1 and hint == ''
    finally:
        mod._page_req, mod._enforce_guard = orig_req, orig_guard
    js = (root/'page.js').read_text()
    assert '检查请求超时' in js
    src = (root/'plugin.py').read_text()
    assert '_submit_all' in src

def test_poster_retry():
    js = (root/'page.js').read_text()
    assert 'data-poster' in js and "posterSrc(u, 'w342')" in js  # v1.10.89 海报 w342 首图
    css=(root/'page.css').read_text()
    assert 'aspect-ratio:2/3' in css and 'minmax(174px,1fr)' in css
    assert 'fetchpriority="low"' not in js
