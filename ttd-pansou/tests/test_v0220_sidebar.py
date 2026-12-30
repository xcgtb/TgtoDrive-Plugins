import importlib.util, json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pansou", ROOT / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
MANIFEST = json.loads((ROOT / "plugin.json").read_text())
HTML = (ROOT / "page.html").read_text()
JS = (ROOT / "page.js").read_text()
CSS = (ROOT / "page.css").read_text()


def test_version():
    assert m.VERSION == MANIFEST["version"]


def test_sources_display_only_hidden_when_off():
    # 来源是只读胶囊不是按钮，初始隐藏等设置状态，关掉不留变灰占位
    assert 'class="ps-source"' in HTML
    assert '#ps-types button' not in JS
    assert 'aria-pressed' not in HTML.split('id="ps-types"')[1].split('id="ps-kind"')[0]
    for t in ("115", "123", "guangya", "magnet", "ed2k"):
        assert f'data-t="{t}" hidden' in HTML
    assert "b.hidden = true" in JS and "b.hidden = false" in JS
    assert "b.disabled" not in JS.split("function applyEnabled")[1].split("}")[0]
    assert ":disabled{opacity:.35" not in CSS
    assert "已在实用工具关闭" not in JS
    # 打开自动弹出 + 回页面刷新来源状态
    assert "ps-pop" in JS and "@keyframes ps-pop" in CSS
    assert "window.addEventListener('focus', maybeRefresh)" in JS
    assert "visibilitychange" in JS
    # 搜索用当前显示（已打开）的来源，搜前等状态回来
    assert "var types = shownTypes();" in JS
    assert JS.index("await statusPromise;") < JS.index("var types = shownTypes();")


def test_no_selection_memory():
    assert "savePrefs" not in JS and "savedPrefs" not in JS
    assert "localStorage.removeItem('ttd-pansou-prefs-v1')" in JS
    assert "var kindFilter = 'all'" in JS
    assert "记住" not in HTML
    # 最近搜索是搜索历史不是选择记忆，保留
    assert "ttd-pansou-recent-v1" in JS


def test_guide_copy():
    assert "来源在右上角设置里开关：需要的打开，不需要的关掉" in HTML
    assert "选来源" not in HTML
    assert "多选几个来源" not in HTML + JS
    assert HTML.count("<li>") == 2  # 使用说明精简两句
    assert "-webkit-line-clamp:2" in CSS  # 结果卡标题两行截断
    assert ".ps-tag{font-size:11.5px;padding:1px 9px" in CSS  # 标签收紧


def test_home_collapses_after_results():
    # 快捷词已去掉，首页只保留使用说明（最近搜索保留），搜出结果收起；
    # hidden 必须压过 #ps-home 的 display:grid，否则收不起来
    assert 'id="ps-hot-card"' not in HTML and "快捷词" not in HTML + JS
    assert 'id="ps-guide-card"' in HTML
    assert HTML.index('id="ps-home"') < HTML.index('id="ps-guide-card"')
    assert HTML.index('id="ps-guide-card"') < HTML.index('id="ps-list"')
    assert "home.hidden = items.length > 0;" in JS
    assert "#ps-root [hidden]{display:none!important}" in CSS


def test_long_capsules_tight_gap():
    assert ".ps-source,.ps-kind button{padding:7px 22px" in CSS
    assert "border-radius:999px" in CSS
    assert ".ps-types,.ps-kind{display:flex;gap:6px" in CSS
    assert ".ps-chips{display:flex;flex-wrap:wrap;gap:6px}" in CSS
    assert ".ps-chips button{" in CSS and "padding:7px 20px" in CSS


def test_token_and_base_unchanged():
    # 令牌只在实用工具、侧栏只标注；服务地址自动读本体不写死
    tok = [i for i in MANIFEST["inputs"] if i["name"] == "token"][0]
    assert tok["type"] == "password" and tok["default"] == ""
    assert [i["name"] for i in MANIFEST["inputs"]][-2:] == ["api_base", "token"]
    assert 'type="password"' not in HTML
    assert "已保存 ✓（在实用工具改）" in JS
    assert "_resolve_base" in (ROOT / "plugin.py").read_text()
    st = m.handle_page_action("status", {}, {"params": {"enable_magnet": False}})
    assert "magnet" not in st["enabled_types"] and st["base"]


def test_root_readme_synced():
    root_readme = (ROOT.parent / "README.md").read_text(encoding="utf-8")
    version = MANIFEST["version"]
    row = next(line for line in root_readme.splitlines() if "](ttd-pansou/)" in line)
    assert f"| v{version} |" in row
    assert f"releases/ttd-pansou-v{version}.zip" in row


def test_guide_copy_in_root_readme_scope():
    assert "来源在右上角设置里开关" in HTML
