import importlib.util, json, pathlib, threading, time
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

def test_version():
    j = json.loads((root / "plugin.json").read_text())
    assert mod.__version__ == j["version"]
    assert (root / "README.md").read_text().splitlines()[0] == f"# 追更订阅 v{j['version']}"
    assert '全部检查' in (root/'page.html').read_text()
    assert '检查到期' not in (root/'page.html').read_text()

def _setup(subs):
    mod._page_req = lambda *a, **k: {'data': subs}
    mod._enforce_guard = lambda raw, patch, ctx: raw

def test_all_active_background_paused_skipped():
    import tempfile
    orig = (mod._page_req, mod._enforce_guard, mod.chase_fix)
    seen = {}
    done = threading.Event()
    def fake(p, c):
        seen.update(p); time.sleep(0.2); done.set(); return '追更完成'
    _setup([{'id': 1, 'title': 'a', 'enabled': True},
            {'id': 2, 'title': 'b', 'enabled': False},
            {'id': 3, 'title': 'c', 'enabled': True}])
    mod.chase_fix = fake
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:  # 分离子进程可能晚写 job 文件
            ctx = {'data_dir': td, 'params': {'token': 't'}}
            t0 = time.time()
            out = mod.handle_page_action('run_now', {}, ctx)
            assert time.time() - t0 < 0.15  # 秒回防超时
            assert '2部追更中' in out['message'] and '暂停' in out['message']
            out2 = mod.handle_page_action('run_now', {}, ctx)
            assert '正在运行' in out2['message']  # 不重复跑
            assert done.wait(3)
            mod._ALL_CHECK_LOCK.acquire(); mod._ALL_CHECK_LOCK.release()
            assert seen.get('manual_force') is True
    finally:
        mod._page_req, mod._enforce_guard, mod.chase_fix = orig

def test_none_active_no_run():
    import tempfile
    orig = (mod._page_req, mod._enforce_guard, mod.chase_fix)
    _setup([{'id': 2, 'title': 'b', 'enabled': False}])
    mod.chase_fix = lambda p, c: (_ for _ in ()).throw(AssertionError('不应跑'))
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:  # 分离子进程可能晚写 job 文件
            out = mod.handle_page_action(
                'run_now', {}, {'data_dir': td, 'params': {'token': 't'}})
            assert '暂无追更中' in out['message']
    finally:
        mod._page_req, mod._enforce_guard, mod.chase_fix = orig
