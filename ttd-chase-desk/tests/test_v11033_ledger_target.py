"""v1.10.33 回归：盘搜/聚影账本按订阅+网盘+链接记账。

审查第 6 条：离线兜底同一磁力先转 115、切 123 被误判已转存。
"""
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11033',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
MAGNET = 'magnet:?xt=urn:btih:abc123'


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class LedgerKey(unittest.TestCase):
    def test_switch_target_not_blocked(self):
        led = {plugin._url_ledger_key(17, '115', MAGNET):
               {'transferred': True, 'subscription_id': 17,
                'target': '115'}}
        self.assertTrue(plugin._url_ledger_transferred(
            led, 17, '115', MAGNET))
        self.assertFalse(plugin._url_ledger_transferred(
            led, 17, '123', MAGNET))
        self.assertFalse(plugin._url_ledger_transferred(
            led, 18, '115', MAGNET))

    def test_legacy_migrates_by_original_target(self):
        led = plugin._normalize_url_ledger(
            {MAGNET: {'transferred': True, 'subscription_id': 17,
                      'target': '115'}})
        self.assertNotIn(MAGNET, led)
        self.assertTrue(plugin._url_ledger_transferred(
            led, 17, '115', MAGNET))
        self.assertFalse(plugin._url_ledger_transferred(
            led, 17, '123', MAGNET))

    def test_legacy_unknown_owner_stays_conservative(self):
        led = plugin._normalize_url_ledger(
            {MAGNET: {'transferred': True}})
        self.assertTrue(plugin._url_ledger_transferred(
            led, 17, '123', MAGNET))


class SwitchTargetIntegration(unittest.TestCase):
    def test_115_then_123_then_repeat_123(self):
        state = {'target': '115'}
        submits = []

        def sub():
            t = state['target']
            return {'id': 17, 'title': '嫁金钗', 'enabled': True,
                    'target_provider': t, 'tmdb_id': 1,
                    'media_type': 'tv', 'interval_minutes': 360,
                    'preferences': {'max_points': 10},
                    'rules': [{'id': 1, 'target_provider': t,
                               'enabled': True, 'max_points': 10,
                               'preferences': {'max_points': 10}}]}

        row = {'title': '嫁金钗 S01', 'provider': 'offline',
               'share_url': MAGNET, 'season': 1, 'episode_end': 20,
               'unlock_points': 0}

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            body = json.loads(req.data.decode()) if req.data else {}
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': []}).encode())
            if url.endswith('/resources/search'):
                rows = [row] if 'pansou' in str(body.get('sources')) \
                    else []
                return FakeResp(json.dumps(
                    {'data': {'items': rows, 'errors': []}}).encode())
            if url.endswith('/resources/offline'):
                submits.append(body)
                return FakeResp(json.dumps(
                    {'message': '已提交离线'}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': [sub()]}).encode())
            return FakeResp(json.dumps({'success': True}).encode())

        params = {'token': 't', 'hdhaven_enabled': False,
                  'juying_enabled': False, 'offline_enabled': True,
                  'manual_force': True}
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(urllib.request, 'urlopen',
                                   fake_urlopen):
                plugin.chase_fix(dict(params), {'data_dir': td})
                self.assertEqual([s['provider'] for s in submits],
                                 ['115'])
                state['target'] = '123'
                plugin.chase_fix(dict(params), {'data_dir': td})
                self.assertEqual([s['provider'] for s in submits],
                                 ['115', '123'])
                plugin.chase_fix(dict(params), {'data_dir': td})
                self.assertEqual(len(submits), 2)
            led = json.loads(
                (Path(td) / 'pansou_ledger.json').read_text())
            self.assertEqual(
                sorted(k.split('|')[1] for k in led), ['115', '123'])


if __name__ == '__main__':
    unittest.main()
