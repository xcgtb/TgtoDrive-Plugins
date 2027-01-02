"""正式页面动作、账本纠错、季号保护和不确定回执的交叉回归。"""
import json
import re
import time
from unittest.mock import patch

import pytest

import test_dead_share_blacklist as dead
import test_p1_c4_c9 as hd
from test_v218_season_guard_clear import M, ROOT, SUB, detail


def test_page_action_manifest():
    actions = json.loads((ROOT / 'plugin.json').read_text(encoding='utf8'))['sidebar'][0]['actions']
    page = (ROOT / 'page.js').read_text(encoding='utf8')
    calls = set(re.findall(r"""\bcall\(\s*['"](\w+)['"]""", page))
    assert 'clear_records' in calls
    assert not calls.difference(actions)


def test_clear_keeps_unsettled_and_requires_lock_and_backup(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    path = tmp_path / 'hdhaven_ledger.json'
    path.write_text(json.dumps({
        'pending': {'subscription_id': 1, 'transfer_state': 'unknown'},
        'unlock': {'subscription_id': 1, 'unlock_state': 'attempting'},
        'done': {'subscription_id': 1, 'transferred': True},
        'other': {'subscription_id': 2, 'transferred': True}}))
    with patch.object(M, '_get_sub', return_value=SUB):
        for lock in (None, -1):
            with patch.object(M, '_acquire_run_lock', return_value=lock):
                with pytest.raises(RuntimeError):
                    M.handle_page_action('clear_records', {'id': 1}, ctx)
        with patch('shutil.copy2', side_effect=OSError('test')):
            with pytest.raises(OSError):
                M.handle_page_action('clear_records', {'id': 1}, ctx)
        assert len(json.loads(path.read_text())) == 4
        M.handle_page_action('clear_records', {'id': 1}, ctx)
        assert set(json.loads(path.read_text())) == {'other', 'pending', 'unlock'}


def test_502_then_clear_and_change_season(tmp_path):
    m = dead.plugin
    ctx = {'data_dir': str(tmp_path)}
    case = dead.ChaseDeadLink()
    rows = [dict(dead.pansou_row('https://115.com/s/dead1', '嫁金钗 S03E110'),
                 season=3, episode_end=110)]
    cached = detail(1, {1: 150})
    with patch.object(m, '_tmdb_detail', return_value={}):
        assert len(case.run_chase(rows, str(tmp_path), 'Bad Gateway')[1]) == 1
    with patch.object(m, '_get_sub', return_value=dead.sub()):
        m.handle_page_action('clear_records', {'id': 17}, ctx)
    assert 'dead1' not in (tmp_path / 'transfer_checks.json').read_text()
    with patch.object(m, '_tmdb_detail', return_value=cached):
        assert not case.run_chase(rows, str(tmp_path), 'Bad Gateway')[1]
        rows[0].update(share_url='https://115.com/s/other', season=1, title='嫁金钗 S01E110')
        assert not case.run_chase(rows, str(tmp_path))[1]
    assert len(m._TransferChecks(ctx).rows) == 1


def test_hold_before_and_after_normalization(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    raw = M._row_episode({'title': '沧元图 S03E110'})
    normalized = M._normalize_season_info(raw, detail(1, {1: 150}))
    M._TransferChecks(ctx).hold(1, '115', normalized, '', '沧元图', '栖影',
                                url='https://115.com/s/abc?password=demo', slug='example')
    checks = M._TransferChecks(ctx)
    assert checks.blocked(1, '115', raw)
    other = {'season': 2, 'end': 21}
    assert not checks.blocked(1, '115', other)
    assert checks.blocked(1, '115', other, url='https://115.com/s/abc')
    assert checks.blocked(1, '115', other, slug='example')
    assert not checks.blocked(1, '123', raw, slug='example')
    assert not checks.blocked(2, '115', raw)
    assert not M._TransferChecks(ctx, {(1, '115', 1): {110}}).rows


def test_keep_restart_across_replay_display_and_healing(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    d = detail(1, {1: 150})
    key = (1, '115', 3)
    eps = set(range(1, 11))
    progress = {key: 10}
    episodes = {key: {'eps': eps, 'baseline': True, 'floor': 0, 'pending': {}}}
    complete, stopped, quality = {key: 10}, {(1, 3): {'ep': 10}}, {key: {'episode': 10}}
    def fetch(path):
        return {'data': d}
    with patch.object(M, '_tmdb_detail', return_value=d):
        M._display_map_over_season(ctx, {1: SUB}, progress, episodes, complete, stopped, fetch)
        assert progress == {key: 10}
        assert not M._heal_season_buckets(ctx, {1: SUB}, progress, episodes,
                                           complete, quality, stopped, fetch)
        assert key in episodes and key in quality and key in complete and (1, 3) in stopped
        assert M._map_ledger_seasons(ctx, SUB, {3: eps}, fetch) == {3: eps}
        assert M._map_ledger_seasons(ctx, SUB, {3: {110}}, fetch) == {1: {110}}


@pytest.mark.parametrize('count', [50, 200])
def test_light_no_detail_calls(tmp_path, count):
    ctx = {'data_dir': str(tmp_path)}
    subs = [dict(SUB, id=i, tmdb_id=1000+i) for i in range(1, count+1)]
    for sub in subs:
        sub.update(M._guard_patch_body(sub))
    M._save_progress(ctx, {(i, '115', 3): 110 for i in range(1, count+1)})
    d = dict(detail(1, {1: 150}), upcoming=[], last_episode=None, season_final_episode=None)
    (tmp_path / 'chase_tmdb.json').write_text(json.dumps({
        'tv:1001': {'detail': d, 'at': int(time.time())}}))
    with patch.object(M, '_page_req', return_value={'data': subs}) as api, \
            patch.object(M, '_tmdb_direct', return_value={}) as direct:
        data = M._list_subs({}, ctx, light=True)
    assert len(data['subs']) == count
    api.assert_called_once_with({}, '/api/media/subscriptions')
    direct.assert_not_called()
    targets = {s['id']: s['targets'][0] for s in data['subs']}
    assert targets[1]['have_season'] == 1 and targets[2]['have_season'] == 3
    assert (1, '115', 3) in M._load_progress(ctx)


def test_haven_exclusive_rechecks_pending_and_reused():
    c = hd.TestC5PendingRetry()
    c.setUp()
    try:
        c.seed_pending()
        c.write_state()
        doc = json.loads(c.ledger_path.read_text())
        doc['slugx']['sharer'] = '小明备份号'
        c.ledger_path.write_text(json.dumps(doc))
        sub = hd.sub()
        pref = {'sharer': '小明', 'sharer_mode': 'exclusive'}
        sub['rules'][0]['preferences'].update(pref)
        assert hd.plugin._sharer_blocked(doc['slugx'], pref)
        assert not hd.plugin._sharer_blocked({'raw': {'user': {'nickname': '小明'}}}, pref)
        h = hd.HavenHarness({101: [dict(hd.haven_row('slugx', 2, 5), sharer='小明')]})
        c.run_haven(h, {1: sub}, params_extra={'manual_force': True})
        assert not h.transfer_calls and not h.unlock_calls
    finally:
        c.doCleanups()
