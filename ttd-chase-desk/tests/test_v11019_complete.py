"""v1.10.19 回归：全集集数未知哨兵 999 不显示/不写进度/不挡新集。"""
import importlib.util
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ttd_chase_v11019',
                                              ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sub():
    return {'id': 17, 'title': '嫁金钗', 'enabled': True,
            'target_provider': '115', 'tmdb_id': 1, 'media_type': 'tv',
            'interval_minutes': 360,
            'preferences': {'max_points': 10},
            'rules': [{'id': 1, 'target_provider': '115', 'enabled': True,
                       'max_points': 10,
                       'preferences': {'max_points': 10}}]}


def cand(cid, status, **kw):
    c = {'source': 'hdhive', 'provider': '115', 'target_provider': '115',
         'slug': 's%d' % cid, 'share_url': 'https://115.com/s/%d' % cid,
         'unlock_points': 0, 'is_unlocked': True}
    c.update(kw)
    return {'id': cid, 'subscription_id': 17, 'status': status,
            'candidate': c}


class Sentinel(unittest.TestCase):
    def test_text_and_known_end(self):
        info = plugin._cand_episode(cand(1, 'skipped', is_complete=True,
                                         episode_end=None))
        self.assertTrue(plugin._is_complete_unknown(info))
        self.assertEqual(0, plugin._known_end(info))
        self.assertEqual('全集（集数未知）',
                         plugin._ep_text(None, 999, True))
        d = plugin._cand_detail(cand(1, 'skipped', is_complete=True,
                                     episode_end=None, remark='全集'))
        self.assertEqual('全集（集数未知）', d['episode'])

    def test_stock_999_migrates_to_marker(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(json.dumps(
                {'17|115|': 999, '26|115|1': 24}))
            ctx = {'data_dir': td}
            self.assertEqual({(26, '115', 1): 24},
                             plugin._load_progress(ctx))
            self.assertEqual({(17, '115', None): None},
                             plugin._load_complete(ctx))
            self.assertEqual(
                '第30集（季未知）、全集（集数未知）',
                plugin._have_text({(17, '115', None): 30}, 17, '115',
                                  {(17, '115', None): None}))

    def run_chase(self, cands, td):
        transfers = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            if '/candidates' in url:
                return FakeResp(json.dumps({'data': cands}).encode())
            if url.endswith('/subscriptions'):
                return FakeResp(json.dumps({'data': [sub()]}).encode())
            if url.endswith('/resources/transfer'):
                transfers.append(json.loads(req.data.decode()))
                return FakeResp(json.dumps({'message': '已转存'}).encode())
            return FakeResp(json.dumps({'success': True}).encode())

        with mock.patch.object(urllib.request, 'urlopen', fake_urlopen):
            msg = plugin.chase_fix(
                {'token': 't', 'hdhaven_enabled': False,
                 'manual_force': True},
                {'data_dir': td})
        return msg, transfers

    def test_have30_unknown_pack_not_retransferred(self):
        # 已转 30 集全 + 5 条未知全集包候选：不重复转，记录无 999
        cands = [cand(1, 'transferred', is_complete=True,
                      episode_start=1, episode_end=30, remark='30集全')]
        cands += [cand(10 + i, 'skipped', is_complete=True,
                       episode_end=None, remark='全集')
                  for i in range(5)]
        with tempfile.TemporaryDirectory() as td:
            Path(td, 'chase_progress.json').write_text(json.dumps(
                {'17|115|': 999}))
            msg, transfers = self.run_chase(cands, td)
            self.assertEqual([], transfers)
            self.assertNotIn('999', msg)
            self.assertIn('全集（集数未知）', msg)
            self.assertIn('第30集', msg)
            progress = json.loads(
                Path(td, 'chase_progress.json').read_text())
            self.assertEqual(30, progress['17|115|'])
            complete = json.loads(
                Path(td, 'chase_complete.json').read_text())
            self.assertEqual(30, complete['17|115|'])

    def test_known_episode_preferred_over_unknown_pack(self):
        cands = [cand(1, 'skipped', is_complete=True, episode_end=None),
                 cand(2, 'skipped', episode_end=31)]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(cands, td)
            self.assertEqual(1, len(transfers))
            self.assertEqual(2, transfers[0]['candidate_item_id'])
            self.assertIn('已转存第31集', msg)
            self.assertNotIn('999', msg)

    def test_unknown_pack_once_then_marker_blocks(self):
        cands = [cand(1, 'skipped', is_complete=True, episode_end=None)]
        with tempfile.TemporaryDirectory() as td:
            msg, transfers = self.run_chase(cands, td)
            self.assertEqual(1, len(transfers))
            self.assertIn('已转存全集（集数未知）', msg)
            self.assertFalse(Path(td, 'chase_progress.json').exists()
                             and '999' in Path(
                                 td, 'chase_progress.json').read_text())
            msg2, transfers2 = self.run_chase(cands, td)
            self.assertEqual([], transfers2)
            self.assertIn('不重复转整包', msg2)
            # 更高已知集数仍可追
            msg3, transfers3 = self.run_chase(
                [cand(3, 'skipped', episode_end=31)], td)
            self.assertEqual(1, len(transfers3))
            self.assertIn('已转存第31集', msg3)


if __name__ == '__main__':
    unittest.main()
