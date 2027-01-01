"""50 部追更，使用本地模拟接口，无真实账号或网盘调用。"""
import json
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import Future
from unittest.mock import patch

import pytest
from test_v11021_antiloop import plugin as m, sub, re0, FakeResp


@pytest.fixture
def host(tmp_path, monkeypatch):
    subs = [sub(id=i, tmdb_id=i, title='剧%02d' % i) for i in range(1, 51)]
    state = dict(runs=[], done=[], rows=[], now=time.time(), delay=0, density=0)
    ctx = {'data_dir': str(tmp_path)}
    params = dict(token='mock', manual_force=True, hdhaven_enabled=False,
                  juying_enabled=False, pansou_enabled=False)

    def req(r, timeout=None):
        path = urllib.parse.urlsplit(r.full_url).path
        out = {'success': True, 'data': []}
        if path.endswith('/subscriptions'):
            out['data'] = subs
        elif path.endswith('/run'):
            sid = int(path.split('/')[-2])
            state['runs'].append(sid)
            state['now'] += state['delay']
            for j in range(state['density']):
                row = re0(sid*1000+j, 1, episode_start=1, price=1)
                row['subscription_id'] = sid
                state['rows'].insert(0, row)
        elif path.endswith('/candidates'):
            # 本体不支持 subscription_id，模拟新候选挤掉旧窗口。
            out['data'] = state['rows'][:300]
        elif path.endswith('/transfer'):
            state['done'].append(json.loads(r.data)['candidate_item_id']//1000)
            out['message'] = '已转存'
        return FakeResp(json.dumps(out).encode())

    monkeypatch.setattr(urllib.request, 'urlopen', req)
    monkeypatch.setattr(m, '_tmdb_direct', lambda *_: None)
    monkeypatch.setattr(m, '_STRM_BASES', (tmp_path/'empty',))
    monkeypatch.setattr(time, 'time', lambda: state['now'])
    return state, params, ctx


@pytest.mark.parametrize('density', [10, 40])
def test_rolling_window(host, density):
    state, params, ctx = host
    state['density'] = density
    m.chase_fix(params, ctx)
    assert sorted(state['done']) == list(range(1, 51))


@pytest.mark.parametrize('manual', [True, False])
def test_resume_only_unissued_runs(host, manual):
    state, params, ctx = host
    state['delay'] = 1
    m.chase_fix(params, ctx)
    assert state['runs'] == list(range(1, 31))
    state['now'] += 300
    params['manual_force'] = manual
    m.chase_fix(params, ctx)
    assert state['runs'] == list(range(1, 51))


def test_partial_source_timeout_does_not_discard_success(host, monkeypatch):
    state, params, ctx = host
    params['juying_enabled'] = True
    calls = []

    def fetch(p, context, subs, req, manual):
        calls.append(list(subs))
        for sid in subs:
            if len(calls) == 1 and sid > 24:
                raise TimeoutError()
            p['_partial'][sid] = {'rows': []}
        return p['_partial']

    monkeypatch.setattr(m, '_juying_fetch', fetch)
    first = m.chase_fix(params, ctx)
    assert first.count('来源聚影') == 24
    assert first.count('查询超时') == 26
    params['manual_force'] = False
    state['now'] += 300
    m.chase_fix(params, ctx)
    assert calls[1] == list(range(25, 51))
    assert len(state['runs']) == 50


def test_late_return_cannot_change_result():
    rows = {1: {'rows': [1]}}
    future, closed = Future(), threading.Event()
    snapshot = m._collect_search({'pansou': (future, rows, closed)},
                                 {'pansou': [1, 2]}, 0, [])
    rows[2] = {'rows': [2]}
    assert closed.is_set()
    assert snapshot['pansou'][1]['rows'] == [1]
    assert snapshot['pansou'][2]['resume']


def test_saturated_or_ignored_filter_requires_reconciliation():
    mixed = [dict(id=i, subscription_id=i % 2) for i in range(300)]

    def req(path):
        return {'data': mixed if 'subscription_id=1' not in path else [mixed[1]]}

    _, missing = m._round_candidates(req, [1, 2])
    assert missing == {2}


def test_large_empty_page_is_one_read():
    with patch.object(m, '_page_req', return_value={'data': []}) as req:
        assert not m._candidates_for_subs({}, [{'id': i} for i in range(50)])
    assert req.call_count == 1


def test_history_keeps_all_stats(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    text = '\n'.join('聚影·《剧%d》→115：来源聚影，候选1条，最新第1集，已有0，'
                     '0分；无新集，跳过：%s' % (i, 'x'*150) for i in range(50))
    m._record_history(ctx, text, run_id='demo')
    rows = m._read_history_rows(m._history_path(ctx))
    assert len(rows[0]['message']) == 8000
    assert m._history_items(rows, [], [], {})[0]['stats']['candidates'] == 50


def test_tmdb_batch_preserves_other_writer(tmp_path):
    path = tmp_path/'chase_tmdb.json'
    m._merge_tmdb_cache(path, {'tv:1': {'at': 2}})
    m._merge_tmdb_cache(path, {'tv:1': {'at': 1}, 'tv:2': {'at': 3}})
    assert json.loads(path.read_text()) == {'tv:1': {'at': 2}, 'tv:2': {'at': 3}}
