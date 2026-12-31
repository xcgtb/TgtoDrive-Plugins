"""正式对账不读展示快照，首屏遇忙恢复，跨季弱刷新。"""
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import plugin as M

PAGE = (ROOT / 'page.js').read_text(encoding='utf-8')


def test_offline_inventory_never_confirms_snapshot(tmp_path):
    base = tmp_path / 'base'
    mapped = base / '115网盘' / '影视媒体库'
    show = mapped / '甲 {tmdb-11501}' / 'Season 1'
    show.mkdir(parents=True)
    (show / '甲.S01E03.strm').touch()
    ctx = {'data_dir': str(tmp_path / 'data')}
    sub = {'id': 7, 'tmdb_id': 11501, 'media_type': 'tv',
           'rules': [{'target_provider': '115', 'strm_root': str(mapped)}]}
    M._inventory_eps([sub], [base], context=ctx, cache_ttl=60)
    assert M._inventory_snapshot_read(ctx)['found'][(11501, '115')][1] == {3}
    mapped.rename(tmp_path / 'offline')
    key = (7, '115', 1)
    eps = {key: {'eps': {1, 2}, 'floor': 0, 'baseline': False, 'pending': {}}}
    M._save_episodes(ctx, eps)
    progress = {key: 2}
    faults = set()
    with patch.object(M, '_STRM_BASES', (base,)):
        M._merge_inventory(ctx, [sub], dict(progress), eps, progress=progress,
                           persist=True, scan_issues=faults)
    assert faults and progress[key] == 2
    assert M._load_episodes(ctx)[key]['eps'] == {1, 2}
    detail = {'status': 'Ended', 'number_of_seasons': 1,
              'number_of_episodes': 3,
              'seasons': [{'season_number': 1, 'episode_count': 3}]}
    assert not M._tmdb_stops(sub, eps, detail)


def test_light_progress_order_and_caps():
    old = {'have_season': 1, 'have_ep': 24, 'max_points': 10}
    new = {'have_season': 2, 'have_ep': 1, 'max_points': 0}
    assert M._display_target(new, old, None) == new
    assert M._display_target(old, new, None) == {**new, 'max_points': 10}
    assert M._display_target(old, new, 1) == old
    assert M._display_target(new, {**new, 'have_ep': 3, 'max_points': 8}, 2)['max_points'] == 0


def test_browser_progress_and_busy_recovery():
    code = """
const assert = require('node:assert/strict');
let data = null, tab = 'subs', listSeq = 0, mutationSeq = 0;
const root = {isConnected:true}, document = {hidden:false};
const view = {}, $ = id => view[id] ||= {querySelector: () => null};
const skeletonHtml = () => '', isEditing = () => false;
const banner = () => {}, renderSubs = () => {}, esc = String;
const fetchListPatch = () => {}, openAdd = () => {};
let busy = true, retry, attempts = 0;
const setTimeout = (cb, ms) => { if (ms < 1000) cb(); else retry = cb; return 1; };
const clearTimeout = () => {};
const TTD = {call: async action => {
  if (action === 'pending_add') return {};
  assert.equal(action,'list_subs');
  attempts++;
  if (busy) throw Object.assign(new Error('稍候'), {code:'PLUGIN_BUSY'});
  return {subs:[{id:7}],settings:{}};
}};
""" + PAGE[PAGE.index('const READ_ACTIONS'):PAGE.index("let tab = 'subs'")] + \
        PAGE[PAGE.index('let pendingTaking'):PAGE.index('function subsSig')] + \
        PAGE[PAGE.index('let firstLoading'):PAGE.index("root.querySelectorAll('[data-tab]')", PAGE.index('async function load()'))] + """
const sub = (season,ep) => ({subs:[{id:7,targets:[
    {provider:'115',have_season:season,have_ep:ep}]}]});
assert.equal(mergeProgress(sub(1,24),sub(2,1)).subs[0].targets[0].have_season,2);
assert.equal(mergeProgress(sub(2,1),sub(1,24)).subs[0].targets[0].have_season,2);
(async () => {
  await Promise.all([load(),load()]);
  assert.equal(attempts,3);
  assert.match($('#cd-main').innerHTML,/自动刷新/);
  assert.doesNotMatch($('#cd-main').innerHTML,/加载失败/);
  busy = false;
  retry();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(data.subs[0].id,7);
  assert.equal(attempts,4);
})().catch(e => {console.error(e); process.exitCode = 1;});
"""
    run = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stderr
