"""v1.10.75 回归：无订阅/未到期明说各路未查；开关字符串归一。"""
import importlib.util, io, json, tempfile, unittest, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11075', ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

def sub(**kw):
    s = {'id': 17, 'title': '嫁金钗', 'enabled': True,
         'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
         'interval_minutes': 360, 'preferences': {'max_points': 10},
         'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                    'max_points': 10, 'preferences': {'max_points': 10}}]}
    s.update(kw); return s

class Case(unittest.TestCase):
    def run_chase(self, subs, params):
        searches = []
        def fake(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(b'{"data":[]}')
            if url.endswith('/resources/search'):
                searches.append(str(body.get('sources')))
                return FakeResp(json.dumps(
                    {'data': {'items': [], 'errors': []}}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': subs}).encode())
            return FakeResp(b'{"success":true}')
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(urllib.request, 'urlopen', fake):
                msg = plugin.chase_fix(params, {'data_dir': td})
        return msg, searches

    def test_no_subs_says_all_sources_unchecked(self):
        msg, searches = self.run_chase([], {
            'token': 't', 'hdhaven_enabled': False,
            'juying_enabled': True, 'pansou_enabled': True})
        self.assertIn('没有订阅，本轮未查Re0/盘搜/聚影', msg)
        self.assertIn('栖影联动已关闭', msg)
        self.assertEqual([], searches)

    def test_not_due_says_juying_unchecked(self):
        msg, searches = self.run_chase(
            [sub(next_check_at='2099-01-01T00:00:00+00:00')], {
                'token': 't', 'hdhaven_enabled': False,
                'juying_enabled': True, 'pansou_enabled': True})
        self.assertIn('未到检查间隔', msg)
        self.assertIn('Re0/盘搜/聚影均未查', msg)
        self.assertEqual([], searches)

    def test_juying_string_true_actually_searched(self):
        msg, searches = self.run_chase([sub()], {
            'token': 't', 'hdhaven_enabled': 'false',
            'juying_enabled': 'true', 'pansou_enabled': 1})
        self.assertTrue(any('juying' in s for s in searches), searches)
        self.assertIn('聚影·《嫁金钗》', msg)
        self.assertNotIn('聚影联动已关闭', msg)

    def test_source_enabled_defaults(self):
        self.assertTrue(plugin._source_enabled({}, 'hdhaven_enabled', True))
        self.assertFalse(plugin._source_enabled({}, 'juying_enabled', False))
        self.assertTrue(plugin._source_enabled(
            {'juying_enabled': 'yes'}, 'juying_enabled', False))
        self.assertFalse(plugin._source_enabled(
            {'hdhaven_enabled': '0'}, 'hdhaven_enabled', True))
        self.assertEqual(['Re0', '盘搜', '聚影'], plugin._enabled_sources(
            {'hdhaven_enabled': 'false', 'juying_enabled': 'true'}))

if __name__ == '__main__':
    unittest.main()
