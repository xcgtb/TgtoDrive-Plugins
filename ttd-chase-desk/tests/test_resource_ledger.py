"""四路资源账本，使用本地模拟回执，不请求 TTD 或外部资源。"""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('resource_ledger', ROOT / 'plugin.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.ctx = {'data_dir': tmp.name}
        self.candidates = [{'run_id': 6, 'status': 'transferred', 'points_spent': 2,
                            'candidate': {'source': 'hdhive', 'unlock_points': 5,
                                          'provider': '115', 'episode_end': 2}}]

    def api(self, params, path):
        if path.endswith('/subscriptions'):
            return [{'id': 17, 'title': '同名剧'}, {'id': 18, 'title': '同名剧', 'media_type': 'movie'}]
        if 'history?' in path:
            return [{'id': 6, 'subscription_id': 17, 'started_at': '2026-05-03T00:00:00Z'}]
        self.assertIn('candidates?', path)
        return self.candidates

    def history(self):
        with patch.object(m, '_page_req', side_effect=self.api):
            return m._history({}, self.ctx)

    def save(self, name, obj):
        path = self.d / (name + '_ledger.json')
        path.write_text(json.dumps(obj), encoding='utf-8')
        return path

    def test_sources_and_legacy_privacy(self):
        ent = {'target': '115', 'subscription_id': 17, 'transferred': True}
        self.save('hdhaven', {'hidden': dict(ent, points_charged=0, points=10, at=99,
                   access_code='not-public', account_scope='private', share_url='https://private')})
        old = self.save('pansou', {'magnet:?xt=private': dict(ent, offline=True, season=2,
                                                            episodes=[1, 2, 4])})
        self.save('juying', {'18|115|ed2k://private': dict(ent, subscription_id=18,
                                                         at=100, offline=True, episode=1)})
        before = old.read_bytes()
        self.candidates.append({'status': 'transferred', 'candidate': {'source': 'plugin:ttd-juying'}})
        data = self.history()
        rows = data['resource_ledger']
        self.assertEqual([r['source'] for r in rows], ['Re0', '聚影', '栖影', '盘搜'])
        self.assertEqual(rows[0]['points'], '实扣 2 分')
        self.assertEqual(rows[0]['title'], '同名剧')
        self.assertEqual(rows[1]['episode'], '正片')
        self.assertEqual(rows[1]['method'], 'ED2K 离线')
        self.assertEqual(rows[1]['status'], '已提交离线')
        self.assertEqual(rows[2]['points'], '实扣 0 分')
        self.assertIsNone(rows[-1]['at'])
        self.assertEqual(rows[-1]['episode'], 'S02E01–02、E04')
        self.assertEqual(rows[-1]['method'], '磁力离线')
        for marker in ('private', 'not-public', 'hidden', 'magnet:'):
            self.assertNotIn(marker, json.dumps(data))
        self.assertEqual(before, old.read_bytes())
        self.assertFalse((self.d / 're0_ledger.json').exists())

    def test_transfer_error_does_not_mark_transferred(self):
        entry = {'url': 'https://private', 'season': 1, 'e': 18, 'info': {}, 'qual': {'label': '1080p'}}
        m._record_issue(self.ctx, '盘搜', 17, '空间不足 https://private', '115', entry)
        self.assertNotIn('private', (self.d / 'resource_issues.json').read_text(encoding='utf-8'))
        self.assertFalse((self.d / 'pansou_ledger.json').exists())
        row = self.history()['resource_ledger'][0]
        self.assertEqual(row['reason'], '网盘空间不足')
        self.assertEqual(row['status'], '转存失败')
        self.assertEqual(row['quality'], '1080p')

    def test_independent_limits_and_offline_history(self):
        self.save('juying', {str(i): {'at': i, 'transferred': True} for i in range(100)})
        self.save('hdhaven', {'a': {'at': 1, 'unlock_state': 'unknown', 'last_error': 'private'}})
        with patch.object(m, '_page_req', side_effect=TimeoutError):
            h = m._history({}, self.ctx)
        self.assertTrue(h['body_history_unavailable'])
        self.assertEqual(len(h['resource_ledger']), 41)
        self.assertEqual(h['resource_ledger'][-1]['status'], '解锁待核对')
        self.assertNotIn('private', str(h))

    def test_render_filters_escape_and_page(self):
        js = (ROOT / 'page.js').read_text(encoding='utf-8')
        code = js[js.index('const esc ='):js.index('const STATUS =')]
        code += js[js.index('const fmtTime ='):js.index('const fmtInterval =')]
        code += js[js.index('function resourceLedgerHtml'):js.index('function renderHistory')]
        code += """
const assert = require('node:assert/strict');
let ledgerSource = '聚影', ledgerLimit = 20, histSub = {id: 17, title:'同名剧'};
const row = {source: '聚影', subscription_id: 17, status:'已转存', title:'<script>', target:'115'};
const h = {resource_ledger: Array(21).fill(row).concat([
 {...row, title:'同名剧',subscription_id:18}, {...row, source:'栖影', title:'其他来源'}])};
const html = resourceLedgerHtml(h);
assert.equal((html.match(/<article/g)||[]).length,20);
assert(html.includes('再看 1 条') && html.includes('&lt;script&gt;') && html.includes('时间未知'));
assert(!html.includes('同名剧') && !html.includes('其他来源') && !html.includes('<script>'));
ledgerLimit += 20;
assert.equal((resourceLedgerHtml(h).match(/<article/g)||[]).length,21);
ledgerSource = '栖影';
assert(resourceLedgerHtml(h).includes('其他来源'));
"""
        subprocess.run(['node', '-'], input=code, encoding='utf-8', check=True)
