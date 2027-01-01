"""隔离回归，所有请求、转存和取消订阅均用模拟数据。"""
import importlib.util
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('chase_v205', ROOT / 'plugin.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def sub(sid=1):
    return dict(id=sid, title=f'模拟{sid}', enabled=True, tmdb_id=sid,
                media_type='tv', target_provider='115', preferences={'max_points': 8})


def test_save_reopen_and_timer(tmp_path):
    old = dict(enabled=True, token='local', complete_auto_stop=True,
               offline_enabled=True, re0_max_points=8, juying_max_points=6,
               hdhaven_global_max_points=3)
    ctx = {'data_dir': str(tmp_path / 'data'), 'params': old}
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'params': old, 'other': 2}), encoding='utf-8-sig')
    with patch.object(m, 'ensure_detail'):
        m.handle_page_action('save_settings', {
            'offline_enabled': False, 'complete_auto_stop': False,
            're0_max_points': 0, 'juying_max_points': ''}, ctx)
    saved = m.handle_page_action('get_settings', {}, ctx)['settings']
    assert saved['complete_auto_stop'] is False and saved['offline_enabled'] is False
    assert saved['re0_max_points'] == 0 and saved['juying_max_points'] is None
    assert saved['hdhaven_global_max_points'] == 3 and 'token' not in saved
    assert json.loads(path.read_text(encoding='utf8'))['other'] == 2
    assert not m._merged_params(old, ctx)['complete_auto_stop']
    path.write_text('{')
    with pytest.raises(RuntimeError):
        m.handle_page_action('save_settings', {'enabled': True}, ctx)
    assert path.read_text() == '{'


def test_schedule_is_for_current_season_and_date():
    row = dict(sub(), metadata={'season': 2})
    d = {'season_episode_counts': {'2': 12}, 'number_of_episodes': 36,
         'number_of_seasons': 2, 'upcoming': [
             {'air_date': '2028-02-30', 'season': 2, 'episode': 12},
             {'air_date': '2028-02-21', 'season': 0, 'episode': 1},
             {'air_date': '2028-02-21', 'season': 1, 'episode': 1},
             {'air_date': '2028-02-21', 'season': 2, 'episode': 9},
             {'air_date': '2028-02-23', 'season': 2, 'episode': 11},
             {'air_date': '2028-02-23', 'season': 2, 'episode': 12}]}
    ne = m._card_schedule(row, d, {}, {(1, '115', 2): 10}, '2028-02-21')
    assert ne == dict(season=2, episode=11, episode_end=12, air_date='2028-02-23')
    assert m._card_total(d, 1, 0) is None and m._card_total(d, 2, 13) is None
    assert m._card_total(d, 2, 10) == 12
    assert m._card_total(dict(number_of_seasons=1, number_of_episodes=24), 1, 0) == 24
    assert m._next_episode({'next_episode': d['upcoming'][0]}) is None
    assert m._next_episode({'next_episode': d['upcoming'][1]}) is None


def test_host_detail_without_direct_schedule(tmp_path):
    detail = dict(status='Returning Series', season_episode_counts={'2': 12},
                  next_episode={'season': 2, 'episode': 11, 'air_date': '2029-02-01'})
    with patch.object(m, '_tmdb_direct', return_value={'status': 'Returning Series',
                                                     'next_episode': None}):
        d = m._tmdb_detail({'data_dir': str(tmp_path)}, sub(), lambda _: {'data': detail})
    assert m._tmdb_season_counts(d) == {2: 12}
    assert d['upcoming'][0]['episode'] == 11


def test_guard_interrupted_and_recovered(tmp_path):
    rows = [sub(i) for i in range(1, 13)]
    ctx = {'data_dir': str(tmp_path)}
    def change(i, body):
        if i == 4:
            raise OSError('模拟中断')
        rows[i-1].update(body)
    with pytest.raises(OSError):
        m._enforce_guard(rows, change, ctx)
    assert not rows[0]['enabled'] and rows[4]['enabled']
    fixed = m._enforce_guard(rows, lambda i, b: rows[i-1].update(b), ctx)
    assert all(x['enabled'] and x['preferences']['max_points'] == 8 for x in fixed)


def test_insufficient_budget_checks_oldest_first(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    scope = m._haven_account_scope('mock')
    state = dict(quota_date=m._today_cst(), quota_used=5, last_check={'1': 1000, '2': 10})
    file = tmp_path / 'hdhaven_state.json'
    file.write_text(json.dumps({'accounts': {scope: state}}))
    checked = []
    def req(path, verb, data):
        checked.append(data['tmdb_id'])
        return {'data': {'items': []}}
    with patch.object(m, '_hdhaven_relay_available', return_value=True), \
            patch.object(m, '_hdhaven_token', return_value='mock'), \
            patch.object(m, '_sibling_quota_exceeded', return_value=False):
        results = m._hdhaven_prefetch({'hdhaven_daily_budget': 10}, ctx,
                                     {i: sub(i) for i in range(1, 7)}, req, True)
    assert set(checked) == {3, 4, 5, 6}
    assert results[1]['skipped'] and results[2]['skipped']
    assert json.loads(file.read_text())['accounts'][scope]['quota_used'] == 9


def test_idle_windows_and_reset(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    subs = {i: sub(i) for i in range(1, 5)}
    results = {'pansou': {1: {'rows': []}, 2: m._search_timeout(), 3: {'rows': []},
                           4: {'rows': [], 'error': '断网'}}}
    def tick(day, done=()):
        now = 2000000000 + 86400*day
        m._track_idle(ctx, subs, list(subs), {1,2,3,4}, results, {}, {}, {3}, set(done), {}, {}, now)
        return [m._idle_summary(m._idle_read(ctx), s, now) for s in subs.values()]
    for day in range(7):
        assert tick(day) == [None]*4
    assert tick(7)[0]['days'] == 7
    for day in range(8, 16):
        obs = tick(day)
        assert obs[0]['days'] == day and obs[1:] == [None]*3
    assert tick(16, [(1, '115')])[0] is None
    assert tick(17)[0] is None


def test_idle_resume_is_one_round(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    args = (ctx, {1: sub()}, [1])
    m._track_idle(*args, {1}, {}, {}, {'1': ['pansou']}, set(), set(), {}, {}, 2000000000)
    m._track_idle(*args, set(), {'pansou': {1: {'rows': []}}}, {1: {'pansou'}}, {},
                  set(), set(), {}, {}, 2000000300)
    assert m._idle_read(ctx)['1']['count'] == 1


def test_finished_cancel_stale_and_gap(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    row = sub()
    rule = m._rule_version(row)
    payload = dict(id=1, finished_only=True, expected_title=row['title'], expected_rule=rule)
    for gap, version, ok in [([2], rule, False), ([], 'other', False), ([], rule, True)]:
        m._verified_snapshot_write(ctx, {1: dict(rule_version=version, finished_stopped=True,
                                               targets=[dict(provider='115', missing_eps=gap)])})
        with patch.object(m, '_get_sub', side_effect=[row, None]), patch.object(m, '_page_req') as req:
            if ok:
                m.handle_page_action('delete_sub', payload, ctx)
                req.assert_called_once_with({}, '/api/media/subscriptions/1', method='DELETE')
            else:
                with pytest.raises(ValueError):
                    m.handle_page_action('delete_sub', payload, ctx)
                req.assert_not_called()


def test_display_does_not_overwrite_progress(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    stale = dict(ctx, _snapshot_start=0)
    m._verified_snapshot_write(ctx, {1: {'pending': 4}})
    assert m._verified_snapshot_write(stale, {1: {'pending': 1}}, merge=False) is False
    assert m._verified_snapshot_read(ctx)['subs']['1']['pending'] == 4


@pytest.mark.skipif(os.name != 'posix', reason='POSIX flock')
def test_worker_keeps_exclusive_lock(tmp_path):
    ctx = {'data_dir': str(tmp_path), 'plugin_dir': str(tmp_path)}
    (tmp_path / 'plugin.py').write_text(
        "from pathlib import Path\nimport time\ndef _run_impl(p, ctx):\n"
        "    root = Path(ctx['data_dir'])\n    (root / 'start').touch()\n"
        "    for _ in range(300):\n        if (root / 'end').exists(): return\n        time.sleep(.02)\n")
    fd = m._acquire_run_lock(ctx)
    child = m._start_bulk_worker({}, ctx, fd, 'check')
    os.close(fd)
    try:
        for _ in range(150):
            if (tmp_path / 'start').exists():
                break
            time.sleep(.02)
        assert (tmp_path / 'start').exists()
        assert m._acquire_run_lock(ctx) is None
    finally:
        (tmp_path / 'end').touch()
        assert child.wait(timeout=6) == 0
    os.close(m._acquire_run_lock(ctx))


def test_no_native_form_dependency():
    js = (ROOT / 'page.js').read_text(encoding='utf8')
    assert 'type="submit"' not in js
    assert "bindFormAction(form, $('#cd-save-settings')" in js
    assert "bindFormAction($('#cd-search-form'), $('#cd-search-now')" in js
