"""复核第2-3节回归：error+data{} 回执、子进程导入失败、
定时到期历史、单剧超时摘要。"""
import importlib.util, io, json, pathlib, tempfile, time, urllib.request
from datetime import datetime, timedelta, timezone
from unittest import mock

root = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


def test_error_with_data_not_success():
    for p in [{'error': '分享已失效', 'data': {}},
              {'error': {'message': '分享已失效'}, 'data': {}},
              {'error': 'x', 'data': {'id': 1}},
              {'error': 'x', 'data': []},
              {'data': {'error': 'x'}}]:
        try:
            m._check_transfer_receipt(p)
        except RuntimeError:
            continue
        raise AssertionError('error+data 回执被当成功: %r' % (p,))
    # success:true 的警告型 error / 空 error 不误杀
    for p in [{'success': True, 'error': 'warn', 'data': {'id': 1}},
              {'error': None, 'data': {}}, {'error': '', 'data': {}},
              {'message': '已转存', 'data': {}}]:
        assert m._check_transfer_receipt(p) is p


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _sub(**kw):
    s = {'id': 17, 'title': '甲剧', 'enabled': True,
         'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
         'interval_minutes': 360, 'preferences': {'max_points': 10},
         'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                    'max_points': 10, 'preferences': {'max_points': 10}}]}
    s.update(kw)
    return s


def _fake(sub, cands=(), transfer_resp=None, run_timeout=False,
          cand_resp=None):
    def fake(req, timeout=None):
        url = req.full_url
        if '/candidates' in url:
            return FakeResp(json.dumps(
                cand_resp if cand_resp is not None
                else {'data': list(cands)}).encode())
        if url.endswith('/resources/search'):
            return FakeResp(json.dumps(
                {'data': {'items': [], 'errors': []}}).encode())
        if url.endswith('/resources/transfer'):
            return FakeResp(json.dumps(
                transfer_resp or {'message': '已转存'}).encode())
        if url.endswith('/subscriptions'):
            return FakeResp(json.dumps({'data': [sub]}).encode())
        if '/run' in url and run_timeout:
            raise TimeoutError('查询超时，已跳过该路')
        return FakeResp(json.dumps({'success': True}).encode())
    return fake


def _history(td):
    hp = pathlib.Path(td, 'chase_history.json')
    return json.loads(hp.read_text()) if hp.exists() else []


def test_error_receipt_no_progress_advance():
    cand = {'id': 1, 'subscription_id': 17, 'status': 'skipped',
            'candidate': {'source': 'hdhive', 'provider': '115',
                          'target_provider': '115', 'slug': 's1',
                          'share_url': 'https://115.com/s/1',
                          'unlock_points': 0, 'season': 1,
                          'episode_end': 21}}
    with tempfile.TemporaryDirectory() as td:
        pathlib.Path(td, 'chase_progress.json').write_text(
            json.dumps({'17|115|1': 20}))
        p = {'token': 't', 'hdhaven_enabled': False,
             'manual_force': True}
        with mock.patch.object(
                urllib.request, 'urlopen',
                _fake(_sub(), cands=[cand],
                      transfer_resp={'error': '分享已失效',
                                     'data': {}})):
            msg = m.chase_fix(p, {'data_dir': td})
        assert '转存失败' in msg, msg
        prog = json.loads(
            pathlib.Path(td, 'chase_progress.json').read_text())
        assert prog.get('17|115|1') == 20, prog  # 进度不推进


def test_spawn_import_failure_records_failed_and_clears_job():
    with tempfile.TemporaryDirectory() as td:
        data, plug = pathlib.Path(td, 'data'), pathlib.Path(td, 'plug')
        data.mkdir(); plug.mkdir()
        (plug / 'plugin.py').write_text(
            'raise RuntimeError("boom-import")\n')
        ctx = {'data_dir': str(data), 'plugin_dir': str(plug)}
        rid = m._record_history(ctx, '检查中', status='running')
        m._spawn_detached({'_history_run_id': rid}, ctx, '全部检查失败')
        deadline = time.time() + 10
        rows = []
        while time.time() < deadline:
            rows = _history(str(data))
            if rows and rows[0]['status'] == 'failed':
                break
            time.sleep(0.1)
        assert rows and rows[0]['status'] == 'failed', rows
        assert 'boom-import' in rows[0]['message'], rows
        assert not list(data.glob('chase_job_*.json'))


def test_scheduled_due_history_one_not_due_zero():
    with tempfile.TemporaryDirectory() as td:
        p = {'token': 't', 'hdhaven_enabled': False}
        with mock.patch.object(urllib.request, 'urlopen',
                               _fake(_sub())):
            m.run(p, {'data_dir': td})
        assert len(_history(td)) == 1, _history(td)
    future = (datetime.now(timezone.utc)
              + timedelta(hours=5)).isoformat()
    with tempfile.TemporaryDirectory() as td:
        p = {'token': 't', 'hdhaven_enabled': False}
        with mock.patch.object(
                urllib.request, 'urlopen',
                _fake(_sub(next_check_at=future))):
            m.run(p, {'data_dir': td})
        assert len(_history(td)) == 0, _history(td)


def test_scheduled_due_failure_history_one():
    with tempfile.TemporaryDirectory() as td:
        # 候选请求失败会提前返回，避免并行盘搜在临时目录清理时仍写缓存。
        p = {'token': 't', 'hdhaven_enabled': False, 'pansou_enabled': False}
        with mock.patch.object(
                urllib.request, 'urlopen',
                _fake(_sub(),
                      cand_resp={'error': '本体炸了', 'data': {}})):
            try:
                m.run(p, {'data_dir': td})
                raise AssertionError('到期失败应抛错')
            except RuntimeError:
                pass
        rows = _history(td)
        assert len(rows) == 1 and rows[0]['status'] == 'failed', rows


def test_single_sub_timeout_summary():
    with tempfile.TemporaryDirectory() as td:
        p = {'token': 't', 'hdhaven_enabled': False,
             'manual_force': True, '_only_sub': 17}
        with mock.patch.object(
                urllib.request, 'urlopen',
                _fake(_sub(), run_timeout=True)):
            out = m.run(p, {'data_dir': td})
        assert 'Re0查询超时' in out['message'], out['message']
        st = m._run_stats(out['message'])
        assert '未查全' in st['summary'], st
        assert st['failed'] >= 1, st
