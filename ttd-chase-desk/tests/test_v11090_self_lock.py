import re, unittest
from pathlib import Path
PAGE = (Path(__file__).resolve().parents[1] / 'page.js').read_text(encoding='utf-8')

class SelfLock(unittest.TestCase):
    def test_busy_regex_covers_running(self):
        # 本体 409 文案「正在运行，请稍候」必须进 busy 重试，不直接加载失败
        for msg in ('追更订阅 · 正在运行，请稍候', '正在处理其他操作', '稍后重试', 'busy'):
            self.assertRegex(msg, r'正在处理其他操作|正在运行|请稍候|稍后重试|busy')
        self.assertIn('正在运行|请稍候', PAGE)

    def test_providers_via_serial_queue(self):
        self.assertIn("call('providers')", PAGE)
        self.assertNotIn("TTD.call('providers')", PAGE)

    def test_no_providers_prefetch_on_load(self):
        # v1.10.91：providers 不预取，编辑/添加时再取（仍走串行队列）
        load = PAGE[PAGE.index('async function load()'):
                    PAGE.index("root.querySelectorAll('[data-tab]')", PAGE.index('async function load()'))]
        self.assertNotIn('loadProviders()', load)
        self.assertIn('loadProviders()', PAGE[PAGE.index('function openEdit'):])

    def test_light_list_kept(self):
        self.assertIn("call('list_subs', { light: true })", PAGE)
        self.assertIn('list_subs_patch', PAGE)

if __name__ == '__main__':
    unittest.main()
