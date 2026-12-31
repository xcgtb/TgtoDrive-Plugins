"""v2.0.0 回归：追更记录倒序、候选不串轮、标题实际范围。

全局规则覆盖不同剧/季/集范围，不针对任何单部剧或单段集数特判。
"""
import importlib.util
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'ttd_chase_v200', ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def cand(season, start, end, complete=False, status='transferred',
         at=None, title='资源', source='hdhive'):
    c = {'status': status, 'subscription_id': 7,
         'candidate': {'source': source, 'title': title,
                       'season': season, 'episode_start': start,
                       'episode_end': end, 'is_complete': complete,
                       'target_provider': '115'}}
    if at is not None:
        c['transferred_at'] = at
    return c


class RangeTitle(unittest.TestCase):
    def test_range_text_any_show_season_span(self):
        cases = [
            ({'season': 1, 'start': 1, 'end': 12,
              'is_complete': True}, 'S01E01-E12整包'),
            ({'season': 2, 'start': 3, 'end': 10,
              'is_complete': False}, 'S02E03-E10'),
            ({'season': 4, 'start': 5, 'end': 5,
              'is_complete': False}, 'S04E05'),
            ({'season': None, 'start': 1, 'end': 30,
              'is_complete': True}, 'E01-E30整包'),
            ({'season': 3, 'start': None, 'end': 999,
              'is_complete': True}, 'S03全集（集数未知）'),
            ({'season': 1, 'start': 1, 'end': 8, 'is_complete': True,
              'segments': [
                  {'season': 1, 'start': 1, 'end': 8,
                   'is_complete': True},
                  {'season': 2, 'start': 1, 'end': 6,
                   'is_complete': False}]},
             'S01E01-E08整包、S02E01-E06'),
        ]
        for info, want in cases:
            with self.subTest(want=want):
                self.assertEqual(plugin._range_text(info), want)

    def test_run_stats_title_shows_range_not_latest(self):
        msgs = [
            ("Re0·《甲剧》→115网盘：来源Re0，候选3条，最新S02第10集，"
             "已有S02E02，上限10分；Re0已转存S02E03-E10，10分：已转存",
             '《甲剧》转存 S02E03-E10 · 10分'),
            ("盘搜·《乙剧》→光鸭：来源盘搜，候选1条，最新S01第8集，"
             "已有暂无，0分；盘搜已转存S01E01-E08整包，0分：已转存",
             '《乙剧》转存 S01E01-E08整包 · 0分'),
            ("栖影·《丙剧》→123网盘：来源栖影，候选2条，"
             "最新S03E01-E06整包（丙剧全集）2160P 5分 分享者李四 "
             "已有暂无 上限10分 已解锁转存：已转存",
             '《丙剧》转存 S03E01-E06整包 · 5分'),
        ]
        for msg, want in msgs:
            with self.subTest(want=want):
                self.assertEqual(plugin._run_stats(msg)['summary'], want)

    def test_cand_detail_range(self):
        d = plugin._cand_detail(cand(2, 3, 10))
        self.assertEqual(d['episode'], 'S02E03-E10')
        d = plugin._cand_detail(cand(1, 1, 12, complete=True))
        self.assertEqual(d['episode'], 'S01E01-E12整包')


class BodyDetailsRound(unittest.TestCase):
    def test_other_round_transfer_not_counted_this_round(self):
        run = {'started_at': '2026-12-31T10:00:00+08:00'}
        batch = [
            cand(1, 1, 12, complete=True, title='整包甲',
                 at='2026-12-31T10:01:00+08:00'),
            # 同一整包候选行被后轮更新成已转存：不叠进本轮
            cand(1, 1, 12, complete=True, title='整包乙',
                 at='2026-12-31T12:30:00+08:00'),
            cand(1, 1, 12, complete=True, title='整包丙',
                 at='2026-12-31T15:00:00+08:00'),
        ]
        details = plugin._body_details(batch, run, {}, 7)
        self.assertEqual(
            [d['status'] for d in details],
            ['已转存', '已转存（其他轮次）', '已转存（其他轮次）'])

    def test_identical_details_count_preserved(self):
        run = {'started_at': 1767000000}
        batch = [cand(2, 3, 10, at=1767000060) for _ in range(3)]
        self.assertEqual(len(plugin._body_details(batch, run, {}, 7)), 3)


class HistoryOrder(unittest.TestCase):
    def test_items_desc_mixed_time_formats(self):
        rows = [
            {'id': 'old', 'at': 1000, 'status': 'done',
             'message': 'Re0·《甲剧》→115网盘：来源Re0，候选1条；无新集，跳过'},
            {'id': 'new', 'at': 3000, 'status': 'done',
             'message': 'Re0·《乙剧》→115网盘：来源Re0，候选1条；无新集，跳过'},
            {'id': 'mid', 'at': 2000, 'status': 'done',
             'message': 'Re0·《丙剧》→115网盘：来源Re0，候选1条；无新集，跳过'},
        ]
        body = [{'id': 9, 'started_at': '1970-01-01T00:41:40+00:00',
                 'subscription_id': 7, 'title': '丁剧',
                 'status': 'success', 'details': [],
                 'transferred_count': 0, 'selected_count': 1}]
        items = plugin._history_items(rows, [], body, {7: '丁剧'})
        self.assertEqual([i['at'] for i in items],
                         [3000, 2500, 2000, 1000])


def merge(items):
    js = (ROOT / 'page.js').read_text(encoding='utf-8')
    functions = js[js.index('function histAt'):js.index('function histTable')]
    script = ("const data = {subs:[]}; let histSub=null;\n" + functions +
              """
const items = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = mergeHistRounds(items);
console.log(JSON.stringify(out.map(c => ({
  kind: c.kind, id: c.id, at: c.at,
  body: (c.mergedBody || []).map(b => b.id),
  ledger: (c.mergedLedger || []).map(e => e.id),
}))));
""")
    r = subprocess.run(['node', '-e', script], check=True,
                       input=json.dumps(items), capture_output=True,
                       encoding='utf-8')
    return json.loads(r.stdout)


def chase(cid, at, title, finished=None):
    return {'kind': 'chase', 'id': cid, 'at': at,
            'finished_at': finished, 'status': 'done',
            'message': '《%s》' % title,
            'stats': {'titles': [title], 'rows': []}, 'changed': True}


def body(bid, at, title):
    return {'kind': 'body', 'id': bid, 'at': at, 'title': title,
            'details': [], 'changed': True}


class FrontendMerge(unittest.TestCase):
    def test_each_round_gets_only_its_own_body_desc(self):
        items = [
            chase('c1', 1000, '甲剧', finished=1060),
            body('b1', 1010, '甲剧'),
            chase('c2', 2000, '甲剧', finished=2060),
            body('b2', 2010, '甲剧'),
            chase('c3', 3000, '乙剧', finished=3060),
            body('b3', 3010, '乙剧'),
        ]
        out = merge(items)
        self.assertEqual([c['id'] for c in out], ['c3', 'c2', 'c1'])
        self.assertEqual([c['body'] for c in out],
                         [['b3'], ['b2'], ['b1']])

    def test_later_bodies_do_not_stack_into_visible_round(self):
        # 后两轮追更记录不可见时，后轮本体明细独立成卡，
        # 不叠进唯一可见的那一轮。
        items = [
            chase('c1', 1000, '甲剧', finished=1060),
            body('b1', 1010, '甲剧'),
            body('b2', 1310, '甲剧'),
            body('b3', 1610, '甲剧'),
        ]
        out = merge(items)
        by_id = {c['id']: c for c in out}
        self.assertEqual(by_id['c1']['body'], ['b1'])
        self.assertEqual([c['id'] for c in out],
                         ['b3', 'b2', 'c1'])

    def test_ledger_per_target_not_stacked(self):
        def ledger(lid, at, target):
            return {'kind': 'ledger', 'id': lid, 'at': at,
                    'title': '丙剧', 'changed': True,
                    'ledger': {'target': target,
                               'subscription_title': '丙剧'}}
        items = [chase('c1', 1000, '丙剧', finished=1120),
                 ledger('l1', 1030, '115'),
                 ledger('l2', 1040, '123'),
                 ledger('l3', 1050, '115')]
        out = merge(items)
        by_id = {c['id']: c for c in out}
        self.assertEqual(sorted(by_id['c1']['ledger']), ['l1', 'l2'])
        self.assertIn('l3', by_id)


class Version(unittest.TestCase):
    def test_version(self):
        manifest = json.loads((ROOT / 'plugin.json').read_text())
        self.assertEqual(manifest['version'], plugin.__version__)
        self.assertTrue((ROOT / 'README.md').read_text()
                        .startswith('# 追更订阅 v' + manifest['version']))


if __name__ == '__main__':
    unittest.main()
