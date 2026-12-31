"""v1.10.84 回归：编辑弹窗秒开，不串行等慢接口。

根因：openEdit 先 await providers、再 await edit_meta（TMDB 季数
+洗版策略），全等完才 modal，实测 2-3 秒。修：弹窗先用已有
数据弹出，两路并行异步补；后端 _edit_meta 两路并行读。
"""
import importlib.util, re, threading, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'ttd_chase_v11084', ROOT / 'plugin.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)
PAGE = (ROOT / 'page.js').read_text(encoding='utf-8')


def open_edit_body():
    start = PAGE.index('function openEdit(id)')
    end = PAGE.index("$('#ed-save').addEventListener", start)
    return PAGE[start:end]


class EditFastOpen(unittest.TestCase):
    def test_modal_before_slow_calls(self):
        body = open_edit_body()
        self.assertNotIn('await loadProviders()', body)
        self.assertNotIn('await loadEditMeta(x)', body)
        # 弹窗渲染在慢接口发起之前
        self.assertLess(body.index("modal('编辑订阅'"),
                        body.index('Promise.all([loadProviders()'))
        # 两路并行、回来补丁式更新
        self.assertIn('Promise.all([loadProviders(), loadEditMeta(x)])',
                      body)
        self.assertIn('patchEditMeta(x, meta, seq)', body)

    def test_patch_preserves_user_input_and_stale_guard(self):
        start = PAGE.index('function patchEditMeta')
        body = PAGE[start:PAGE.index('function openEdit(id)', start)]
        self.assertIn('seq !== editSeq', body)
        self.assertIn("$('#cd-modal').hidden", body)
        # 季号取当前表单值、网盘勾选取当前勾选，不覆盖用户已改
        self.assertIn("Number($('#ed-season').value || 0)", body)
        self.assertIn("[data-disk]:checked", body)

    def test_providers_loaded_on_edit_not_prefetched(self):
        # v1.10.91：providers 不预取，编辑/添加时再取走串行队列
        load = PAGE[PAGE.index('async function load()'):
                    PAGE.index("root.querySelectorAll('[data-tab]')", PAGE.index('async function load()'))]
        self.assertNotIn('loadProviders', load)
        self.assertIn('loadProviders()',
                      PAGE[PAGE.index('function openEdit'):])
        self.assertIn("call('list_subs', { light: true })", PAGE)

    def test_edit_meta_parallel(self):
        # 两路各睡 0.4 秒：串行 >=0.8，并行应明显更短
        def slow_detail(context, sub, fetch):
            time.sleep(0.4)
            return {'number_of_seasons': 1, 'number_of_episodes': 9}

        def slow_strategies(req):
            time.sleep(0.4)
            return {}

        with mock.patch.object(plugin, '_tmdb_detail', slow_detail), \
                mock.patch.object(plugin, '_fetch_wash_strategies',
                                  slow_strategies):
            t0 = time.time()
            out = plugin._edit_meta(
                {}, {'tmdb_id': 1, 'media_type': 'tv'}, {})
            elapsed = time.time() - t0
        self.assertLess(elapsed, 0.75)
        self.assertEqual(out['seasons'],
                         [{'season': 1, 'episode_count': 9}])


if __name__ == '__main__':
    unittest.main()
