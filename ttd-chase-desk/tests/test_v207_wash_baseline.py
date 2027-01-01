"""v2.0.7 回归：洗版基准不被低画质旧包重放降档。

哈利·波特样本：已有 S01E02，今早 6 次纯洗版逐个往下洗，
约 35 分不必要。根因顶层基准每轮被已转候选重放覆盖回
最低版，分类又回退顶层基准比。
"""
import itertools
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

SID, TARGET = 79, '115'
KEY = (SID, TARGET, 1)
GB = 1024 ** 3


def qual(dyn, size_gb):
    size = int(size_gb * GB)
    return {'res': 4, 'tag': 5, 'size': size,
            'rank': (4, dyn, 0, 0, 0, 0, 0, size), 'attrs': {}}


OLD = qual(5, 8.5)     # 最初通用 DV 版
MID = qual(6, 18.4)    # 优于 OLD、差于 BEST
BEST = qual(8, 18.06)  # 已转最好版 DoVi P5 大包
BETTER = qual(9, 18.0)


def episodes():
    return {KEY: {'eps': {1, 2}, 'baseline': True, 'floor': 0}}


def classify(q, quality):
    info = {'season': 1, 'start': 1, 'end': 2, 'is_complete': False}
    return M._classify_segments(
        info, '', episodes(), SID, TARGET, {KEY: 2}, q, quality,
        {}, sub={'id': SID, 'media_type': 'tv'})[0]


class WashBaseline(unittest.TestCase):
    def record_all(self, packs):
        quality = {}
        with tempfile.TemporaryDirectory() as td:
            for q in packs:
                M._record_quality({'data_dir': td}, quality, KEY, 2,
                                  q, 'Re0', eps={1, 2})
        return quality

    def test_same_rank_replay_keeps_larger_per_episode(self):
        for sizes in ((14, 10), (10, 14)):
            quality = self.record_all([qual(5, n) for n in sizes])
            for ep in ("1", "2"):
                self.assertEqual(quality[KEY]["eps"][ep]["size"], 14 * GB)
            self.assertEqual(classify(qual(5, 16), quality), "skip")
            self.assertEqual(classify(qual(5, 21), quality), "wash")

    def test_replay_any_order_top_not_downgraded(self):
        for packs in itertools.permutations([OLD, MID, BEST]):
            quality = self.record_all(packs)
            top = quality[KEY]
            self.assertEqual(BEST['rank'], tuple(top['rank']), packs)
            self.assertEqual(2, top['episode'])

    def test_candidate_worse_than_best_skips(self):
        quality = self.record_all([BEST, OLD])
        self.assertEqual('skip', classify(MID, quality))
        self.assertEqual('skip', classify(OLD, quality))

    def test_true_better_still_washes(self):
        quality = self.record_all([OLD, BEST])
        self.assertEqual('wash', classify(BETTER, quality))

    def test_stock_downgraded_top_heals_from_per_episode(self):
        # 存量账本顶层已降档为 OLD，按集账仍有 BEST
        quality = {KEY: {'episode': 2, **OLD, 'source': 'Re0',
                         'eps': {'1': dict(BEST), '2': dict(BEST)}}}
        eff = M._effective_quality(quality, SID, TARGET, 1)
        self.assertEqual(BEST['rank'], tuple(eff['rank']))
        self.assertEqual('skip', classify(MID, quality))

    def test_per_episode_low_episode_still_washes(self):
        # E1 低画质、E2 高画质：只洗 E1 的候选照常 wash，
        # 不被顶层最高基准挡掉
        quality = {KEY: {'episode': 2, **BEST, 'source': 'Re0',
                         'eps': {'1': dict(OLD), '2': dict(BEST)}}}
        info = {'season': 1, 'start': 1, 'end': 1,
                'is_complete': False}
        kind = M._classify_segments(
            info, '', episodes(), SID, TARGET, {KEY: 2}, MID,
            quality, {}, sub={'id': SID, 'media_type': 'tv'})[0]
        self.assertEqual('wash', kind)


if __name__ == '__main__':
    unittest.main()
