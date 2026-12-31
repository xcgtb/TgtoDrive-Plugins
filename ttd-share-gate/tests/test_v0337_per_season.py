"""v0.3.37 多季按季拆分放行：法警小队形态 S01 13/13 集齐、
S02 9/10 未集齐，S01 单独放行 S02 留监控；账本/移动/本地清理按季。"""
import sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plugin as M

def detail(next_s=2, next_e=10):
    return {"name":"法警小队","status":"Returning Series",
            "number_of_episodes":23,"number_of_seasons":2,
            "seasons":[{"season_number":1,"episode_count":13},
                       {"season_number":2,"episode_count":10}],
            "next_episode_to_air":{"season_number":next_s,"episode_number":next_e},
            "last_episode_to_air":{"season_number":2,"episode_number":9,
                                   "air_date":"2026-12-06"}}
EPS=[(1,e) for e in range(1,14)]+[(2,e) for e in range(1,10)]

class JudgePartial(unittest.TestCase):
    def test_s01_complete_s02_incomplete_releases_s01(self):
        ok,msg,info=M._judge_tv("法警小队","290856",detail(),EPS)
        self.assertTrue(ok,msg)
        self.assertTrue(info["partial"])
        self.assertEqual(info["release_seasons"],[1])
        self.assertEqual(info["stay_seasons"],[2])
        self.assertEqual(info["eps"],[[1,e] for e in range(1,14)])
        self.assertIn("S02未集齐留监控",msg)
    def test_no_complete_season_stays(self):
        eps=[(1,e) for e in range(1,13)]+[(2,e) for e in range(1,10)]
        ok,msg,info=M._judge_tv("法警小队","290856",detail(),eps)
        self.assertFalse(ok); self.assertIn("S01未集齐",msg)
    def test_all_complete_not_partial(self):
        eps=EPS+[(2,10)]
        ok,msg,info=M._judge_tv("法警小队","290856",detail(3,1),eps)
        self.assertTrue(ok,msg); self.assertFalse(info["partial"])
        self.assertEqual(info["release_seasons"],[1,2])
    def test_extra_episode_blocks_whole(self):
        ok,msg,_=M._judge_tv("法警小队","290856",detail(),EPS+[(1,14)])
        self.assertFalse(ok); self.assertIn("越界",msg)
    def test_logic_version(self):
        self.assertIn(M.__version__, M.LOGIC_VERSION)

class MoveItems(unittest.TestCase):
    def entries(self):
        return [
            {"fid":"s1","name":"Season 1","path":"Season 1","is_dir":True},
            {"fid":"a","name":"法警小队.S01E01.mkv","path":"Season 1/法警小队.S01E01.mkv","is_dir":False},
            {"fid":"s2","name":"Season 2","path":"Season 2","is_dir":True},
            {"fid":"b","name":"法警小队.S02E01.mkv","path":"Season 2/法警小队.S02E01.mkv","is_dir":False},
        ]
    def test_season_dir_only(self):
        items,err=M._partial_move_items(self.entries(),{1})
        self.assertEqual((items,err),(["s1"],""))
    def test_direct_files_and_aux(self):
        es=[{"fid":"1","name":"X.S01E01.mkv","path":"X.S01E01.mkv","is_dir":False},
            {"fid":"2","name":"X.S01E01.srt","path":"X.S01E01.srt","is_dir":False},
            {"fid":"3","name":"X.S02E01.mkv","path":"X.S02E01.mkv","is_dir":False}]
        items,err=M._partial_move_items(es,{1})
        self.assertEqual((items,err),(["1","2"],""))
    def test_mixed_nonseason_dir_blocks(self):
        es=[{"fid":"d","name":"合集","path":"合集","is_dir":True},
            {"fid":"1","name":"X.S01E01.mkv","path":"合集/X.S01E01.mkv","is_dir":False}]
        items,err=M._partial_move_items(es,{1})
        self.assertEqual(items,[]); self.assertIn("结构含糊",err)

    def test_nested_season_cannot_move_with_parent(self):
        es = self.entries()
        es[2]["path"] = "Season 1/Season 2"
        es[3]["path"] = "Season 1/Season 2/法警小队.S02E01.mkv"
        self.assertEqual(M._attribution([es[1], es[3]], "法警小队")[0], "")
        items, err = M._partial_move_items(es, {1})
        self.assertEqual(items, [])
        self.assertIn("季号冲突", err)

    def test_nested_under_collection_with_bare_episode(self):
        es = self.entries() + [
            {"fid":"x", "name":"E02.mkv", "path":"合集/Season 1/E02.mkv",
             "is_dir":False}]
        items, err = M._partial_move_items(es, {1})
        self.assertEqual(items, [])
        self.assertIn("结构含糊", err)

class LocalPartial(unittest.TestCase):
    def test_season_conflict_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            show = root / "示例 (2026) {tmdb-1234}"
            folder = show / "Season 1"
            folder.mkdir(parents=True)
            for season in (1, 2):
                (folder / f"示例.S0{season}E01.strm").write_text("mock")
            desc = M.clean_local([root], show.name, True,
                                 manifest=M._snapshot_dir(show), only_seasons={1})
            self.assertIn("季号冲突", desc)

    def test_local_eps_filtered(self):
        info={"partial":True,"release_seasons":[1]}
        local={"eps":{(1,1),(2,1)}}
        self.assertEqual(M._local_eps_for(info,local),{(1,1)})
        self.assertEqual(M._local_eps_for({},local),{(1,1),(2,1)})
    def test_clean_local_only_release_season(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"lib"; show=root/"法警小队 (2026) {tmdb-290856}"
            for sn in (1,2):
                d=show/("Season %d"%sn); d.mkdir(parents=True)
                (d/("法警小队.S%02dE01.strm"%sn)).write_text(
                    "http://x/play115/abc",encoding="utf-8")
            manifest=M._snapshot_dir(show)
            desc=M.clean_local([root],show.name,False,manifest=manifest,
                               only_seasons={1})
            self.assertTrue(desc.startswith("已删"),desc)
            self.assertFalse((show/"Season 1").exists())
            self.assertTrue((show/"Season 2"/"法警小队.S02E01.strm").exists())
            self.assertTrue(show.exists())

if __name__=="__main__":
    unittest.main()
