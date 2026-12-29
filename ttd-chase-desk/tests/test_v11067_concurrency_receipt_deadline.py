import importlib.util, json, multiprocessing as mp, pathlib, tempfile, time
root = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_version():
    j = json.loads((root / 'plugin.json').read_text())
    assert j['version'] == '1.10.67' and m.__version__ == '1.10.67'
    assert (root / 'README.md').read_text().startswith('# 追更订阅 v1.10.67')

def _worker(ctx, i):
    for j in range(10):
        m._record_history(ctx, 'msg-%d-%d' % (i, j), run_id='r%d-%d' % (i, j))

def test_concurrent_record_no_loss():
    with tempfile.TemporaryDirectory() as d:
        ctx = {'data_dir': d}
        ps = [mp.Process(target=_worker, args=(ctx, i)) for i in range(6)]
        [p.start() for p in ps]; [p.join() for p in ps]
        rows = json.loads(pathlib.Path(d, 'chase_history.json').read_text())
        assert len(rows) == 50  # 60 条并发写只受 50 条上限截断，不丢更新

def test_live_task_heartbeat_not_interrupted():
    now = int(time.time())
    rows = [{'id': 'live', 'at': now - 3600, 'updated_at': now - 10,
             'status': 'running', 'message': '检查中'},
            {'id': 'dead', 'at': now - 3600, 'updated_at': now - 301,
             'status': 'running', 'message': '检查中'}]
    assert m._expire_stale_running(rows, now=now)
    assert rows[0]['status'] == 'running'
    assert rows[1]['status'] == 'failed'
    with tempfile.TemporaryDirectory() as d:
        pathlib.Path(d, 'chase_history.json').write_text(json.dumps(
            [{'id': 'x', 'at': now - 3600, 'updated_at': now - 5,
              'status': 'running', 'message': '检查中'}]))
        assert m._has_recent_running({'data_dir': d})  # 活任务挡重复提交

def test_run_lock_blocks_concurrent():
    with tempfile.TemporaryDirectory() as d:
        ctx = {'data_dir': d}
        fd = m._acquire_run_lock(ctx)
        assert fd is not None and fd >= 0
        assert m._acquire_run_lock(ctx) is None
        import os, fcntl
        fcntl.flock(fd, fcntl.LOCK_UN); os.close(fd)
        fd2 = m._acquire_run_lock(ctx)
        assert fd2 is not None and fd2 >= 0
        fcntl.flock(fd2, fcntl.LOCK_UN); os.close(fd2)

def test_error_receipt_not_success():
    for p in [{'code': 500}, {'status': 'failed', 'message': '转存失败'},
              {'data': {'status': 'failed', 'message': 'x'}},
              {'data': {'success': False, 'message': 'x'}},
              {'error': {'message': 'x'}},
              {'success': True, 'data': {'status': 'error', 'message': 'x'}},
              {'message': '转存失败：分享已失效'},
              {'data': {'transferred': False, 'message': 'x'}}]:
        try:
            m._check_transfer_receipt(p)
        except RuntimeError:
            continue
        raise AssertionError('错误回执被当成功: %r' % (p,))
    for p in [{'message': '已转存'}, {'success': True, 'data': {'id': 1}},
              {'code': 0, 'data': {'status': 'transferred'}}, {}]:
        assert m._check_transfer_receipt(p) is p

def test_failure_record_status():
    with tempfile.TemporaryDirectory() as d:
        ctx = {'data_dir': d}
        m._record_history(ctx, '全部检查失败：boom', run_id='f1')
        m._record_history(ctx, '追更完成：\nRe0·《甲》→115：候选1条，'
                          '最新第2集，已有第1集，0分；已转存第2集，0分\n'
                          '盘搜·《甲》查询失败：超时', run_id='p1')
        rows = {r['id']: r for r in json.loads(
            pathlib.Path(d, 'chase_history.json').read_text())}
        assert rows['f1']['status'] == 'failed'
        assert rows['p1']['status'] == 'partial'

def test_juying_serial_deadline():
    subs = {i: {'id': i, 'title': 'T%d' % i, 'enabled': True,
                'interval_minutes': 360,
                'rules': [{'target_provider': '115'}]} for i in range(6)}
    def req(path, method='GET', data=None):
        time.sleep(0.2)
        return {'data': {'items': [], 'errors': []}}
    with tempfile.TemporaryDirectory() as d:
        params = {'juying_enabled': True,
                  '_search_deadline': time.time() + 0.45}
        t = time.time()
        out = m._juying_fetch(params, {'data_dir': d}, subs, req, True)
        elapsed = time.time() - t
        assert elapsed < 0.9, elapsed  # 不串行跑满 1.2 秒
        assert any(v.get('skipped') and '超时' in v['skipped']
                   for v in out.values())
