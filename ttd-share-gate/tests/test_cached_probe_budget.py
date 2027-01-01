import time
import unittest
from unittest.mock import Mock
from test_share_gate_g1_g5 import plugin as p


class TestCachedProbe(unittest.TestCase):
    def test_rotate_300_with_60_pages(self):
        units = [dict(fid=str(i), name=str(i), is_dir=True) for i in range(300)]
        ctx = Mock()
        ctx.list115.return_value = []
        cache = {u['fid']: dict(quick_fp=p.quick_fp_from_entries([])) for u in units}
        for i in range(5):
            candidates = []
            budget = p._ProbeBudget(time.time() + 10)
            p._probe_cached(ctx, units, cache, candidates, budget)
            self.assertEqual(ctx.list115.call_count, (i + 1) * 60)
            self.assertFalse(candidates)
        self.assertTrue(all(c.get('probed_at') for c in cache.values()))

    def test_actual_pagination_and_no_partial_decision(self):
        ctx = object.__new__(p.Ctx)
        ctx.api115 = Mock(return_value=dict(state=True, count=1001,
                          data=[dict(fid=str(i + 1), n='ep') for i in range(1000)]))
        candidates = []
        cache = {'x': {'quick_fp': 'old'}}
        unit = dict(fid='x', name='剧', is_dir=True)
        p._probe_cached(ctx, [unit], cache, candidates, p._ProbeBudget(time.time()+5, 1))
        self.assertEqual(ctx.api115.call_count, 1)
        self.assertFalse(candidates)
        self.assertNotIn('quick_fp', cache['x'])

    def test_deep_change_single_file_and_deadline(self):
        ctx = object.__new__(p.Ctx)
        tree = {'x': [dict(cid='a', n='S01')], 'a': [dict(cid='b', n='4K')], 'b': []}
        ctx.list115 = Mock(side_effect=tree.get)
        unit = dict(fid='x', name='剧', is_dir=True)
        before = p.quick_fp_live(ctx, unit)
        self.assertEqual(before, p.quick_fp_from_entries(ctx.walk('x')))
        tree['b'].append(dict(fid='f', n='E01.mkv'))
        self.assertNotEqual(before, p.quick_fp_live(ctx, unit))
        self.assertEqual(p.quick_fp_live(ctx, unit), p.quick_fp_from_entries(ctx.walk('x')))
        ctx.list115.reset_mock()
        self.assertEqual(p.quick_fp_live(ctx, dict(fid='f', name='E01.mkv')),
                         p.quick_fp_from_entries([dict(fid='f', path='E01.mkv')]))
        cache = {'x': {'quick_fp': before}}
        p._probe_cached(ctx, [unit], cache, [], p._ProbeBudget(time.time()-1))
        ctx.list115.assert_not_called()
        self.assertEqual(cache['x']['quick_fp'], before)
