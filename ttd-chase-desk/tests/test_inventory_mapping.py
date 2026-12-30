"""本体目录映射、失败隔离、列表只读。"""
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M


class InventoryMapping(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.ctx = {'data_dir': temp.name}
        self.sub = {'id': 7, 'tmdb_id': 11501, 'media_type': 'tv', 'title': '甲',
                    'rules': [{'target_provider': p} for p in ('115', '123')]}
        self.params = {'token': 'dummy'}

    def put(self, folder, ep):
        show = folder / '甲 {tmdb-11501}' / 'Season 1'
        show.mkdir(parents=True, exist_ok=True)
        (show / ('甲.S01E%02d.strm' % ep)).write_text('x')

    def test_config_beats_names_and_scans_external_group(self):
        outside = self.base / '115网盘'
        default = self.base / '默认库'
        self.put(outside / '我的115网盘库', 4)
        self.put(default / '123网盘', 6)
        def get(params, path, **kwargs):
            if path.endswith('provider=123'):
                return {'groups': [{'strm_dir': str(outside), 'folder_name': '我的115网盘库'}]}
            if path == '/api/media/providers':
                return {'data': {'transfer': {'targets': {
                    '115': {'strm_root': str(default / '123网盘')}}}}}
            return {'groups': []}
        have = {}
        with mock.patch.object(M, '_page_req', get), mock.patch.object(M, '_STRM_BASES', (default,)):
            M._merge_inventory(self.ctx, [self.sub], have, {}, params=self.params)
        self.assertEqual(have, {(7, '115', 1): 6, (7, '123', 1): 4})

    def test_rule_path_and_ambiguous_mapping(self):
        root = self.base / '自建库'
        self.put(root, 3)
        self.sub['rules'][0]['save_path'] = str(root)
        self.assertIn((11501, '115'), M._inventory_eps([self.sub], [self.base]))
        self.sub['rules'][1]['strm_root'] = str(root)
        self.assertEqual(M._inventory_eps([self.sub], [self.base]), {})

    def test_fallback_is_logged_and_title_never_counts(self):
        self.put(self.base / '光鸭', 3)
        self.put(self.base / '我的115网盘库', 4)
        with mock.patch.object(M, '_page_req', side_effect=TimeoutError('private')), \
                self.assertLogs(M.__name__, 'WARNING') as logs:
            inv = M._inventory_eps([self.sub], [self.base], params=self.params)
        self.assertEqual(inv, {(11501, 'guangya'): {1: {3}}, (11501, None): {1: {4}}})
        self.assertIn('TimeoutError', str(logs.output))
        self.assertIn('回退', str(logs.output))
        self.assertNotIn('private', str(logs.output))

    def test_bad_directory_keeps_positive_hits_without_retracting(self):
        bad, good = self.base / 'a', self.base / 'b'
        self.put(bad / '115网盘', 1)
        self.put(good / '115网盘', 3)
        real = M.os.scandir
        def scan(path):
            if Path(path) == bad:
                raise PermissionError()
            return real(path)
        key = (7, '115', 1)
        episodes = {key: {'eps': {1, 2}, 'baseline': True, 'floor': 0}}
        with mock.patch.object(M.os, 'scandir', scan), mock.patch.object(M, '_STRM_BASES', (bad, good)):
            M._merge_inventory(self.ctx, [self.sub], {}, episodes)
            self.assertEqual(episodes[key]['eps'], {1, 2, 3})
            self.assertIn((11501, '115'), M._inventory_eps([self.sub], [self.base]))

    def test_missing_mapped_subdirectory_cannot_retract(self):
        library = self.base / '有效'
        self.put(library, 4)
        self.sub['rules'][0]['strm_root'] = str(library)
        self.sub['rules'][1]['strm_root'] = str(self.base / '未挂载')
        key = (7, '115', 1)
        episodes = {key: {'eps': {1, 2}, 'baseline': True, 'floor': 0}}
        with mock.patch.object(M, '_STRM_BASES', (self.base,)):
            M._merge_inventory(self.ctx, [self.sub], {}, episodes)
        self.assertEqual(episodes[key]['eps'], {1, 2, 4})

    def test_all_failed_logged(self):
        with mock.patch.object(M.os, 'scandir', side_effect=PermissionError()), \
                self.assertLogs(M.__name__, 'WARNING') as logs:
            self.assertEqual(M._inventory_eps([self.sub], [self.base]), {})
        self.assertIn('跳过本轮对账', str(logs.output))
        self.assertIn('PermissionError', str(logs.output))

    def test_browse_derives_without_writing_ledgers(self):
        cand = {'subscription_id': 7, 'status': 'transferred', 'candidate': {
            'target_provider': '115', 'season': 1, 'episode_start': 1,
            'episode_end': 3, 'is_complete': True, 'title': '甲 S01E01-E03 全3集'}}
        def get(params, path, **kwargs):
            if 'candidates?' in path:
                return [cand]
            if path.endswith('/subscriptions'):
                return [self.sub]
            return {}
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(M, '_page_req', get))
            stack.enter_context(mock.patch.object(M, '_STRM_BASES', (self.base,)))
            spies = [stack.enter_context(mock.patch.object(M, '_save_' + key))
                     for key in ('episodes', 'progress', 'complete', 'stopped')]
            result = M._list_subs(self.params, self.ctx)
            self.assertEqual(result['subs'][0]['targets'][0]['have_complete_ep'], 3)
            for spy in spies:
                spy.assert_not_called()
