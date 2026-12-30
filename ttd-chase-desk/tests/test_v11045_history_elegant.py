import importlib.util, json, pathlib
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location('chase', root / 'plugin.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

SHOT = """追更完成：
手动立即追更：栖影/盘搜/聚影不受检查间隔限制，积分/额度/暂停/去重照常
Re0·《广州风云》 →115 网盘：来源Re0，候选34条，最新S01第20集，已有S01第28集、第28集（季未知），上限10分；无新集，跳过：已有集数高于候选且不覆盖缺口×30、已有同集/缺口外集数，无更好版本不洗版×4
盘搜·《广州风云》 →115 网盘：来源盘搜，候选20条，最新S01第28集，已有S01第28集、第28集（季未知），0分；无新集，跳过：该链接已转存、已有集数高于候选且不覆盖缺口×19
聚影联动已关闭，跳过
栖影·《广州风云》 →115 网盘：来源栖影，候选3条，最新S01第24集，已有S01第28集、第28集（季未知），上限10分；无新集，跳过
栖影联动子预算 13/2000
栖影积分余额845"""

def test_version():
    j = json.loads((root / "plugin.json").read_text())
    assert mod.__version__ == j["version"]
    assert (root / "README.md").read_text().splitlines()[0] == f"# 追更订阅 v{j['version']}"

def test_one_line_summary_no_false_transfer():
    st = mod._run_stats(SHOT)
    # 盘搜跳过原因「该链接已转存」不误计本轮转存
    assert st['transferred'] == 0 and st['points_spent'] == 0
    assert st['candidates'] == 57
    assert st['summary'] == '《广州风云》无新集 · 候选57 · 0分'
    assert '\n' not in st['summary']

def test_rows_table_no_repeat():
    st = mod._run_stats(SHOT)
    assert [r['source'] for r in st['rows']] == ['Re0', '盘搜', '栖影']
    r0 = st['rows'][0]
    assert (r0['candidates'], r0['latest'], r0['have'], r0['result']) == \
        (34, 'S01E20', 'S01E28', '无新集')
    assert '候选集数更低×30' in r0['reason']
    assert '来源Re0' not in r0['reason'] and '上限' not in r0['reason']
    assert st['notes'] == ['手动检查', '聚影未开启',
                           '栖影预算 13/2000', '栖影余额 845 分']

def test_transfer_summary():
    msg = ('栖影·《广州风云》→115 网盘：来源栖影，候选5条，最新S01E29，'
           '已有S01E28；栖影已转存S01E29，8分：已转存')
    st = mod._run_stats(msg)
    assert st['transferred'] == 1 and st['points_spent'] == 8
    assert st['summary'] == '《广州风云》转存 S01E29 · 8分'

def test_not_due_note():
    st = mod._run_stats('《广州风云》未到检查间隔（每360分钟查，'
                        '约358分钟后再查），本轮未查未转\n'
                        '聚影联动已关闭，跳过')
    assert st['summary'] == '《广州风云》未到期 · 约358分钟后查'
    assert st['rows'] == []

def test_frontend_elegant():
    js = (root/'page.js').read_text(); css = (root/'page.css').read_text()
    assert 'cd-log-one' in js and 'cd-table' in js and 'histSummary' in js
    # 展开不再重复分类/时间/统计/完整结果
    assert '完整结果' not in js and "['分类'" not in js
    assert 'segRows' not in js and 'candRows' not in js
    assert '.cd-log-one' in css and 'white-space:nowrap' in css
    assert '.cd-table' in css
