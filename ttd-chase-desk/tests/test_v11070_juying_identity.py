"""v1.10.70：追更聚影匹配补年份/别名传参 + 条目身份校验。
TMDB 精确命中免剧名校验（繁简/别名不误杀），TMDB/年份明确冲突拒绝，
无身份字段退回剧名/别名包含校验。"""
import importlib.util, json, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("chase_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)

SUB = {"id": 1, "title": "庆余年", "media_type": "tv", "tmdb_id": 12345,
       "enabled": True, "interval_minutes": 360,
       "metadata": {"year": "2019", "original_title": "Joy of Life"},
       "rules": [{"target_provider": "115"}]}


class V11070(unittest.TestCase):
    def test_tmdb_exact_skips_title(self):
        ok, why = M._juying_identity_ok(
            SUB, {"title": "慶餘年 S01E20", "tmdb_id": 12345})
        self.assertTrue(ok, why)

    def test_tmdb_conflict_rejected(self):
        ok, why = M._juying_identity_ok(
            SUB, {"title": "庆余年 S01E20", "tmdb_id": 999})
        self.assertFalse(ok)
        self.assertEqual(why, "TMDB不符")

    def test_year_conflict_rejected(self):
        ok, why = M._juying_identity_ok(
            SUB, {"title": "庆余年 S01E01", "year": "2024"})
        self.assertFalse(ok)
        self.assertEqual(why, "年份不符")

    def test_no_identity_fallback_title_and_alias(self):
        self.assertTrue(M._juying_identity_ok(
            SUB, {"title": "庆余年 S01E20 2160p"})[0])
        self.assertTrue(M._juying_identity_ok(
            SUB, {"title": "Joy of Life S01E20"})[0])
        ok, why = M._juying_identity_ok(SUB, {"title": "别的剧 S01E01"})
        self.assertFalse(ok)
        self.assertEqual(why, "剧名不符")

    def test_fetch_body_year_aliases(self):
        bodies = []
        def req(path, method, body):
            bodies.append(body)
            return {"data": {"items": [], "errors": []}}
        with tempfile.TemporaryDirectory() as td:
            out = M._juying_fetch({"juying_enabled": True},
                                  {"data_dir": td}, {1: dict(SUB)},
                                  req, manual=True)
        self.assertEqual(out[1]["rows"], [])
        self.assertEqual(bodies[0]["year"], "2019")
        self.assertEqual(bodies[0]["aliases"], ["Joy of Life"])
        self.assertEqual(bodies[0]["tmdb_id"], 12345)


if __name__ == "__main__":
    unittest.main()
