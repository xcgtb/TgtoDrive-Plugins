"""追更记录按订阅、轮次隔离，接口分批返回。"""
import json
import tempfile
import unittest
from unittest.mock import patch
from test_v11020_fourway import plugin as p


class HistoryTests(unittest.TestCase):
    def test_mirror_failure_and_real_attempts(self):
        result = '盘搜S01E55转存失败（0分）：请查看本体任务记录'
        a = 'Re0·《牧神记》→115 网盘：来源Re0，候选0条；' + result
        b = '盘搜·《牧神记》→115 网盘：来源盘搜，候选1条；' + result
        stats = p._run_stats(a + '\n' + b)
        self.assertEqual(stats['failed'], 1)
        row, = [r for r in stats['rows'] if r['result'] == '失败']
        self.assertEqual((row['source'], row['episode'], row['candidates']), ('盘搜', 'S01E55', 1))
        self.assertEqual(p._run_stats(b + '\n' + b)['failed'], 2)

    def test_same_name_and_legacy(self):
        with tempfile.TemporaryDirectory() as td, patch.object(p, '_page_req') as req:
            ctx = {'data_dir': td}
            subs = {17: {'title': '同名'}, 18: {'title': '同名'}}
            req.return_value = {'data': [dict(sub, id=sid) for sid, sub in subs.items()]}
            lines = []
            p._report(lines, 17, '盘搜·《同名》查询失败：读取超时')
            p._report(lines, 18, 'Re0·《同名》→115 网盘：候选0条；无候选，跳过')
            msg = '\n'.join(lines)
            p._record_history(ctx, msg, groups=p._report_groups(lines, subs))
            p._record_history(ctx, msg)
            items = {it['series']: it for it in p._history_page({}, ctx, {})['items']}
            self.assertEqual(set(items), {'s17', 's18', 'name:同名'})
            self.assertEqual(items['s17']['status'], 'failed')
            self.assertEqual(items['s18']['status'], 'done')
            self.assertIsNone(items['name:同名']['subscription_id'])
            page = p._history_page({}, ctx, {'view': 'series', 'series': 's18'})
            self.assertEqual(len(page['items']), 1)
            self.assertNotIn('读取超时', str(page))

    def test_three_hundred_series_thirty_rounds(self):
        groups = {str(i): dict(title='剧' * 120, rows=[], notes=['补' * 120], timeout=False)
                  for i in range(1, 301)}
        records = [dict(id=str(i), at=1000+i, by_sub=groups) for i in range(30)]
        with patch.object(p, '_expire_stale_history'), patch.object(p, '_read_history_rows', return_value=records):
            for view, expected in [('overview', 300), ('series', 30)]:
                payload = dict(view=view, series='s17')
                keys = []
                while True:
                    page = p._history_page({}, {}, payload)
                    self.assertLess(len(json.dumps(page).encode()), 700 * 1024)
                    keys.extend(item['cursor'] for item in page['items'])
                    self.assertLessEqual(len(keys), expected)
                    if not page['next']:
                        break
                    payload['cursor'] = page['next']
                self.assertEqual(len(set(keys)), expected)

    def test_ledger_and_candidates(self):
        body = dict(id=9, subscription_id=17, started_at=200, details=list(range(360)))
        h = dict(resource_ledger=[{'title': '相同'}] * 180, body=[body], body_history_unavailable=False)
        with patch.object(p, '_history', return_value=h):
            a = p._history_page({}, {}, {'view': 'ledger'})
            b = p._history_page({}, {}, {'view': 'ledger', 'cursor': a['next']})
            self.assertEqual(len(a['resource_ledger']) + len(b['resource_ledger']), 180)
            self.assertFalse(b['next'])
            payload = dict(view='candidates', sid=17)
            a = p._history_page({}, {}, payload)
            b = p._history_page({}, {}, dict(payload, cursor=a['next']))
            self.assertEqual([x for r in a['items'] + b['items'] for x in r['details']], body['details'])
