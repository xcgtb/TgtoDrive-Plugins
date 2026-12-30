import sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

PAGE = (Path(__file__).resolve().parents[1] / 'page.js').read_text(
    encoding='utf-8')
SUB = {'id': 26, 'title': '广州风云', 'tmdb_id': 233970,
       'media_type': 'tv', 'enabled': True,
       'rules': [{'target_provider': '115', 'max_points': 0,
                  'preferences': {'max_points': 0}}],
       'preferences': {'max_points': 0}}


class LightList(unittest.TestCase):
    def _run(self, light):
        calls = []
        def fake_req(params, path, method='GET', data=None, timeout=None):
            calls.append(path)
            if path == '/api/media/subscriptions':
                return {'data': [dict(SUB)]}
            return {'data': []}
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(M, '_page_req', fake_req), \
                    mock.patch.object(M, '_merge_inventory') as inv, \
                    mock.patch.object(M, '_derive_stopped_tmdb') as der, \
                    mock.patch.object(M, '_candidates_for_subs',
                                      return_value=[]) as cand:
                out = M._list_subs({'token': 'x'}, {'data_dir': td},
                                   light=light)
        return out, calls, inv, der, cand

    def test_light_skips_heavy(self):
        out, calls, inv, der, cand = self._run(True)
        self.assertTrue(out['light'])
        self.assertTrue(out['patch_pending'])
        self.assertEqual(len(out['subs']), 1)
        inv.assert_not_called(); der.assert_not_called()
        cand.assert_not_called()
        self.assertFalse(any('candidates' in c for c in calls))

    def test_full_does_heavy(self):
        out, _calls, inv, der, cand = self._run(False)
        self.assertFalse(out['light'])
        inv.assert_called(); cand.assert_called()


class CandidatesPerSub(unittest.TestCase):
    def test_filtered_query(self):
        seen = []
        def fake_req(params, path, method='GET', data=None, timeout=None):
            seen.append(path)
            sid = int(path.rsplit('=', 1)[1])
            return {'data': [{'id': sid, 'subscription_id': sid},
                             {'id': 99, 'subscription_id': 999}]}
        with mock.patch.object(M, '_page_req', fake_req):
            out = M._candidates_for_subs({}, [{'id': 1}, {'id': 2}])
        self.assertEqual(sorted(c['subscription_id'] for c in out), [1, 2])
        self.assertTrue(all('subscription_id=' in p for p in seen))
        self.assertFalse(any('limit=300' in p for p in seen))


class InventoryCacheRoots(unittest.TestCase):
    def test_mapped_roots_only_and_ttl(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / '115网盘' / '影视媒体库'
            title = root / '剧集' / '广州风云 (2026) {tmdb-233970}' / 'Season 1'
            title.mkdir(parents=True)
            (title / '广州风云.S01E36.strm').write_text('x')
            base = Path(td)
            sub = dict(SUB)
            sub['rules'] = [{'target_provider': '115',
                             'strm_dir': str(root)}]
            M._INVENTORY_CACHE.clear()
            with mock.patch.object(M, '_inventory_roots',
                                   return_value=({root: {'115'}},
                                                 {'115'}, set())) as roots:
                first = M._inventory_eps([sub], bases=[base],
                                         cache_ttl=60)
                # 删文件后 TTL 内仍走缓存，不重扫
                (title / '广州风云.S01E36.strm').unlink()
                second = M._inventory_eps([sub], bases=[base],
                                          cache_ttl=60)
            self.assertEqual(first, second)
            self.assertIn(36, first[(233970, '115')][1])


class PageFastStatic(unittest.TestCase):
    def test_page_paths(self):
        self.assertIn("call('list_subs', { light: true })", PAGE)
        self.assertIn('list_subs_patch', PAGE)
        self.assertIn('applyListPatch', PAGE)
        self.assertIn('seq !== listSeq', PAGE)
        self.assertIn("posterSrc(u, 'w342')", PAGE)
        self.assertIn('检查运行中，稍等', PAGE)
        self.assertIn('TTD.call(\'providers\')', PAGE)
        self.assertNotIn('setTimeout(r, 1500)', PAGE)


if __name__ == '__main__':
    unittest.main()
