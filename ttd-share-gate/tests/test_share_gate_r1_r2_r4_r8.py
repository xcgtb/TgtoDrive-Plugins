"""守门 v0.3.13 复查 R1/R2/R4/R8 回归测试。

附录 ConfirmShare 两项（空分享目录清本地、中转账本外项目触发扫描）
先在此复现跑红，修复后与 R1/R2/R4/R8 边界用例一起转绿。
运行：python3 -m unittest discover -s ttd-share-gate/tests -v
不连接真实 TTD/115/Emby。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_share_gate_g1_g5 import FakeCtx, plugin, dir_item, file_item
from test_share_gate_g6_g7 import GateG6G7Test


class ConfirmShare(GateG6G7Test):
    """复查附录原样两项（改造成正式测试）。"""

    def test_empty_share_must_keep_local(self):
        name = '测试剧 {tmdb-5}'
        local = self.make_local(name)
        (self.share_root / name).mkdir()
        self.seed_ledger({'released': {'999': {
            'name': name, 'path': name, 'stage': 'submitted',
            'info': {'tmdb_id': '5', 'eps': [[2, 1], [2, 2]]}
        }}})
        self.run_gate()
        self.assertTrue((local / 'a.strm').exists())

    def test_foreign_item_must_not_trigger(self):
        FakeCtx.tree['200'] = [dir_item('未登记项目', '777')]
        self.run_gate()
        self.assertEqual(FakeCtx.triggers, [])


if __name__ == '__main__':
    unittest.main()


class RBase(GateG6G7Test):
    def make_share_eps(self, name, eps, season=1, content="http://x/play115share/1"):
        d = self.share_root / name / ("Season %d" % season)
        d.mkdir(parents=True, exist_ok=True)
        for e in eps:
            (d / ("Show.S%02dE%02d.strm" % (season, e))).write_text(
                content, encoding="utf-8")
        return d

    def make_local_eps(self, name, eps, season=1):
        d = self.local_root / name / ("Season %d" % season)
        d.mkdir(parents=True, exist_ok=True)
        for e in eps:
            (d / ("Show.S%02dE%02d.strm" % (season, e))).write_text(
                "http://x/play115/1", encoding="utf-8")
        return self.local_root / name

    def seed_released(self, name, info, stage="submitted", fid="999"):
        self.seed_ledger({"released": {fid: {
            "name": name, "path": name, "stage": stage, "info": info}}})


class TestR1ShareConfirmation(RBase):
    """真实场景：中转已空≠分享生成；旧季/缺集/空目录都不能清本地普通STRM。"""

    def test_old_season_only_keeps_local(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1,), season=1)  # 只有旧季 S01
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        out = self.run_gate()
        self.assertTrue((local / "Season 2" / "Show.S02E01.strm").exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))
        self.assertIn("未确认", out["message"])

    def test_missing_episode_keeps_local(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1,), season=2)  # 缺 S02E02
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertTrue((local / "Season 2" / "Show.S02E02.strm").exists())
        self.assertNotEqual(self.ledger()["released"]["999"].get("stage"), "cleaned")

    def test_full_coverage_cleans_local_share_untouched(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        share = self.make_share_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1,), season=1)  # 旧季也在，不影响覆盖
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertFalse(local.exists())
        self.assertTrue((share / "Show.S02E01.strm").exists())  # 分享库永不碰
        self.assertEqual(self.ledger()["released"]["999"].get("stage"), "cleaned")

    def test_ordinary_strm_in_share_dir_not_actual_share(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1, 2), season=2,
                            content="http://x/play115/1")  # 普通STRM冒充分享
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_share_scan_failure_keeps_local_distinct_reason(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1, 2), season=2)
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        orig = plugin.share_library_state
        plugin.share_library_state = lambda: (_ for _ in ()).throw(OSError("权限不足"))
        try:
            self.run_gate()
        finally:
            plugin.share_library_state = orig
        self.assertTrue(local.exists())
        details = [r["detail"] for r in self.ledger()["records"]
                   if r["action"] == "分享未确认"]
        self.assertTrue(any("读取失败" in d for d in details), details)

    def test_movie_target_share_only_episodes_keeps(self):
        name = "某片 {tmdb-5}"
        local = self.make_local(name)
        self.make_share_eps(name, (1, 2), season=1)
        self.seed_released(name, {"tmdb_id": "5", "type": "电影", "eps": []})
        self.run_gate()
        self.assertTrue((local / "a.strm").exists())

    def test_tv_target_share_only_movie_keeps(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=1)
        self.make_share(name)  # 只有无集号 a.strm
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[1, 1], [1, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_other_tmdb_share_dir_not_attributed(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps("测试剧 {tmdb-6}", (1, 2), season=2)  # 同名异编号
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_filename_tag_conflict_not_counted(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        d = self.share_root / name
        d.mkdir(parents=True)
        (d / "Other {tmdb-6}.S02E01.strm").write_text(
            "http://x/play115share/1", encoding="utf-8")
        (d / "Show.S02E02.strm").write_text(
            "http://x/play115share/2", encoding="utf-8")
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_season_dir_conflict_not_counted(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        d = self.share_root / name / "Season 1"
        d.mkdir(parents=True)
        (d / "Show.S02E01.strm").write_text(
            "http://x/play115share/1", encoding="utf-8")  # 季目录与文件名冲突
        self.make_share_eps(name, (2,), season=2)
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_local_extra_episode_beyond_ledger_keeps(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_local_eps(name, (1,), season=3)  # 本地还有 S03 未被分享覆盖
        self.make_share_eps(name, (1, 2), season=2)
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_legacy_dry_empty_share_no_mark(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local(name)
        (self.share_root / name).mkdir()
        self.seed_released(name, {"tmdb_id": "5", "eps": [[2, 1], [2, 2]]})
        self.run_gate(dry_run=True)
        self.assertTrue((local / "a.strm").exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))

    def test_pending_move_empty_share_intent_kept(self):
        name = "测试剧 {tmdb-5}"
        (self.share_root / name).mkdir()
        self.seed_ledger({"pending_moves": {"999": {
            "name": name, "path": name,
            "info": {"tmdb_id": "5", "type": "剧集", "eps": [[2, 1], [2, 2]]}}}})
        self.run_gate()
        led = self.ledger()
        self.assertIn("999", led.get("pending_moves", {}))
        self.assertNotIn("999", led.get("released", {}))

    def test_pending_move_full_share_confirmed(self):
        name = "测试剧 {tmdb-5}"
        self.make_share_eps(name, (1, 2), season=2)
        self.seed_ledger({"pending_moves": {"999": {
            "name": name, "path": name,
            "info": {"tmdb_id": "5", "type": "剧集", "eps": [[2, 1], [2, 2]]}}}})
        self.run_gate()
        led = self.ledger()
        self.assertNotIn("999", led.get("pending_moves", {}))
        # 分享确认补记后无本地目录可清，同轮推进到 cleaned
        self.assertEqual(led["released"]["999"].get("stage"), "cleaned")


class TestR1LegacyLedger(RBase):
    """旧账本无季集信息单独覆盖：以本地普通STRM集号为目标核对。"""

    def test_legacy_local_eps_share_old_season_keeps(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1,), season=1)
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertTrue(local.exists())
        self.assertNotIn("999", self.ledger().get("cleaned_local", {}))

    def test_legacy_local_eps_share_full_cleans(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1, 2), season=2)
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertFalse(local.exists())

    def test_legacy_movie_share_only_episodes_keeps(self):
        name = "某片 {tmdb-5}"
        local = self.make_local(name)
        self.make_share_eps(name, (1,), season=1)
        self.seed_ledger({"released": {"999": {"name": name, "path": name}}})
        self.run_gate()
        self.assertTrue((local / "a.strm").exists())


class TestR2ForeignTarget(RBase):
    """真实场景：中转被人手动放了东西/上轮残留，触发扫描会把它一起分享。"""

    def assert_zero(self):
        self.assertEqual(FakeCtx.triggers, [])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_foreign_over_900s_zero_and_no_local_delete(self):
        import time as _t
        name = "旧片 {tmdb-5}"
        local = self.make_local(name)
        self.make_share(name)
        FakeCtx.tree["200"] = [dir_item("未登记项目", "777")]
        self.seed_ledger({
            "last_trigger": int(_t.time()) - 1000,
            "released": {"999": {"name": name, "path": name, "stage": "submitted",
                                 "info": {"tmdb_id": "5", "type": "电影", "eps": []}}}})
        out = self.run_gate()
        self.assert_zero()
        self.assertTrue((local / "a.strm").exists())  # 零删除含本地清理
        self.assertIn("账本外", out["message"])

    def test_mixed_known_and_foreign_zero_trigger(self):
        import time as _t
        name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["200"] = [dir_item(name, "101"),
                               dir_item("未登记项目", "777")]
        self.seed_ledger({
            "last_trigger": int(_t.time()) - 1000,
            "released": {"101": {"name": name, "path": name, "stage": "moved"}}})
        self.run_gate()
        self.assert_zero()
        self.assertEqual(self.ledger()["released"]["101"].get("stage"), "moved")

    def test_same_name_different_id_is_foreign(self):
        import time as _t
        name = "某剧 (2024) {tmdb-11}"
        FakeCtx.tree["200"] = [dir_item(name, "777")]  # 同名不同云端ID
        self.seed_ledger({
            "last_trigger": int(_t.time()) - 1000,
            "released": {"101": {"name": name, "path": name, "stage": "moved"}}})
        self.run_gate()
        self.assert_zero()

    def test_known_only_over_900s_retriggers_by_id_renamed(self):
        import time as _t
        FakeCtx.tree["200"] = [dir_item("改名后的剧 {tmdb-11}", "101")]
        self.seed_ledger({
            "last_trigger": int(_t.time()) - 1000,
            "released": {"101": {"name": "某剧 (2024) {tmdb-11}",
                                 "path": "某剧 (2024) {tmdb-11}",
                                 "stage": "moved"}}})
        self.run_gate()
        self.assertEqual(len(FakeCtx.triggers), 1)
        self.assertEqual(self.ledger()["released"]["101"].get("stage"), "submitted")

    def test_foreign_legacy_dry_stops_no_release(self):
        self.tv_item()
        FakeCtx.tree["200"] = [dir_item("未登记项目", "777")]
        out = self.run_gate(dry_run=True)
        self.assert_zero()
        self.assertIn("账本外", out["message"])
        # v0.3.39：判定照常进排队，但零移动（放行0、排队放行1）
        self.assertIn("放行0，排队放行1", out["message"])

    def test_foreign_blocks_candidate_move(self):
        self.tv_item()
        FakeCtx.tree["200"] = [dir_item("未登记项目", "777")]
        self.run_gate()
        self.assert_zero()


class TestR4Attribution(RBase):
    """真实场景：带编号目录混入另一部，整目录移动会把混片一起分享。"""

    def tv_dir(self, files, cid="101", name="某剧 (2024) {tmdb-11}"):
        FakeCtx.tree["100"].append(dir_item(name, cid))
        FakeCtx.tree[cid] = [file_item(f, "%s%d" % (cid, i))
                             for i, f in enumerate(files)]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Returning Series",
            "number_of_episodes": 12, "number_of_seasons": 2,
            "seasons": [{"season_number": 1, "episode_count": 2},
                        {"season_number": 2, "episode_count": 10}],
            "next_episode_to_air": {"season_number": 2, "episode_number": 1}}

    def test_tmdb_dir_plus_foreign_movie_no_move(self):  # 复查例1
        self.tv_dir(["Show.S01E01.mkv", "Show.S01E02.mkv", "OtherMovie.mkv"])
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_tmdb_dir_foreign_episode_no_move(self):  # 复查例2
        self.tv_dir(["Show.S01E01.mkv", "Other.S01E02.mkv"])
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_trailer_and_featurette_same_work_moves(self):
        self.tv_dir(["Show.S01E01.mkv", "Show.S01E02.mkv",
                     "Show.Trailer.mkv", "Show.花絮.mkv"])
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_foreign_trailer_no_move(self):
        self.tv_dir(["Show.S01E01.mkv", "Show.S01E02.mkv", "Other.Trailer.mkv"])
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_extras_subdir_moves(self):
        self.tv_dir(["Show.S01E01.mkv", "Show.S01E02.mkv"])
        FakeCtx.tree["101"].append(dir_item("Trailers", "111"))
        FakeCtx.tree["111"] = [file_item("Show.Trailer.mkv", "1111")]
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_special_same_work_moves_foreign_special_no(self):
        self.tv_dir(["Show.S00E01.mkv", "Show.S01E01.mkv", "Show.S01E02.mkv"])
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_foreign_special_no_move(self):
        self.tv_dir(["Other.S00E01.mkv", "Show.S01E01.mkv", "Show.S01E02.mkv"])
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_theatrical_special_moves(self):
        self.tv_dir(["Show.S01E01.mkv", "Show.S01E02.mkv", "Show.剧场版.mkv"])
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_only_trailer_in_movie_dir_no_move(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("Movie.Trailer.mkv", "1011")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_movie_two_works_in_tmdb_dir_no_move(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("Alpha.mkv", "1011"),
                               file_item("Beta.mkv", "1012")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_movie_cd_parts_move(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("某片.CD1.mkv", "1011"),
                               file_item("某片.CD2.mkv", "1012")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_single_movie_foreign_filename_moves_by_folder(self):
        # 单主视频文件名与文件夹中英文不一致是常态，归属以片目目录为准
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("EnglishTitle.2024.1080p.mkv", "1011")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_season_dir_conflict_no_move(self):
        self.tv_dir([])
        FakeCtx.tree["101"] = [dir_item("Season 2", "111")]
        FakeCtx.tree["111"] = [file_item("Show.S01E01.mkv", "1111"),
                               file_item("Show.S01E02.mkv", "1112")]
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_video_tag_conflict_no_move(self):
        self.tv_dir(["Show.S01E01.mkv", "Show {tmdb-99}.S01E02.mkv"])
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_check_completeness_off_still_attribution(self):
        self.tv_dir(["Show.S01E01.mkv", "Other.S01E02.mkv"])
        self.run_gate(check_completeness=False)
        self.assertEqual(FakeCtx.moves, [])

    def test_generic_mains_plus_trailer_moves(self):
        self.tv_dir(["S01E01.mkv", "S01E02.mkv", "Show.Trailer.mkv"])
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_year_quality_prefix_variants_move(self):
        self.tv_dir(["Show.2024.S01E01.1080p.mkv", "Show.S01E02.WEB-DL.mkv"])
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])


class TestR8ShareDedupFill(RBase):
    """真实场景：分享库无编号季目录/旧账本与当前库冲突，补集不能被永久拦。"""

    def test_no_tag_season_dir_upward_item_skips_complete(self):
        self.tv_item()
        self.make_share_eps("某剧 (2024)", (1, 2), season=1, content=("http://x/play115share/OWNCODE/rc/1/%s/1000/Show.mkv" % ("a"*40)))  # 无编号+Season
        self.seed_ledger({"own_share_codes": {"OWNCODE": {"name": "x"}}})
        out = self.run_gate()
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.triggers, [])
        self.assertIn("已集齐", out["message"])

    def test_no_tag_candidate_no_tag_share_skips(self):
        FakeCtx.tree["100"].append(dir_item("某剧", "101"))
        FakeCtx.tree["101"] = [file_item("Show.S01E01.mkv", "1011"),
                               file_item("Show.S01E02.mkv", "1012")]
        FakeCtx.recognize = {"*": {"recognized": True, "tmdb_id": "11",
                                   "media_type": "TV", "standard_title": "某剧"}}
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Ended", "number_of_episodes": 2,
            "number_of_seasons": 1,
            "seasons": [{"season_number": 1, "episode_count": 2}]}
        self.make_share_eps("某剧", (1, 2), season=1, content=("http://x/play115share/OWNCODE/rc/1/%s/1000/Show.mkv" % ("a"*40)))
        self.seed_ledger({"own_share_codes": {"OWNCODE": {"name": "x"}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_share_state_index_keys_item_not_season(self):
        self.make_share_eps("某剧", (1, 2), season=1)
        cat = self.share_root / "剧集" / "另一剧" / "Season 1"
        cat.mkdir(parents=True)
        (cat / "Show.S01E01.strm").write_text(
            "http://x/play115share/1", encoding="utf-8")
        state = plugin.share_library_state()
        self.assertIn("某剧", state["by_name"])
        self.assertIn("另一剧", state["by_name"])
        self.assertNotIn("Season 1", state["by_name"])
        self.assertEqual(state["by_name"]["某剧"]["eps"], {(1, 1), (1, 2)})

    def test_cleaned_ledger_vs_missing_episode_fills(self):
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1,), season=1)  # 缺E02
        self.seed_ledger({"released": {"999": {
            "name": "某剧 (2024) {tmdb-11}", "path": "某剧 (2024) {tmdb-11}",
            "stage": "cleaned",
            "info": {"tmdb_id": "11", "type": "剧集", "eps": [[1, 1], [1, 2]]}}}})
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])  # 补集

    def test_cleaned_ledger_vs_share_missing_fills(self):
        self.tv_item()
        self.seed_ledger({"released": {"999": {
            "name": "某剧 (2024) {tmdb-11}", "path": "某剧 (2024) {tmdb-11}",
            "stage": "cleaned",
            "info": {"tmdb_id": "11", "type": "剧集", "eps": [[1, 1], [1, 2]]}}}})
        self.run_gate()  # 分享库存在但无此片：扫描成功确实缺失，补集
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_scan_failure_blocks_despite_cleaned_ledger(self):
        self.tv_item()
        self.seed_ledger({"released": {"999": {
            "name": "某剧 (2024) {tmdb-11}", "path": "某剧 (2024) {tmdb-11}",
            "stage": "cleaned",
            "info": {"tmdb_id": "11", "type": "剧集", "eps": [[1, 1], [1, 2]]}}}})
        orig = plugin.share_library_state
        plugin.share_library_state = lambda: (_ for _ in ()).throw(OSError("权限不足"))
        try:
            out = self.run_gate()
        finally:
            plugin.share_library_state = orig
        self.assertEqual(FakeCtx.moves, [])  # 扫描失败≠确实缺集，保守不生成
        self.assertIn("保守", out["message"])

    def test_no_share_library_cleaned_ledger_still_blocks(self):
        self.tv_item()
        self.seed_ledger({"released": {"999": {
            "name": "某剧 (2024) {tmdb-11}", "path": "某剧 (2024) {tmdb-11}",
            "stage": "cleaned",
            "info": {"tmdb_id": "11", "type": "剧集", "eps": [[1, 1], [1, 2]]}}}})
        orig = plugin.share_roots
        plugin.share_roots = lambda names=plugin.SHARE_DIR_NAMES: []
        try:
            self.run_gate()
        finally:
            plugin.share_roots = orig
        self.assertEqual(FakeCtx.moves, [])  # 状态不明，旧账本拦截保留

    def test_inflight_recent_blocks_fill(self):
        import time as _t
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1,), season=1)
        self.seed_ledger({"released": {"999": {
            "name": "某剧 (2024) {tmdb-11}", "path": "某剧 (2024) {tmdb-11}",
            "stage": "moved", "ts": int(_t.time()),
            "info": {"tmdb_id": "11", "type": "剧集", "eps": [[1, 1], [1, 2]]}}}})
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])  # 生成中防同轮重复

    def test_inflight_stale_allows_fill(self):
        import time as _t
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1,), season=1)
        self.seed_ledger({"released": {"999": {
            "name": "某剧 (2024) {tmdb-11}", "path": "某剧 (2024) {tmdb-11}",
            "stage": "moved", "ts": int(_t.time()) - 90000,
            "info": {"tmdb_id": "11", "type": "剧集", "eps": [[1, 1], [1, 2]]}}}})
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_share_ordinary_strm_not_complete(self):
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1, 2), season=1,
                            content="http://x/play115/1")
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_share_trailer_only_movie_still_releases(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("Movie.mkv", "1011")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        d = self.share_root / "某片 {tmdb-7}"
        d.mkdir(parents=True)
        (d / "Movie.Trailer.strm").write_text(
            "http://x/play115share/1", encoding="utf-8")
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_new_season_fills_when_old_season_complete(self):
        # 护栏：集齐不再生成、未集齐补集——S01已集齐，S02集齐候选照常补季
        self.tv_item(eps=tuple(range(1, 11)), season=2)
        FakeCtx.details[("tv", "11")].update(
            {"status": "Ended", "next_episode_to_air": None})
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1, 2), season=1)
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])


class TestGuardsExtra(RBase):
    """护栏保留：分类层永不动、分享库永不碰、集齐不再生成、未集齐补集。"""

    def test_confirmed_but_reingested_in_staging_local_kept(self):
        # 同 tmdb 重新入库未集齐仍在监控：分享已确认也不清本地
        self.tv_item(eps=(1,))
        name = "某剧 (2024) {tmdb-11}"
        local = self.make_local(name)
        self.make_share_eps(name, (1, 2), season=1)
        self.seed_released(name, {"tmdb_id": "11", "type": "剧集",
                                  "eps": [[1, 1], [1, 2]]})
        self.run_gate()
        self.assertTrue((local / "a.strm").exists())
        self.assertEqual(FakeCtx.moves, [])

    def test_unreadable_share_strm_file_keeps_local(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=2)
        self.make_share_eps(name, (1, 2), season=2)
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[2, 1], [2, 2]]})
        orig = Path.read_text
        def boom(self_path, *a, **kw):
            if self_path.name == "Show.S02E02.strm" and "分享影视库" in str(self_path):
                raise PermissionError("denied")
            return orig(self_path, *a, **kw)
        Path.read_text = boom
        try:
            self.run_gate()
        finally:
            Path.read_text = orig
        self.assertTrue(local.exists())

    def test_unreadable_share_blocks_duplicate_release(self):
        self.tv_item()
        self.make_share_eps("某剧 (2024) {tmdb-11}", (1, 2), season=1)
        orig = Path.read_text
        def boom(self_path, *a, **kw):
            if self_path.name == "Show.S01E02.strm" and "分享影视库" in str(self_path):
                raise PermissionError("denied")
            return orig(self_path, *a, **kw)
        Path.read_text = boom
        try:
            out = self.run_gate()
        finally:
            Path.read_text = orig
        self.assertEqual(FakeCtx.moves, [])  # 读不全≠确实缺集，保守不重复生成
        self.assertIn("不可读", out["message"])

    def test_foreign_file_in_target_zero_trigger(self):
        FakeCtx.tree["200"] = [file_item("散装.mkv", "777")]
        self.run_gate()
        self.assertEqual(FakeCtx.triggers, [])
        self.assertEqual(FakeCtx.moves, [])
        self.assertEqual(FakeCtx.deletes, [])

    def test_foreign_trailer_in_extras_dir_no_move(self):
        FakeCtx.tree["100"].append(dir_item("某剧 (2024) {tmdb-11}", "101"))
        FakeCtx.tree["101"] = [file_item("Show.S01E01.mkv", "1011"),
                               file_item("Show.S01E02.mkv", "1012"),
                               dir_item("Trailers", "111")]
        FakeCtx.tree["111"] = [file_item("Other.Trailer.mkv", "1111")]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Ended", "number_of_episodes": 2,
            "number_of_seasons": 1,
            "seasons": [{"season_number": 1, "episode_count": 2}]}
        self.run_gate()
        self.assertEqual(FakeCtx.moves, [])

    def test_duplicate_episode_versions_move(self):
        # 洗版双版本同作品名同集号：不算混片
        FakeCtx.tree["100"].append(dir_item("某剧 (2024) {tmdb-11}", "101"))
        FakeCtx.tree["101"] = [file_item("Show.S01E01.1080p.mkv", "1011"),
                               file_item("Show.S01E01.2160p.mkv", "1012"),
                               file_item("Show.S01E02.mkv", "1013")]
        FakeCtx.details[("tv", "11")] = {
            "name": "某剧", "status": "Ended", "number_of_episodes": 2,
            "number_of_seasons": 1,
            "seasons": [{"season_number": 1, "episode_count": 2}]}
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_special_episode_target_must_be_covered(self):
        name = "测试剧 {tmdb-5}"
        local = self.make_local_eps(name, (1, 2), season=1)
        self.make_local_eps(name, (1,), season=0)
        self.make_share_eps(name, (1, 2), season=1)  # 缺 S00E01 特别篇
        self.seed_released(name, {"tmdb_id": "5", "type": "剧集",
                                  "eps": [[0, 1], [1, 1], [1, 2]]})
        self.run_gate()
        self.assertTrue(local.exists())

    def test_movie_candidate_share_only_episodes_releases(self):
        FakeCtx.tree["100"].append(dir_item("某片 {tmdb-7}", "101"))
        FakeCtx.tree["101"] = [file_item("Movie.mkv", "1011")]
        FakeCtx.details[("movie", "7")] = {"title": "某片"}
        self.make_share_eps("某片 {tmdb-7}", (1,), season=1)
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])

    def test_root_season_dir_unattributable_releases(self):
        self.tv_item()
        d = self.share_root / "Season 1"
        d.mkdir(parents=True)
        for e in (1, 2):
            (d / ("Show.S01E%02d.strm" % e)).write_text(
                "http://x/play115share/1", encoding="utf-8")
        self.run_gate()
        self.assertEqual([m["fid[]"] for m in FakeCtx.moves], ["101"])
