"""v1.10.93 栖影联动改走中转：API 走中转、插件不持有应用密钥、
请求不带密钥头、不再因无凭证跳过联动。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

ROOT = Path(__file__).resolve().parents[1]


class RelayTest(unittest.TestCase):
    def test_version_and_endpoint(self):
        meta = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["version"], "1.10.93")
        self.assertEqual(M.__version__, "1.10.93")
        self.assertEqual(M.HDHAVEN_RELAY_BASE, "https://relay.xclogc.top")
        self.assertEqual(M.HDHAVEN_API,
                         "https://relay.xclogc.top/api/openapi/v1")
        self.assertTrue(M._hdhaven_relay_available())

    def test_no_app_key_in_source(self):
        src = (ROOT / "plugin.py").read_text(encoding="utf-8")
        self.assertNotIn("APP" + "_KEY", src)
        self.assertNotIn("X-HDHaven-" + "App-Key", src)
        self.assertNotIn("hd" + "a_", src)
        self.assertFalse(hasattr(M, "HDHAVEN_APP" + "_KEY"))
        self.assertEqual(M.HDHAVEN_CLIENT_ID, "__HDHAVEN_CLIENT_ID__")

    def test_relay_unavailable_only_when_base_broken(self):
        old = M.HDHAVEN_RELAY_BASE
        self.addCleanup(setattr, M, "HDHAVEN_RELAY_BASE", old)
        M.HDHAVEN_RELAY_BASE = ""
        self.assertFalse(M._hdhaven_relay_available())
        # 中转未配置时预取直接跳过，不发请求
        self.assertEqual(
            M._hdhaven_prefetch({}, {}, {}, None, False), {})
        M.HDHAVEN_RELAY_BASE = "http://relay.xclogc.top"
        self.assertFalse(M._hdhaven_relay_available())


if __name__ == "__main__":
    unittest.main()
