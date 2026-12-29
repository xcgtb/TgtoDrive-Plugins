import importlib.util, json, pathlib
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("chase", root / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_version():
    j = json.loads((root / "plugin.json").read_text())
    assert j["version"] == "1.10.50" and m.__version__ == "1.10.50"
    assert (root / "README.md").read_text().startswith("# 追更订阅 v1.10.50")

def test_stock_not_due_hidden_real_kept():
    rows = [
        {"at": 3, "message": "追更完成：\n《广州风云》未到检查间隔（每360分钟查，约308分钟后再查），本轮未查未转\n栖影联动子预算 13/2000"},
        {"at": 2, "message": "追更完成：\nRe0·《广州风云》→115网盘：来源Re0，候选57条，最新S01E28，已有S01E28，上限10分；无新集，跳过：已有同集\n《九门》未到检查间隔（每360分钟查，约10分钟后再查），本轮未查未转"},
        {"at": 1, "message": "追更完成：\n《嫁金钗》已完结已停止，本轮未查未转（关掉完结自动停止或手动恢复才继续）"},
    ]
    items = m._history_items(rows, [], [], {})
    assert len(items) == 1 and items[0]["at"] == 2
    assert not any("未到期" in n for n in items[0]["stats"]["notes"])

def test_heartbeat_not_recorded_source():
    src = (root / "plugin.py").read_text()
    assert "if manual or params.get('_chase_ran'):" in src
    assert "params['_chase_ran'] = bool(_ran)" in src
    assert "'未到检查间隔' not in x" in src
    js = (root / "page.js").read_text()
    assert "isHeartbeatOnly" in js

def test_detail_expand_and_due_title():
    js = (root / "page.js").read_text()
    assert "cd-cands" in js  # 候选展开块存在
    assert "点开全看" in js and "分享者 " in js and "未注明" in js
    assert "_mergeKey" in js and "<= 180" in js  # 同时间同剧合卡
    assert "it.title !== '到期检查'" in js
    items = m._history_items([], [], [
        {"started_at": 100, "status": "success", "title": "到期检查",
         "subscription_id": 26, "transferred_count": 0,
         "selected_count": 2, "details": []}], {26: "广州风云"})
    assert items[0]["title"] == "广州风云"
    assert items[0]["subscription_id"] == 26
