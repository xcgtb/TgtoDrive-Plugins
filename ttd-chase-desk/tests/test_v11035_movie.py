import importlib.util, json, pathlib, tempfile
spec=importlib.util.spec_from_file_location("chase", pathlib.Path(__file__).parents[1]/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
SUB={"id":29,"media_type":"movie","title":"沙丘2"}
def info():
    return m._movie_info({"season":None,"start":None,"end":0,"is_complete":False,"siblings":[]},SUB)
def qual(res,tag=0,size=0):
    return {"res":res,"tag":tag,"size":size,"rank":(res,tag,0,0,0,0,0,size)}
def test_version():
    j=json.loads((pathlib.Path(__file__).parents[1]/"plugin.json").read_text())
    assert m.__version__ == j["version"]
def test_movie_new_then_skip_then_wash():
    i=info(); assert i["end"]==1 and i["is_complete"] and i["segments"]
    eps,have,prog,comp,quality={},{},{},{},{}
    kind,cand,_=m._classify_segments(i,"",eps,29,"115",have,qual(2160),quality,comp,sub=SUB)
    assert kind=="new"
    with tempfile.TemporaryDirectory() as d:
        ctx={"data_dir":d}
        m._record_segments(ctx,eps,have,prog,comp,quality,29,"115",i,"",cand,qual=qual(2160),source="栖影")
        assert have[(29,"115",None)]==1 and comp.get((29,"115",None))==1
        kind,_,_=m._classify_segments(i,"",eps,29,"115",have,qual(2160),quality,comp,sub=SUB)
        assert kind=="skip"  # 同画质不重复
        kind,_,_=m._classify_segments(i,"",eps,29,"115",have,qual(2160,tag=5),quality,comp,sub=SUB)
        assert kind=="wash"  # 更好洗版
        kind,_,_=m._classify_segments(i,"",eps,29,"115",have,qual(1080),quality,comp,sub=SUB)
        assert kind=="skip"
def test_movie_unknown_quality_then_wash():
    i=info(); eps,have,prog,comp,quality={},{},{},{},{}
    with tempfile.TemporaryDirectory() as d:
        m._record_segments({"data_dir":d},eps,have,prog,comp,quality,29,"115",i,"",{None:{1}},qual=qual(0),source="盘搜")
        kind,_,_=m._classify_segments(i,"",eps,29,"115",have,qual(2160),quality,comp,sub=SUB)
        assert kind=="wash"
def test_movie_quality_before_points():
    # 追新第一、画质第二、积分第三：付费4K压零分1080p，
    # 同画质低分优先，上限内不为省分降画质
    i=info()
    zero_hd=m._pool_key(None,i,0,qual(1080),movie=True)
    paid_4k=m._pool_key(None,i,5,qual(2160),movie=True)
    zero_4k=m._pool_key(None,i,0,qual(2160),movie=True)
    paid_4k_cheap=m._pool_key(None,i,1,qual(2160),movie=True)
    assert paid_4k<zero_hd and zero_4k<zero_hd and paid_4k_cheap<paid_4k
    # 离线零分不压分享付费
    assert m._pool_key(None,i,5,qual(2160),movie=True)<m._pool_key(None,i,0,qual(2160),movie=True,offline=True)
def test_tv_unchanged():
    i=m._movie_info({"season":None,"start":None,"end":0,"is_complete":False},{"media_type":"tv"})
    assert i["end"]==0 and not i.get("movie")
    kind,_,_=m._classify_segments(i,"",{},1,"115",{},qual(2160),{},{},sub={"media_type":"tv"})
    assert kind=="skip"
def test_movie_complete_unknown_not_stop():
    i=m._movie_info({"season":None,"start":None,"end":999,"is_complete":True},SUB)
    assert i["end"]==1 and i["is_complete"]

def test_round_once_and_sync_manual():
    src=(pathlib.Path(__file__).parents[1]/"plugin.py").read_text()
    assert "_round_done" in src and "后台跑" in src
    assert "/api/toolbox/plugins/ttd-chase-desk/run" not in src

def test_movie_stop_default_on_can_off():
    i=info(); eps,have,prog,comp,quality,stopped={},{},{},{},{},{}
    with tempfile.TemporaryDirectory() as d:
        ctx={"data_dir":d}
        m._record_segments(ctx,eps,have,prog,comp,quality,29,"115",i,"",{None:{1}},qual=qual(2160),source="栖影")
        assert m._stop_segments(ctx,stopped,29,SUB,i,"",eps,"115",have,auto_stop=True)
        assert m._stop_whole(SUB,stopped)
        assert m._card_complete(comp.get((29,"115",None)),SUB,stopped,None,True)
        # 关自动停止：不记停止，仍可洗版
        stopped2={}
        assert not m._stop_segments(ctx,stopped2,29,SUB,i,"",eps,"115",have,auto_stop=False)
        kind,_,_=m._classify_segments(i,"",eps,29,"115",have,qual(2160,tag=5),quality,comp,stopped=stopped2,auto_stop=False,sub=SUB)
        assert kind=="wash"
        # 开自动停止已停：分类跳过
        kind,_,_=m._classify_segments(i,"",eps,29,"115",have,qual(2160,tag=5),quality,comp,stopped=stopped,auto_stop=True,sub=SUB)
        assert kind=="skip"
