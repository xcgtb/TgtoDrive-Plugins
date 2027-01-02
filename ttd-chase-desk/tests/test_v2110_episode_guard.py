"""追更防异常季集、回执重放与排期回归。只使用临时目录及模拟接口。"""
import json
import time
from unittest.mock import patch

import pytest

import test_v11020_fourway as flow
import test_p1_c4_c9 as hd
import test_v11027_juying as jy
from test_v218_season_guard_clear import M, SUB, detail


def run(tmp_path, rows=(), candidates=(), counts=None):
    show = dict(flow.sub(), title='牧神记')
    d = detail(1, {1: 125}) if counts is None else counts
    with patch.object(flow, 'sub', return_value=show), patch.object(flow.plugin, '_tmdb_detail', return_value=d):
        return flow.ChaseCase().run_chase(list(candidates), list(rows), str(tmp_path), {'manual_force': True})


@pytest.mark.parametrize('sn,ep,reason', [(1, 2292, '集号异常'), (3, 10, '季号异常'), (3, 2292, '集号异常')])
def test_bad_share_and_fallback(tmp_path, sn, ep, reason):
    bad = flow.pansou_row(ep, season=sn, title=f'牧神记 S{sn:02}E{ep} 2160p')
    msg, calls = run(tmp_path, [bad])
    assert not calls and reason in msg
    assert not M._load_progress({'data_dir': str(tmp_path)})
    good = flow.pansou_row(55, title='牧神记 S01E55 1080p')
    msg, calls = run(tmp_path, [bad, good])
    assert len(calls) == 1 and 'pansou55' in str(calls)


@pytest.mark.parametrize('sn,ep', [(3, 110), (1, 125), (1, 126)])
def test_absolute_and_first_release(tmp_path, sn, ep):
    row = flow.pansou_row(ep, season=sn, title=f'牧神记 S{sn:02}E{ep}')
    msg, calls = run(tmp_path, [row])
    assert len(calls) == 1 and f'S01E{ep}' in msg


def test_bad_receipt_cannot_mark_finished_or_block_re0(tmp_path):
    bad = flow.re0(33, 2292, title='牧神记 S01E2292', is_complete=True)
    good = flow.re0(34, 55, title='牧神记 S01E55')
    assert not run(tmp_path, candidates=[bad])[1]
    bad['status'] = 'transferred'
    msg, calls = run(tmp_path, candidates=[bad, good])
    assert '集号异常' in msg and len(calls) == 1
    ctx = {'data_dir': str(tmp_path)}
    assert max(M._load_progress(ctx).values()) == 55
    assert not M._load_stopped(ctx)


def test_haven_skips_paid_and_old_link():
    case = hd.TestC5PendingRetry()
    case.setUp()
    try:
        case.seed_pending()
        case.write_state()
        h = hd.HavenHarness({101: [hd.haven_row('fake', 1, 2292)]})
        with patch.object(hd.plugin, '_tmdb_detail', return_value=detail(1, {1: 125})):
            case.run_haven(h, {1: hd.sub()}, params_extra={'manual_force': True})
        assert not h.transfer_calls and not h.unlock_calls
        assert 'slugx' in json.loads(case.ledger_path.read_text())
    finally:
        case.doCleanups()


def test_unverified_season_recovers_and_stock_is_scoped():
    def risk(sn, ep, d, stock=None, sub=SUB):
        info = M._row_episode({'season': sn, 'episode_end': ep})
        with patch.object(M, '_tmdb_detail', return_value=d):
            return M._episode_issue({'_landed': stock}, sub, info, '115', lambda path: {}, {})
    d = detail(1, {1: 125})
    assert risk(3, 10, d)
    assert not risk(3, 10, detail(3, {3: 12}))
    assert risk(3, 10, d, {(1, '123', 3): {8, 9}})
    assert risk(3, 10, d, {(1, '115', 3): {9}})
    assert not risk(3, 10, d, {(1, '115', 3): {8, 9}})
    assert not risk(3, 10, d, sub=dict(SUB, metadata={'season': 3}))
    assert not risk(1, 2292, detail(1, {1: 2400}))
    assert risk(1, 2292, {}, {(1, '115', 1): {50, 51}})
    assert not risk(1, 145, d, {(1, '115', 1): {143, 144}})


def test_inventory_and_old_ledger(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    have, episodes = {}, {}
    with patch.object(M, '_tmdb_detail', return_value=detail(1, {1: 125})), patch.object(
            M, '_inventory_eps', return_value={(12345, '115'): {1: {54, 55, 2292}, 3: {10}}}):
        M._merge_inventory(ctx, [SUB], have, episodes)
        assert have == {(1, '115', 1): 55}
        assert M._ledger_issue(ctx, SUB, dict(season=1, episode=2292), lambda path: {}, {})
        assert M._ledger_issue(ctx, SUB, dict(episodes_by_season={'1': [22], '3': [10]}), lambda path: {}, {})


def test_light_seasonless_progress_and_schedule(tmp_path):
    ctx = {'data_dir': str(tmp_path)}
    M._save_progress(ctx, {(1, '115', None): 9})
    show = dict(SUB)
    show.update(M._guard_patch_body(show))
    d = dict(detail(1, {1: 12}), upcoming=[], last_episode=None, season_final_episode=None,
             next_episode={'season': 1, 'episode': 10, 'air_date': '2035-12-01'})
    (tmp_path / 'chase_tmdb.json').write_text(json.dumps({
        'tv:12345': {'detail': d, 'at': int(time.time())}}))
    with patch.object(M, '_page_req', return_value={'data': [show]}) as api:
        item = M._list_subs({}, ctx, light=True)['subs'][0]
    api.assert_called_once()
    t = item['targets'][0]
    assert (t['have_season'], t['have_ep'], t['season_total']) == (1, 9, 12)
    assert item['next_episode']['episode'] == 10


def test_schedule_fallback_and_per_season_merge(tmp_path):
    host = detail(2, {1: 24, 2: 12})
    direct = detail(2, {2: 14})
    with patch.object(M, '_tmdb_direct', return_value=direct):
        d = M._tmdb_detail({'data_dir': str(tmp_path)}, SUB, lambda path: {'data': host})
    assert M._tmdb_season_counts(d) == {1: 24, 2: 14}
    d.update(upcoming=[dict(season=2, episode=8, air_date='2026-11-02')],
             next_episode=dict(season=2, episode=9, air_date='2027-01-02'))
    assert M._card_schedule(SUB, d, {}, {}, '2027-01-01')['episode'] == 9
    assert M._card_schedule(SUB, d, {}, {}, '2027-01-03') is None


def test_juying_fake_then_valid(tmp_path):
    with patch.object(jy.plugin, '_tmdb_detail', return_value=detail(1, {1: 24})):
        msg, calls, _ = jy.Case().run_chase(str(tmp_path), [jy.jy(2292), jy.jy(24)])
    assert len(calls) == 1 and 'jy24' in str(calls)


def test_long_series_needs_evidence_when_counts_missing(tmp_path):
    row = flow.pansou_row(2292, title='牧神记 S01E2292')
    assert not run(tmp_path, [row], counts={})[1]
    assert len(run(tmp_path, [row], counts=detail(1, {1: 2400}))[1]) == 1


def test_mixed_pack_checks_all_segments_and_schedule_can_confirm_season():
    d = detail(1, {1: 125})
    info = M._row_episode({'title': '牧神记 S01E01-E55 S03E01-E10'})
    assert len(M._segments_of(info)) == 2
    with patch.object(M, '_tmdb_detail', return_value=d):
        assert M._episode_issue({}, SUB, info, '115', lambda p: {}, {})
        d['next_episode'] = {'season': 3, 'episode': 11, 'air_date': '2035-01-01'}
        assert not M._episode_issue({}, SUB, info, '115', lambda p: {}, {})
