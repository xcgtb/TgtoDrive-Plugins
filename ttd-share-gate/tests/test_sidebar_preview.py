"""Exercise the busy read path without the TTD host or a live account."""
import subprocess
import unittest
from pathlib import Path


class SidebarPreview(unittest.TestCase):
    def test_busy_preview_never_submits_unknown_or_cached_settings(self):
        script = r"""
const assert = require('node:assert/strict');
const code = require('node:fs').readFileSync('page.js', 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));
async function simulate(mode) {
  const nodes = {}, calls = [], waits = [];
  const get = id => nodes[id] ??= {
    hidden:true, appendChild(){}, querySelectorAll(){return []},
    addEventListener(name, fn){this[name]=fn}
  };
  const state = {at:Date.now(),overview:{enabled:false}};
  let release, saved;
  const TTD = {
    root:{querySelector:get},
    getState:() => mode==='late' ? new Promise(r=>release=r) : mode==='cold' ? null : state,
    setState:s=>saved=s, openSettings(){},
    call(action){
      calls.push(action);
      if(calls.length===1) return {error_code:'PLUGIN_BUSY'};
      return {values:{enabled:true,check_completeness:true,cleanup_enabled:false,
        self_share_priority:true,quality_wash:true,staging_folder_id:'private-path',
        interval_minutes:10,backup_retention_days:30}};
    }
  };
  require('node:vm').runInNewContext(code, {TTD, document:{createElement:()=>get('btn')},
    setTimeout:fn=>waits.push(fn)});
  await tick();
  const form = get('#sp-form');
  assert.equal(form.hidden,false);
  assert.match(form.innerHTML,/待同步/);
  assert.doesNotMatch(form.innerHTML,/<input/);
  if(mode==='cached') assert.equal(form.innerHTML.match(/已关闭/g).length,1);
  assert.equal(get('#sp-native').hidden,false);
  await get('#sp-save').click();
  assert.deepEqual(calls,['get_settings']);
  waits.shift()();
  await tick();
  if(release) {release(state);await tick()}
  assert.match(form.innerHTML,/id="f-enabled" checked/);
  assert.equal(get('#sp-btns').hidden,false);
  assert.equal(get('#sp-native').hidden,true);
  assert.equal(saved.overview.enabled,true);
  assert.ok(!JSON.stringify(saved).includes('private-path'));
  assert.deepEqual(calls,['get_settings','get_settings']);
}
Promise.all(['cold','cached','late'].map(simulate)).catch(e=>{console.error(e);process.exit(1)});
"""
        subprocess.run(["node", "-e", script], check=True, timeout=15,
                       cwd=Path(__file__).resolve().parents[1])
