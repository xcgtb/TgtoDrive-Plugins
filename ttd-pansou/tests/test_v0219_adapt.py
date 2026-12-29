import importlib.util, json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pansou", ROOT / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
MANIFEST = json.loads((ROOT / "plugin.json").read_text())
HTML = (ROOT / "page.html").read_text()
JS = (ROOT / "page.js").read_text()

def test_token_field_format_kept():
    # password+空默认+无 placeholder 假掩码，才能回显小眼睛
    tok = [i for i in MANIFEST["inputs"] if i["name"] == "token"][0]
    assert tok["type"] == "password" and tok["default"] == ""
    assert "placeholder" not in tok
    assert "已保存" in tok["help"] and "未填" in tok["help"]
    # 配置一次的沉底：令牌最后、服务地址倒数第二
    assert [i["name"] for i in MANIFEST["inputs"]][-2:] == ["api_base", "token"]
    # 侧栏不重复映射令牌：无密码框、无令牌输入
    assert 'type="password"' not in HTML and "ps-token" not in HTML + JS
    assert "****" not in HTML + JS
    assert MANIFEST["sidebar"]["actions"] == ["status", "search", "transfer"]
    assert MANIFEST["version"] == m.VERSION == "0.2.21"

def test_status_reports_saved_without_value():
    st = m.handle_page_action("status", {}, {"params": {"token": "secret-x",
                                                       "enable_guangya": False}})
    assert st["token_saved"] is True and "secret-x" not in repr(st)
    assert "guangya" not in st["enabled_types"] and "115" in st["enabled_types"]
    st2 = m.handle_page_action("status", {}, {"params": {}})
    assert st2["token_saved"] is False

def test_search_effective_types_dynamic(monkeypatch):
    monkeypatch.setattr(m, "_fetch", lambda *a, **k: [])
    r = m.handle_page_action("search", {"kw": "片", "types": ["115", "ed2k", "guangya"]},
                             {"params": {"token": "t", "enable_guangya": False}})
    assert r["types"] == ["115", "ed2k"] and r["token_saved"] is True
    bad = m.handle_page_action("search", {"kw": "片", "types": ["nope"]}, {"params": {}})
    assert "error" in bad
    off = m.handle_page_action("search", {"kw": "片", "types": ["guangya"]},
                               {"params": {"enable_guangya": False}})
    assert "实用工具" in off["error"]

def test_transfer_guards():
    r = m.handle_page_action("transfer", {"url": "https://x", "type": "115"},
                             {"params": {}})
    assert "未填" in r["error"] and "实用工具" in r["error"]
    r = m.handle_page_action("transfer", {"url": "", "type": "115"},
                             {"params": {"token": "t"}})
    assert "链接为空" in r["error"]
    r = m.handle_page_action("transfer", {"url": "https://x", "type": "quark"},
                             {"params": {"token": "t"}})
    assert "不支持" in r["error"]

def test_frontend_dynamic_and_state_kept():
    # 来源文案动态：副标题不写死五路，按勾选生成
    assert "115 / 123 / 光鸭 / 磁力 / ED2K" not in HTML
    assert 'id="ps-subtitle"' in HTML and "updateSubtitle" in JS
    assert "typeLabels(sel)" in JS and "typeLabels(lastTypes)" in JS
    # 令牌状态沉底只读标注
    assert HTML.index('id="ps-config-note"') > HTML.index('id="ps-list"')
    assert "已保存 ✓" in JS and "未填" in JS and "applyEnabled" in JS
    # 搜索不闪清旧结果；切筛选保留已提交状态
    assert "list.innerHTML = ''; empty.hidden" not in JS
    assert "itemState[stateKey] = 'done'" in JS
    assert "itemState[stateKey] === 'done'" in JS
