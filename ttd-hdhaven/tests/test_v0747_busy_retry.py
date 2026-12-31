"""v0.7.47 页面遇忙同修：读动作 busy 退避重试，写动作仅明确
PLUGIN_BUSY 重试，busy 文案/超时不重发提示刷新核实，错误码优先文案。"""
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / 'page.js').read_text(encoding='utf-8')
READ = ['get_settings', 'test']
WRITE = ['save_settings', 'checkin', 'notify_test']


class SourceAndVersion(unittest.TestCase):
    def test_version_aligned(self):
        meta = json.loads((ROOT / 'plugin.json').read_text(encoding='utf-8'))
        self.assertEqual(meta['version'], '0.7.48')
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('v0.7.48', readme.splitlines()[0])
        self.assertIn('- v0.7.47 页面遇忙同修', readme)
        src = (ROOT / 'plugin.py').read_text(encoding='utf-8')
        # client_id 占位不动（打包注入）；应用密钥不再进插件（走中转）
        self.assertIn('CLIENT_ID = "__HDHAVEN_CLIENT_ID__"', src)
        self.assertNotIn('APP_KEY', src)
        self.assertNotIn('X-HDHaven-App-Key', src)

    def test_busy_helpers_source(self):
        read_js = ', '.join("'%s'" % a for a in READ)
        self.assertIn('const READ_ACTIONS = new Set([%s]);' % read_js, PAGE)
        for w in WRITE:
            self.assertNotIn("'%s'" % w, PAGE.split('READ_ACTIONS')[1]
                             .split('];')[0])
        self.assertIn('function errCodeOf(e, msg)', PAGE)
        self.assertIn('function isBusyRetry(action, e, msg)', PAGE)
        # 错误码来源：文案 token + code/error_code + 嵌套 data/error/response.data
        for needle in ('PLUGIN_BUSY|PLUGIN_TIMEOUT', 'n.error_code',
                       'e && e.data', 'e && e.error',
                       'e.response && e.response.data'):
            self.assertIn(needle, PAGE, needle)
        # 忙文案五式
        for needle in ('正在运行', '请稍候', '正在处理其他操作', '稍后重试', 'busy'):
            self.assertIn(needle, PAGE, needle)
        # 退避 500ms 递增至 2s、上限 20 次
        self.assertIn('Math.min(500 * (i + 1), 2000)', PAGE)
        self.assertIn('isBusyRetry(action, e, msg) && i < 20', PAGE)
        # 写动作不重发提示
        self.assertIn('结果未确认，请刷新核实，不要重复操作', PAGE)
        self.assertIn('请求超时，结果可能已提交，请刷新核实，不要重复操作', PAGE)


class NodeCallSimulation(unittest.TestCase):
    def test_call_busy_behaviour(self):
        seg = PAGE[PAGE.index('const READ_ACTIONS'):
                   PAGE.index('function banner')]
        script = """
const assert = require('assert');
let chain = Promise.resolve();
let calls = 0, queue = [];
const delays = [];
const realSetTimeout = setTimeout;
global.setTimeout = (fn, ms) => { delays.push(ms); return realSetTimeout(fn, 0); };
const TTD = { call: async () => {
  calls++;
  const step = queue.shift();
  if (step && step.__err) throw step.__err;
  return step;
} };
""" + seg + """
function fail(message, props) {
  const e = new Error(message);
  Object.assign(e, props || {});
  return { __err: e };
}
function reset(steps) {
  calls = 0; queue = steps.slice(); delays.length = 0;
  chain = Promise.resolve();
}
(async () => {
  // errCodeOf 各来源
  assert.strictEqual(errCodeOf({code: 'PLUGIN_BUSY'}, 'x'), 'PLUGIN_BUSY');
  assert.strictEqual(errCodeOf({error_code: 'PLUGIN_BUSY'}, 'x'), 'PLUGIN_BUSY');
  assert.strictEqual(errCodeOf({data: {code: 'PLUGIN_BUSY'}}, 'x'), 'PLUGIN_BUSY');
  assert.strictEqual(errCodeOf({error: {error_code: 'PLUGIN_BUSY'}}, 'x'), 'PLUGIN_BUSY');
  assert.strictEqual(errCodeOf({response: {data: {code: 'PLUGIN_BUSY'}}}, 'x'), 'PLUGIN_BUSY');
  assert.strictEqual(errCodeOf(null, '操作暂不可用 (PLUGIN_BUSY)'), 'PLUGIN_BUSY');
  assert.strictEqual(errCodeOf({code: 'VALIDATION'}, '正在运行'), 'VALIDATION');

  // 读忙文案重试：两次忙后成功，退避 500→1000
  reset([fail('正在运行，请稍候'), fail('正在处理其他操作，稍后重试'), {ok: 1}]);
  assert.deepStrictEqual(await call('get_settings'), {ok: 1});
  assert.strictEqual(calls, 3);
  assert.deepStrictEqual(delays, [500, 1000]);

  // 写忙文案不重发：只发 1 次，提示结果未确认刷新核实不要重复
  reset([fail('正在处理其他操作，稍后重试'), {ok: 1}]);
  await assert.rejects(call('checkin'), /结果未确认，请刷新核实，不要重复操作/);
  assert.strictEqual(calls, 1);
  assert.deepStrictEqual(delays, []);

  // 写 PLUGIN_BUSY（明确未执行）重试后成功
  reset([fail('操作暂不可用', {code: 'PLUGIN_BUSY'}), {ok: 2}]);
  assert.deepStrictEqual(await call('checkin'), {ok: 2});
  assert.strictEqual(calls, 2);
  assert.deepStrictEqual(delays, [500]);

  // 写超时不重发：只发 1 次，提示结果可能已提交刷新核实
  reset([fail('请求超时'), {ok: 1}]);
  await assert.rejects(call('checkin'),
    /请求超时，结果可能已提交，请刷新核实，不要重复操作/);
  assert.strictEqual(calls, 1);

  // 错误码优先文案：读动作带非 busy 码、文案像 busy 也不重试
  reset([fail('正在运行，请稍候', {code: 'VALIDATION'}), {ok: 1}]);
  await assert.rejects(call('get_settings'), /正在运行/);
  assert.strictEqual(calls, 1);
  // 写动作 PLUGIN_TIMEOUT 码压过 busy 文案：按超时提示、不重试
  reset([fail('busy，稍后重试', {code: 'PLUGIN_TIMEOUT'}), {ok: 1}]);
  await assert.rejects(call('checkin'),
    /请求超时，结果可能已提交，请刷新核实，不要重复操作/);
  assert.strictEqual(calls, 1);
})().catch((e) => { console.error(e); process.exit(1); });
"""
        r = subprocess.run(['node', '-e', script], capture_output=True,
                           text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)


if __name__ == '__main__':
    unittest.main()
