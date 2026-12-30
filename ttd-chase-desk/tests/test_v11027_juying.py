"""v1.10.29 回归：聚影联动勾选+透传。"""
import importlib.util, io, json, tempfile, threading, time, unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11027', ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

def sub(target='115', sid=17):
    return {'id': sid, 'title': '嫁金钗', 'enabled': True,
            'target_provider': target, 'tmdb_id': 1, 'media_type': 'tv',
            'interval_minutes': 360, 'preferences': {'max_points': 10},
            'rules': [{'id': 1, 'target_provider': target, 'enabled': True,
                       'max_points': 10, 'preferences': {'max_points': 10}}]}

def jy(ep, **kw):
    row = {'title': '嫁金钗 S01', 'url': 'https://115.com/s/jy%d' % ep,
           'season': 1, 'episode_end': ep, 'resolution': '2160p'}
    row.update(kw); return row

class Case(unittest.TestCase):
    def run_chase(self, td, jy_rows=None, jy_err=None, target='115',
                  params=None, pansou_rows=None):
        transfers, searches = [], []
        def fake(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': []}).encode())
            if url.endswith('/resources/search'):
                src = str(body.get('sources')); searches.append(src)
                if 'juying' in src:
                    data = {'items': jy_rows or [],
                            'errors': [jy_err] if jy_err else []}
                elif 'pansou' in src:
                    data = {'items': pansou_rows or [], 'errors': []}
                else:
                    data = {'items': [], 'errors': []}
                return FakeResp(json.dumps({'data': data}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(body)
                return FakeResp(json.dumps({'message': '已转存'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': [sub(target)]}).encode())
            return FakeResp(json.dumps({'success': True}).encode())
        p = {'token': 't', 'hdhaven_enabled': False, 'juying_enabled': True}
        p.update(params or {})
        with mock.patch.object(urllib.request, 'urlopen', fake):
            msg = plugin.chase_fix(p, {'data_dir': td})
        return msg, transfers, searches

class Juying(Case):
    def test_url_field_domain_115_password_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            msg, tr, _ = self.run_chase(td, [jy(20, password='ab12', sharer='橘子', size='2 GB')])
            self.assertEqual(1, len(tr), msg)
            self.assertEqual('plugin:ttd-juying:juying', tr[0]['source'])
            self.assertEqual('115', tr[0]['provider'])
            self.assertEqual('https://115.com/s/jy20?password=ab12', tr[0]['share_url'])
            self.assertEqual('ab12', tr[0]['password'])
            self.assertIn('聚影·《嫁金钗》', msg)
            led = json.loads(Path(td, 'juying_ledger.json').read_text())
            row = next(iter(led.values()))
            self.assertEqual('橘子', row['sharer'])
            self.assertEqual('2 GB', row['resource_meta']['size'])
            self.assertGreater(row['at'], 0)
            self.assertEqual(row['quality'], '2160p')
            self.assertTrue(led['17|115|https://115.com/s/jy20']['transferred'])  # v1.10.33 复合键
            # 第二轮账本防重复
            msg2, tr2, _ = self.run_chase(td, [jy(20, password='ab12')])
            self.assertEqual([], tr2, msg2)

    def test_cooldown_is_not_missing_key_or_transfer(self):
        with tempfile.TemporaryDirectory() as td:
            msg, transfers, _ = self.run_chase(
                td, jy_err={'error_code': 'api_key_cooldown', 'retry_after': 90})
            self.assertFalse(transfers)
            self.assertIn('冷静期', msg)
            event = json.loads(Path(td, 'resource_issues.json').read_text())[0]
            self.assertEqual(event['status'], '冷静期')
            self.assertEqual(event['retry_at'] - event['at'], 90)
            self.assertFalse(Path(td, 'juying_ledger.json').exists())

    def test_guangya_domain(self):
        with tempfile.TemporaryDirectory() as td:
            row = jy(20, url='https://www.guangyapan.com/s/xyz')
            msg, tr, _ = self.run_chase(td, [row], target='guangya')
            self.assertEqual(1, len(tr), msg)
            self.assertEqual('guangya', tr[0]['provider'])

    def test_provider_field_priority_over_domain(self):
        with tempfile.TemporaryDirectory() as td:
            row = jy(20, provider='guangya')  # url 仍是 115 域名
            msg, tr, _ = self.run_chase(td, [row], target='guangya')
            self.assertEqual(1, len(tr), msg)
            self.assertEqual('guangya', tr[0]['provider'])

    def test_123_sub_searched_share_transfers(self):
        # v1.10.37：123 统一接入，聚影 123 分享有资源就转
        with tempfile.TemporaryDirectory() as td:
            row = jy(20, provider='123',
                     url='https://www.123pan.com/s/jy20.html?pwd=ab12')
            msg, tr, searches = self.run_chase(td, [row], target='123')
            self.assertTrue(any('juying' in s for s in searches), searches)
            self.assertEqual(1, len(tr), msg)
            self.assertEqual('123', tr[0]['provider'])

    def test_magnet_ed2k_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [jy(20, url='magnet:?xt=urn:btih:abc'),
                    jy(21, url='ed2k://|file|x|')]
            msg, tr, _ = self.run_chase(td, rows)
            self.assertEqual([], tr, msg)

    def test_no_key_skipped_other_routes_ok(self):
        with tempfile.TemporaryDirectory() as td:
            prow = {'title': '嫁金钗 S01', 'provider': '115',
                    'share_url': 'https://115.com/s/ps20',
                    'season': 1, 'episode_end': 20}
            msg, tr, _ = self.run_chase(
                td, jy_err={'error': 'unauthorized: api_key missing'},
                pansou_rows=[prow])
            self.assertIn('聚影未填 Key，跳过', msg)
            self.assertNotIn('聚影·《嫁金钗》查询失败', msg)
            self.assertEqual(1, len(tr), msg)
            self.assertIn('pansou', tr[0]['source'])

    def test_disabled_no_search(self):
        with tempfile.TemporaryDirectory() as td:
            msg, tr, searches = self.run_chase(
                td, [jy(20)], params={'juying_enabled': False})
            self.assertEqual([], tr, msg)
            self.assertFalse(any('juying' in s for s in searches))
            self.assertIn('聚影联动已关闭', msg)

    def test_title_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            msg, tr, _ = self.run_chase(td, [jy(20, title='别的剧 S01')])
            self.assertEqual([], tr, msg)
            self.assertIn('剧名不符', msg)

    def test_serial_single_concurrency(self):
        subs = {17: sub('115', 17), 18: sub('115', 18)}
        subs[18]['title'] = '广州风云'
        cur = [0]; peak = [0]; lock = threading.Lock()
        def req(path, method='GET', data=None):
            with lock:
                cur[0] += 1; peak[0] = max(peak[0], cur[0])
            time.sleep(0.05)
            with lock: cur[0] -= 1
            return {'data': {'items': [], 'errors': []}}
        with tempfile.TemporaryDirectory() as td:
            out = plugin._juying_fetch({'juying_enabled': True}, {'data_dir': td}, subs, req, True)
        self.assertEqual(1, peak[0])
        self.assertEqual({17, 18}, set(out))

    def test_settings_default_off(self):
        with tempfile.TemporaryDirectory() as td:
            s = plugin._settings_dict({}, {'data_dir': td})
            self.assertFalse(s['juying_enabled'])
            s = plugin._settings_dict({'juying_enabled': True},
                                      {'data_dir': td})
            self.assertTrue(s['juying_enabled'])
        meta = json.loads((ROOT / 'plugin.json').read_text())
        inp = [i for i in meta['inputs'] if i['name'] == 'juying_enabled']
        self.assertEqual(1, len(inp)); self.assertFalse(inp[0]['default'])
        self.assertEqual(plugin.__version__, meta['version'])

if __name__ == '__main__':
    unittest.main()
