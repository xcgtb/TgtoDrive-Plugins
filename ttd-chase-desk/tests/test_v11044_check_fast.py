import importlib.util, json, pathlib, tempfile, threading, time
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

def test_version_and_frontend():
    j = json.loads((root / "plugin.json").read_text())
    assert mod.__version__ == j["version"]
    assert (root / "README.md").read_text().splitlines()[0] == f"# 追更订阅 v{j['version']}"
    js = (root/'page.js').read_text()
    assert '秒反馈' not in js
    # 按钮状态机：排队等待提交，真正发出才已开始检查，结果看记录
    assert '等待提交…' in js and '已开始检查' in js and '结果看追更记录' in js
    assert js.index('等待提交…') < js.index('已开始检查')

def test_check_sub_background_short():
    orig = (mod._get_sub, mod._enforce_guard, mod.chase_fix)
    done = threading.Event(); seen = {}
    def fake(p, c):
        seen.update(p); time.sleep(0.3); done.set(); return '明细长文候选34条'
    mod._get_sub = lambda p, sid: {'id': sid, 'title': '广州风云', 'enabled': True}
    mod._enforce_guard = lambda raw, patch, ctx: raw
    mod.chase_fix = fake
    try:
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td, 'params': {'token': 't'}}
            t0 = time.time()
            out = mod.handle_page_action('check_sub', {'id': 26}, ctx)
            assert time.time() - t0 < 0.15
            assert out['message'] == '已开始检查《广州风云》，后台运行中，结果看追更记录'
            out2 = mod.handle_page_action('check_sub', {'id': 26}, ctx)
            assert '检查正在运行' in out2['message'] and '不会重复跑' in out2['message']
            assert done.wait(3)
            time.sleep(0.1)
            hist = pathlib.Path(td).rglob('*')
            assert seen.get('_only_sub') == 26
    finally:
        mod._get_sub, mod._enforce_guard, mod.chase_fix = orig
