import importlib.util, json, pathlib, tempfile
root=pathlib.Path(__file__).parents[1]
spec=importlib.util.spec_from_file_location("chase", root/"plugin.py")
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
MOVIE={"id":29,"media_type":"movie","title":"沙丘2"}
TV={"id":1,"media_type":"tv","title":"剧"}
def test_version():
    j=json.loads((root/"plugin.json").read_text())
    assert j["version"]=="1.10.41" and m.__version__=="1.10.41"
    assert (root/"README.md").read_text().startswith("# 追更订阅 v1.10.41")
def test_movie_record_texts():
    assert m._ep_text(None,1,movie=True)=="正片"
    assert m._ep_text(None,1)=="第1集"
    assert m._latest_text({"latest":(-1,1)},MOVIE)=="正片"
    assert m._latest_text({"latest":(-1,0),"latest_complete":True},MOVIE)=="正片"
    assert m._latest_text({"latest":(1,24)},TV)=="S01第24集"
    have={(29,"115",None):1}; comp={(29,"115",None):1}
    assert m._have_text(have,29,"115",comp,sub=MOVIE)=="正片"
    assert m._have_text({},29,"115",{},sub=MOVIE)=="暂无"
    assert m._cand_detail({"candidate":{"episode_end":1}},movie=True)["episode"]=="正片"
def test_history_ledger_movie_stock():
    # 存量账本无 movie 字段，靠订阅 media_type 识别
    with tempfile.TemporaryDirectory() as d:
        pathlib.Path(d,"hdhaven_ledger.json").write_text(json.dumps(
            {"k":{"at":1,"target":"115","season":None,"episode":1,"points":0,
                  "transferred":True,"subscription_id":29}}))
        orig=m._page_req
        m._page_req=lambda params,path,**kw: ([MOVIE] if path.endswith("/subscriptions") else [])
        try:
            h=m._history({}, {"data_dir":d})
        finally:
            m._page_req=orig
        assert h["ledger"][0]["movie"] is True
def test_page_ledger_movie():
    js=(root/"page.js").read_text()
    assert "types[e.subscription_id] === 'movie'" in js
    assert "const epTxt = isMovie ? '正片'" in js
    assert "[isMovie ? '内容' : '集数', isMovie ? '正片'" in js
