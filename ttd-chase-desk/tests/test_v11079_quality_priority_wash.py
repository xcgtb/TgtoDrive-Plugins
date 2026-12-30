import json, pathlib, sys, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import plugin as M

SID, TARGET = 26, '115'
KEY = (SID, TARGET, 1)

def qual(res, tag=0, size=0):
    return {'res': res, 'tag': tag, 'size': size,
            'rank': (res, tag, 0, 0, 0, 0, 0, size), 'attrs': {}}

Q1080, Q2160 = qual(3), qual(4)

def episodes(eps):
    return {KEY: {'eps': set(eps), 'baseline': True, 'floor': 0}}

def classify(start, end, have_end, q, quality, eps):
    info = {'season': 1, 'start': start, 'end': end,
            'is_complete': False}
    return M._classify_segments(
        info, '', eps, SID, TARGET, {KEY: have_end}, q, quality, {},
        sub={'id': SID, 'media_type': 'tv'})[0]

class MoviePriority(unittest.TestCase):
    def test_quality_before_points(self):
        # 追新第一、画质第二、积分第三：付费4K压零分1080p，
        # 上限内不为省分降画质（与剧集一致）
        info = {'season': None, 'start': 1, 'end': 1}
        zero_hd = M._pool_key(None, info, 0, Q1080, movie=True)
        paid_4k = M._pool_key(None, info, 5, Q2160, movie=True)
        self.assertLess(paid_4k, zero_hd)

    def test_same_quality_cheaper_first(self):
        info = {'season': None, 'start': 1, 'end': 1}
        self.assertLess(
            M._pool_key(None, info, 0, Q2160, movie=True),
            M._pool_key(None, info, 5, Q2160, movie=True))

    def test_share_before_offline(self):
        info = {'season': None, 'start': 1, 'end': 1}
        self.assertLess(
            M._pool_key(None, info, 5, Q2160, movie=True),
            M._pool_key(None, info, 0, Q2160, movie=True,
                        offline=True))

class WashPerEpisode(unittest.TestCase):
    def test_progress34_washes_ep33(self):
        # 《广州风云》：E33 1080p 已入库、进度已涨到34，
        # E33 单集 4K 候选仍判 wash，不被终点集判定挡掉
        quality = {KEY: {'episode': 34, **Q2160, 'source': '栖影',
                         'eps': {'33': dict(Q1080),
                                 '34': dict(Q2160)}}}
        eps = episodes(range(1, 35))
        self.assertEqual(
            classify(33, 33, 34, Q2160, quality, eps), 'wash')

    def test_legacy_ledger_migrates(self):
        # 旧账本只有每季最新一集（顶层 episode=33 1080p），
        # 进度已34：迁移回退认出 E33 账，4K 单集判 wash
        quality = {KEY: {'episode': 33, **Q1080, 'source': '栖影'}}
        eps = episodes(range(1, 35))
        self.assertEqual(
            classify(33, 33, 34, Q2160, quality, eps), 'wash')
        per_ep = M._effective_episode_quality(quality, SID, TARGET, 1)
        self.assertEqual(per_ep[33]['res'], 3)

    def test_gap_and_wash_one_round(self):
        # 缺口31/32 + E33 1080p：4K 包覆盖31-33 一轮判 gap
        # 优先补缺口整包转；单集 E33 4K 判 wash
        quality = {KEY: {'episode': 33, **Q1080, 'source': '栖影',
                         'eps': {'33': dict(Q1080)}}}
        eps = episodes(list(range(1, 31)) + [33])
        self.assertEqual(
            classify(31, 33, 33, Q2160, quality, eps), 'gap')
        self.assertEqual(
            classify(33, 33, 33, Q2160, quality, eps), 'wash')

    def test_same_quality_and_unknown_skip(self):
        quality = {KEY: {'episode': 34, **Q2160, 'source': '栖影',
                         'eps': {'33': dict(Q1080),
                                 '34': dict(Q2160)}}}
        eps = episodes(range(1, 35))
        # 同画质不洗
        self.assertEqual(
            classify(33, 33, 34, Q1080, quality, eps), 'skip')
        # 账本没记的集不猜不洗
        self.assertEqual(
            classify(32, 32, 34, Q2160, quality, eps), 'skip')

    def test_record_keeps_low_episode_ledger(self):
        # 旧账顶层 E33 1080p，E34 2160p 入库记账后 E33 账
        # 迁移保留；再洗 E33 更新按集账、顶层仍是34，洗完判 skip
        quality = {KEY: {'episode': 33, **Q1080, 'source': '栖影'}}
        with tempfile.TemporaryDirectory() as d:
            ctx = {'data_dir': d}
            M._record_quality(ctx, quality, KEY, 34, Q2160, '栖影',
                              eps={34})
            ent = quality[KEY]
            self.assertEqual(ent['episode'], 34)
            self.assertEqual(ent['eps']['33']['res'], 3)
            self.assertEqual(ent['eps']['34']['res'], 4)
            eps = episodes(range(1, 35))
            self.assertEqual(
                classify(33, 33, 34, Q2160, quality, eps), 'wash')
            M._record_quality(ctx, quality, KEY, 33, Q2160, '盘搜',
                              eps={33})
            ent = quality[KEY]
            self.assertEqual(ent['episode'], 34)
            self.assertEqual(ent['eps']['33']['res'], 4)
            self.assertEqual(
                classify(33, 33, 34, Q2160, quality, eps), 'skip')
            # 落盘读回按集账还在
            loaded = M._load_quality(ctx)
            self.assertEqual(loaded[KEY]['eps']['33']['res'], 4)

    def test_low_pack_does_not_downgrade_ledger(self):
        # 低画质合包覆盖已记高画质集：按集账只升不降
        quality = {KEY: {'episode': 33, **Q2160, 'source': '栖影',
                         'eps': {'33': dict(Q2160)}}}
        with tempfile.TemporaryDirectory() as d:
            M._record_quality({'data_dir': d}, quality, KEY, 33,
                              Q1080, '盘搜', eps={31, 32, 33})
        self.assertEqual(quality[KEY]['eps']['33']['res'], 4)
        self.assertEqual(quality[KEY]['eps']['31']['res'], 3)

class VersionAligned(unittest.TestCase):
    def test_version(self):
        j = json.loads((pathlib.Path(__file__).parents[1]
                        / 'plugin.json').read_text())
        self.assertEqual(M.__version__, j['version'])

if __name__ == '__main__':
    unittest.main()
