"""v1.10.71：卡片菜单不裁切/不溢屏 + 下次官方更新一行。"""
import importlib.util, json, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("chase_plugin", ROOT / "plugin.py")
M = importlib.util.module_from_spec(spec); spec.loader.exec_module(M)

class V11071(unittest.TestCase):
    def test_next_episode_normalize(self):
        self.assertEqual(
            M._next_episode({"next_episode_to_air": {
                "air_date": "2027-01-02", "season_number": 1,
                "episode_number": 31}}),
            {"air_date": "2027-01-02", "season": 1, "episode": 31})
        self.assertIsNone(M._next_episode({}))
        self.assertIsNone(M._next_episode(
            {"next_episode_to_air": {"air_date": "下周"}}))
        self.assertIsNone(M._next_episode(None))

    def test_tmdb_detail_keeps_next_episode_and_cache(self):
        payload = {"data": {"status": "Returning Series",
                            "number_of_seasons": 1,
                            "number_of_episodes": 40,
                            "seasons": [{"season_number": 1,
                                         "episode_count": 40}],
                            "next_episode_to_air": {
                                "air_date": "2027-01-02",
                                "season_number": 1, "episode_number": 31}}}
        calls = []
        with tempfile.TemporaryDirectory() as td:
            ctx = {"data_dir": td}
            sub = {"tmdb_id": 42, "media_type": "tv"}
            d1 = M._tmdb_detail(ctx, sub,
                                lambda p: calls.append(p) or payload)
            self.assertEqual(d1["next_episode"]["episode"], 31)
            d2 = M._tmdb_detail(ctx, sub,
                                lambda p: calls.append(p) or payload)
            self.assertEqual(len(calls), 1)  # 6 小时缓存命中
            self.assertEqual(d2["next_episode"]["air_date"], "2027-01-02")

    def test_frontend_menu_and_next_ep(self):
        js = (ROOT / "page.js").read_text(encoding="utf-8")
        css = (ROOT / "page.css").read_text(encoding="utf-8")
        self.assertIn("fmtNextEp(x)", js)
        self.assertIn("下次更新", js)
        self.assertIn("getBoundingClientRect", js)  # 菜单视口钳位
        self.assertIn(".cd-card{position:relative;overflow:visible}", css)
        self.assertIn("max-width:calc(100vw - 24px)", css)
        self.assertIn(".cd-next-ep", css)

    def test_version_aligned(self):
        ver = json.loads((ROOT / "plugin.json").read_text())["version"]
        self.assertEqual(M.__version__, ver)
        self.assertTrue((ROOT / "README.md").read_text()
                        .startswith("# 追更订阅 v" + ver))

if __name__ == "__main__":
    unittest.main()
