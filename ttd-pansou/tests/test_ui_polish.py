"""盘搜侧栏交互优雅化静态断言：清除×、来源只由设置开关、loading、空状态、
转存已提交锁定、复制短反馈。只读页面文件与 plugin.json，不改接口/payload。
运行：python3 -m unittest discover -s ttd-pansou/tests
"""
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PansouSidebarPolish(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "page.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "page.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "page.css").read_text(encoding="utf-8")
        cls.m = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))

    def test_clear_button_hidden_until_text(self):
        self.assertIn('id="ps-clear"', self.html)
        self.assertIn("hidden>×</button>", self.html)
        self.assertIn("clear.hidden = !kw.value", self.js)  # 有字才显
        self.assertIn("kw.addEventListener('input', syncClear)", self.js)
        self.assertIn("kw.value = ''", self.js)
        self.assertIn("#ps-clear", self.css)

    def test_no_select_all_and_no_prefs_memory(self):
        self.assertNotIn('id="ps-all"', self.html)
        self.assertNotIn('id="ps-invert"', self.html)
        self.assertNotIn("全选", self.html)
        self.assertNotIn("反选", self.html)
        # 来源不再本地记忆/恢复，只清旧版记忆键
        self.assertIn("localStorage.removeItem('ttd-pansou-prefs-v1')", self.js)
        self.assertNotIn("localStorage.getItem(PREF_KEY)", self.js)
        self.assertNotIn("localStorage.setItem(PREF_KEY", self.js)
        self.assertNotIn("savePrefs", self.js)
        self.assertNotIn("savedPrefs", self.js)
        self.assertNotIn("自动记住", self.html)
        self.assertNotIn("同样会记住", self.html)
        self.assertIn("来源都关了，到右上角设置打开需要的来源再搜。", self.js)
        self.assertLess(self.js.index("if (!types.length)"),
                        self.js.index("TTD.call('search'"))
        # 无格子描边分段
        self.assertNotIn(".ps-kind button+button", self.css)
        self.assertNotIn("ps-type-ops", self.css)

    def test_search_loading_no_repeat(self):
        self.assertIn("if (searching) return;", self.js)
        self.assertIn("go.disabled = true", self.js)
        self.assertIn("go.classList.add('loading')", self.js)
        self.assertIn("go.textContent = '搜索中…'", self.js)
        self.assertIn("go.disabled = false", self.js)
        self.assertIn("go.textContent = '搜索'", self.js)
        self.assertIn("#ps-go.loading", self.css)
        self.assertIn("@keyframes ps-spin", self.css)

    def test_empty_state(self):
        self.assertIn('id="ps-empty"', self.html)
        self.assertIn("hidden>没搜到", self.html)
        self.assertIn("empty.hidden = shown.length > 0", self.js)  # 空状态在 renderItems 统一判，搜索不闪清
        self.assertIn(".ps-empty", self.css)

    def test_transfer_pending_across_filters(self):
        self.assertLess(self.js.index("searching = true"), self.js.index("await statusPromise"))
        self.assertLess(self.js.index("itemState[stateKey] = 'pending'"),
                        self.js.index("await TTD.call('transfer'"))
        self.assertIn("itemState[stateKey] === 'pending'", self.js)
        self.assertIn("current.psKey !== stateKey", self.js)
        self.assertIn("delete itemState[stateKey]", self.js)

    def test_transfer_success_locked(self):
        self.assertIn("button.textContent = done ? '已提交'", self.js)
        self.assertIn("button.classList.toggle('done', done)", self.js)
        self.assertIn("button.disabled = done || pending", self.js)
        self.assertIn("paintTransfer(btns[0], stateKey)", self.js)
        done_branch = self.js.split("else { itemState[stateKey] = 'done'")[1]
        done_branch = done_branch.split("} catch")[0]
        self.assertNotIn("disabled = false", done_branch)  # 成功不可重复点
        self.assertIn(".ps-btns .primary.done", self.css)

    def test_copy_short_feedback(self):
        self.assertIn("btns[1].textContent = '已复制 ✓'", self.js)
        self.assertIn("btns[1].classList.add('ok')", self.js)
        self.assertIn("}, 1500);", self.js)  # 短反馈后恢复
        self.assertIn("btns[1].textContent = '复制链接'", self.js)
        self.assertIn(".ps-btns button.ok", self.css)

    def test_focus_and_payload_unchanged(self):
        self.assertIn(".ps-bar input:focus", self.css)
        self.assertIn("button:focus-visible", self.css)
        self.assertIn("{ kw: q, types: types }", self.js)
        self.assertIn("{ url: it.url, type: it.type, "
                      "password: it.password || '' }", self.js)

    def test_manifest_fields_unchanged(self):
        got = [(i["name"], i["type"], i.get("default"))
               for i in self.m["inputs"]]
        # 配置一次的沉底：来源开关在前，服务地址与令牌最后
        self.assertEqual(got, [("enable_115", "switch", True),
                               ("enable_123", "switch", True),
                               ("enable_guangya", "switch", True),
                               ("enable_magnet", "switch", True),
                               ("enable_ed2k", "switch", True),
                               ("api_base", "text", ""),
                               ("token", "password", "")])
        self.assertIn("v" + self.m["version"], (ROOT / "README.md").read_text(encoding="utf-8"))
        for i in self.m["inputs"]:
            self.assertLessEqual(len(i["label"]), 10, i)
            self.assertLessEqual(len(i.get("help") or ""), 20, i)


if __name__ == "__main__":
    unittest.main()
