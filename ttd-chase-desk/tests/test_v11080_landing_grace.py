import sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

SUB = {'id': 26, 'title': '广州风云', 'tmdb_id': 233970,
       'media_type': 'tv', 'rules': [{'target_provider': '115'}]}
T0 = 1_700_000_000.0  # 19:45 转存时刻（相对）

def _inventory(td, eps):
    title = (Path(td) / '115网盘' / '影视媒体库' / '剧集'
             / '广州风云 (2026) {tmdb-233970}' / 'Season 1')
    title.mkdir(parents=True, exist_ok=True)
    for f in title.glob('*.strm'):
        f.unlink()
    for ep in eps:
        (title / ('广州风云.2026.S01E%02d.strm' % ep)).write_text('x')

def _episodes(pending_ts=T0):
    return {
        (26, '115', 1): {'eps': set(range(1, 31)) | {33},
                         'floor': 0, 'baseline': True,
                         'pending': {}},
        (26, '115', None): {
            'eps': {31, 32, 33, 34, 35, 36}, 'floor': 28,
            'baseline': False,
            'pending': ({e: pending_ts for e in range(31, 37)}
                        if pending_ts else {})},
    }

class LandingGrace(unittest.TestCase):
    def test_only_unknown_pending_changes_and_survives_reload(self):
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, [33])
            ctx = {'data_dir': td}
            episodes = _episodes()
            episodes[26, '115', 1]['eps'] = {33}
            episodes[26, '115', None].update(eps={33}, pending={33: T0})
            M._save_episodes(ctx, episodes)
            with mock.patch.object(M, '_STRM_BASES', (td,)):
                M._merge_inventory(ctx, [SUB], {}, M._load_episodes(ctx), now=T0 + 30)
            self.assertEqual(M._load_episodes(ctx)[26, '115', None]['pending'], {})

    def test_disk_scope_and_collision(self):
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, [31, 33])
            subs = [SUB, dict(SUB, id=27), dict(SUB, id=28, media_type="movie")]
            with mock.patch.object(M, '_STRM_BASES', (td,)):
                have = {}
                M._merge_inventory({'data_dir':td}, subs, have, {})
                self.assertEqual(have, {(26,'115',1):33, (27,'115',1):33})
                with mock.patch.object(M.os, 'walk', side_effect=PermissionError):
                    self.assertEqual(M._inventory_eps([SUB]), {})

    def test_landed_across_buckets_survives_reload(self):
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, [33])
            episodes = _episodes()
            self._merge(td, episodes, T0 + 60)
            stored = M._load_episodes({'data_dir':td})
            self.assertNotIn(33, stored[(26, '115', None)]['pending'])

    def test_title_is_not_a_provider(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "作品 (2026) {tmdb-11501}"
            d.mkdir()
            (d / "S01E01.strm").write_text("x")
            sub = dict(SUB, tmdb_id=11501, rules=[{'target_provider':'115'}, {'target_provider':'123'}])
            with mock.patch.object(M, '_STRM_BASES', (td,)):
                have = {}
                inv = M._merge_inventory({'data_dir':td}, [sub], have, {})
                self.assertIn((11501, None), inv)
                self.assertEqual(have, {})

    def _merge(self, td, episodes, now):
        have = {(26, '115', 1): 30, (26, '115', None): 36}
        with mock.patch.object(M, '_STRM_BASES', (td,)):
            M._merge_inventory({'data_dir': td}, [SUB], have,
                               episodes, progress=dict(have),
                               now=now)
        return have

    def test_within_grace_no_gap_no_revoke(self):
        # 19:45 转31-36，20:00 检查（15分钟后）：库存只有1-30+33，
        # 31/32 等待落地，不撤销不挂缺口，不重复补转
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, list(range(1, 31)) + [33])
            eps = _episodes()
            self._merge(td, eps, T0 + 900)
            eff, _f, _b = M._effective_episodes(eps, 26, '115', 1)
            self.assertIn(31, eff); self.assertIn(32, eff)
            self.assertEqual(
                M._gap_eps(eps, 26, '115', 1, 33), set())
            self.assertEqual(
                M._waiting_eps(eps, 26, '115', 1, now=T0 + 900),
                {31, 32, 33, 34, 35, 36} - {33})
            # 同画质候选覆盖31/32：skip，不重复转
            info = {'season': 1, 'start': 31, 'end': 32}
            kind, _c, _g = M._classify_episode(
                info, '第31-32集', eps, 26, '115', 36,
                {'res': 1080, 'tag': 0}, None, False,
                ep_quality={31: {'res': 1080, 'tag': 0},
                            32: {'res': 1080, 'tag': 0}})
            self.assertEqual(kind, 'skip')

    def test_grace_4k_still_washes(self):
        # 宽限内1080p等待落地时出4K：画质第二，仍可洗版
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, list(range(1, 31)) + [33])
            eps = _episodes()
            self._merge(td, eps, T0 + 900)
            info = {'season': 1, 'start': 31, 'end': 33}
            kind, _c, _g = M._classify_episode(
                info, '第31-33集', eps, 26, '115', 36,
                {'res': 2160, 'tag': 0}, None, False,
                ep_quality={31: {'res': 1080, 'tag': 0},
                            32: {'res': 1080, 'tag': 0},
                            33: {'res': 1080, 'tag': 0}})
            self.assertEqual(kind, 'wash')

    def test_after_grace_gap(self):
        # 超2小时仍未落地：撤销记账挂回缺口优先补
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, list(range(1, 31)) + [33])
            eps = _episodes()
            self._merge(td, eps, T0 + M.LANDING_GRACE_SECONDS + 60)
            eff, _f, _b = M._effective_episodes(eps, 26, '115', 1)
            self.assertNotIn(31, eff); self.assertNotIn(32, eff)
            self.assertEqual(
                M._gap_eps(eps, 26, '115', 1, 33), {31, 32})

    def test_landed_clears_waiting(self):
        # 落地后库存认到31-36：等待状态自动销
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, list(range(1, 37)))
            eps = _episodes()
            self._merge(td, eps, T0 + 2700)
            self.assertEqual(
                M._waiting_eps(eps, 26, '115', 1, now=T0 + 2700),
                set())
            self.assertEqual(eps[(26, '115', None)]['pending'], {})

    def test_old_ledger_no_timestamp(self):
        # 旧账无时间戳：按超宽限处理，不误挡（v1.10.78行为）
        with tempfile.TemporaryDirectory() as td:
            _inventory(td, list(range(1, 31)) + [33])
            eps = _episodes(pending_ts=None)
            self._merge(td, eps, T0 + 900)
            eff, _f, _b = M._effective_episodes(eps, 26, '115', 1)
            self.assertNotIn(31, eff)
            self.assertEqual(
                M._gap_eps(eps, 26, '115', 1, 33), {31, 32})

    def test_record_and_persist_pending(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {'data_dir': td}
            eps = {}
            M._record_episodes(ctx, eps, (26, '115', None),
                               {31, 32}, stock_floor=30,
                               transferred_at=T0)
            loaded = M._load_episodes(ctx)
            self.assertEqual(
                loaded[(26, '115', None)]['pending'],
                {31: T0, 32: T0})

if __name__ == '__main__':
    unittest.main()
