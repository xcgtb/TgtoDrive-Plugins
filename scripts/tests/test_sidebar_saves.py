"""保存回包不能覆盖发出请求后的新编辑。"""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('node'), '需要 Node.js')
class SidebarSaveTests(unittest.TestCase):
    def test_keep_edits(self):
        for folder in ('ttd-hdhaven', 'ttd-juying', 'strm-incremental-sync'):
            with self.subTest(folder=folder):
                js = (Path(__file__).resolve().parents[2] / folder / 'page.js').read_text(encoding='utf-8')
                start = js.index('async function save()')
                fn = js[start:js.index('function busy(', start)]
                subprocess.run(['node', '-'], input=(fn + """
const assert = require('node:assert/strict');
let v = 301, baseline = '', calls = 0, notice = '';
const collect = () => ({v}), snapshot = () => JSON.stringify(collect());
const validate = () => null, refreshSaveBar = () => {}, banner = s => notice = s;
async function call(action, payload) {
  calls++;
  assert.equal(action, 'save_settings');
  assert.equal(payload.v, 301);
  v = 302;
  return {values:payload};
}
save().then(() => {
  assert.equal(calls, 1);
  assert.equal(baseline, JSON.stringify({v:301}));
  assert.notEqual(snapshot(), baseline);
  assert.match(notice, /未保存/);
});
""").encode(), check=True)
