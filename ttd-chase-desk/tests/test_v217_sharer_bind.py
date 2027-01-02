"""v2.1.7：资源卡绑定分享者（全局优先默认/独占巡检）。

回归：pending 预填透传、表单明示可清空、全局不硬过滤且绑定者
同集优先/他人更新集先转、独占硬过滤、字段缺失全局不误杀、
存量只有 sharer 按独占保旧行为、清空恢复不限制。
"""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "chase_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
PAGE = (ROOT / "page.js").read_text(encoding="utf-8")
INJECT = (ROOT / "ttd-chase-desk.js").read_text(encoding="utf-8")

GLOBAL = {"sharer": "甲", "sharer_mode": "global"}
EXCLUSIVE = {"sharer": "甲", "sharer_mode": "exclusive"}


def key(ep, sharer, pref):
    info = {"season": 1, "end": ep, "segments": []}
    return M._pool_key(1, info, 0, {"rank": (0,)},
                       sharer_rank=M._sharer_rank(
                           {"sharer": sharer}, pref))


class SharerMode(unittest.TestCase):
    def test_global_no_hard_filter_missing_not_killed(self):
        self.assertFalse(M._sharer_blocked({"sharer": "乙"}, GLOBAL))
        self.assertFalse(M._sharer_blocked({}, GLOBAL))
        self.assertFalse(M._sharer_blocked({"sharer": ""}, GLOBAL))

    def test_exclusive_hard_filter(self):
        self.assertFalse(M._sharer_blocked({"sharer": "甲"}, EXCLUSIVE))
        self.assertTrue(M._sharer_blocked({"sharer": "乙"}, EXCLUSIVE))
        self.assertTrue(M._sharer_blocked({}, EXCLUSIVE))

    def test_legacy_sharer_only_is_exclusive(self):
        self.assertEqual(M._sharer_mode({"sharer": "甲"}), "exclusive")
        self.assertEqual(M._sharer_mode({}), "global")
        self.assertTrue(M._sharer_blocked({"sharer": "乙"},
                                          {"sharer": "甲"}))

    def test_global_bound_first_same_episode_newer_episode_wins(self):
        # 同集绑定者优先
        self.assertLess(key(10, "甲", GLOBAL), key(10, "乙", GLOBAL))
        self.assertLess(key(10, "甲", GLOBAL), key(10, "", GLOBAL))
        # 他人更新集照样先转，不漏集
        self.assertLess(key(11, "乙", GLOBAL), key(10, "甲", GLOBAL))

    def test_haven_match_respects_mode(self):
        row = {"sharer": "乙", "title": "某剧", "remark": ""}
        self.assertTrue(M._haven_pref_match(row, GLOBAL, {}))
        self.assertFalse(M._haven_pref_match(row, EXCLUSIVE, {}))


class PendingAndPayload(unittest.TestCase):
    def test_pending_passthrough_sharer_source(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            M._pending_add({"title": "某剧", "year": "2026",
                            "media_type": "tv", "sharer": "甲",
                            "source": "RE0"}, ctx)
            got = M._pending_add({}, ctx)["pending"]
            self.assertEqual(got["sharer"], "甲")
            self.assertEqual(got["source"], "RE0")

    def _payload(self, **kw):
        base = {"disks": ["115"], "points": 10, "interval": 360,
                "season": 0, "quality": "keep", "keywords": "",
                "enabled": True}
        base.update(kw)
        return M._sub_payload(base)

    def test_payload_stores_mode_and_clear_resets(self):
        body = self._payload(sharer="甲", sharer_mode="global")
        self.assertEqual(body["preferences"]["sharer_mode"], "global")
        self.assertEqual(
            body["rules"][0]["preferences"]["sharer_mode"], "global")
        body = self._payload(sharer="甲", sharer_mode="exclusive")
        self.assertEqual(body["preferences"]["sharer_mode"], "exclusive")
        body = self._payload(sharer="", sharer_mode="exclusive")
        self.assertEqual(body["preferences"]["sharer"], "")
        self.assertEqual(body["preferences"]["sharer_mode"], "global")
        body = self._payload(sharer="甲", sharer_mode="bogus")
        self.assertEqual(body["preferences"]["sharer_mode"], "global")


class FrontendWiring(unittest.TestCase):
    def test_inject_card_button_selectors(self):
        for needle in (".md-resource-card", ".md-resource-actions",
                       ".md-resource-publisher strong", "追更绑分享者",
                       "cd-card-btn"):
            self.assertIn(needle, INJECT)
        # 无发布者不注入
        self.assertIn("if (!actions || !info) return", INJECT)

    def test_form_prefill_mode_and_clear_hint(self):
        for needle in ("ed-sharer-mode", "全局优先", "独占巡检",
                       "已从资源卡带入分享者", "清空分享者即不绑定",
                       "sharer_mode"):
            self.assertIn(needle, PAGE)


if __name__ == "__main__":
    unittest.main()
