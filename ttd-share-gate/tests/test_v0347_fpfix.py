import importlib.util, pathlib
spec=importlib.util.spec_from_file_location("sg", pathlib.Path(__file__).parent.parent/"plugin.py")
sg=importlib.util.module_from_spec(spec); spec.loader.exec_module(sg)

def entries(eps):
    out=[{"fid":"s2","name":"Season 2","path":"Season 2","size":None,"mtime":"100","is_dir":True}]
    for e in eps:
        out.append({"fid":f"f{e}","name":f"E{e:02d}.mkv","path":f"Season 2/E{e:02d}.mkv","size":1000+e,"mtime":"200","is_dir":False})
    return out

def test_new_episode_in_season_dir_changes_quick_fp():
    assert sg.quick_fp_from_entries(entries([1,2,3,4])) != sg.quick_fp_from_entries(entries([1,2,3,4,5,6]))

def test_quick_fp_stable_same_entries():
    assert sg.quick_fp_from_entries(entries([1,2])) == sg.quick_fp_from_entries(entries([2,1]))

class FakeCtx:
    def __init__(self, eps): self.eps=eps
    def list115(self, cid):
        if cid=="unit":
            return [{"cid":"s2","n":"Season 2","t":"100"}]
        return [{"fid":f"f{e}","n":f"E{e:02d}.mkv","s":1000+e,"t":"200"} for e in self.eps]

def test_live_fp_matches_judged_and_detects_new():
    unit={"fid":"unit","is_dir":True}
    judged=sg.quick_fp_from_entries(entries([1,2,3,4]))
    assert sg.quick_fp_live(FakeCtx([1,2,3,4]),unit)==judged
    assert sg.quick_fp_live(FakeCtx([1,2,3,4,5,6]),unit)!=judged

def test_stay_incomplete_ttl_not_24h():
    assert sg._stay_cache_ttl({"have":4,"total":6})==3600
    assert sg._stay_cache_ttl({"have":6,"total":6})==3600
