import importlib.util, json, pathlib
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("chase", root / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
js = (root / "page.js").read_text()

def test_version():
    j = json.loads((root / "plugin.json").read_text())
    assert j["version"] == "1.10.63" and m.__version__ == "1.10.63"
    assert (root / "README.md").read_text().startswith("# 追更订阅 v1.10.63")

def test_expand_state_kept_across_refresh():
    # 展开状态按稳定键保存，重建 DOM 时恢复 open/hidden
    assert "const histExpanded = new Set()" in js
    assert "const histCandExpanded = new Set()" in js
    assert "histExpanded.has(histKey)" in js
    assert "histExpanded.add(el.dataset.histKey)" in js
    assert "histExpanded.delete(el.dataset.histKey)" in js
    assert "histCandExpanded.has(candKey)" in js
    assert "data-hist-key" in js and "data-cand-key" in js
    # 连续无新集组键用最早时间，新轮次 prepend 不丢展开
    assert "'group|' + title + '|' + (earliest.at || '')" in js

def test_refresh_no_flash_no_disturb():
    # 数据没变不重渲染（强制轮询不再闪/折叠），变了保留滚动
    assert "if (tab === 'history' && changed)" in js
    assert "(changed || opts.force)) renderHistory" not in js
    seg = js[js.index("async function refreshHistory"):js.index("let histPollUntil")]
    assert "window.scrollTo(0, y)" in seg

def test_utility_token_explicit_sidebar_hidden():
    import json as _json, tempfile
    j = json.loads((root / "plugin.json").read_text())
    tok = [i for i in j["inputs"] if i["name"] == "token"][0]
    # v1.10.63 起对照增量同式：password+空默认值、无假掩码 placeholder
    assert tok == {"name": "token", "label": "OpenAPI 令牌（必填）",
                   "type": "password", "default": "",
                   "help": "实用工具 → OpenAPI 创建。"}
    # 侧栏隐藏令牌区，只留隐藏字段保保存 payload
    assert "令牌与积分" not in js
    assert '<input type="hidden" id="set-token"' in js
    assert "请到实用工具" in js
    # 已保存配置兜底不丢
    with tempfile.TemporaryDirectory() as td:
        data = pathlib.Path(td) / "data"; data.mkdir()
        (pathlib.Path(td) / "settings.json").write_text(_json.dumps(
            {"params": {"token": "saved-token", "enabled": False,
                        "hdhaven_global_max_points": 0}}))
        merged = m._merged_params({"action": "fix"},
                                  {"data_dir": str(data)})
        assert merged["token"] == "saved-token"
        assert merged["enabled"] is False
        assert merged["hdhaven_global_max_points"] == 0
    css = (root / "page.css").read_text()
    assert "position:sticky" not in css.split(".cd-save-bar{")[1].split("}")[0]

if __name__ == "__main__":
    test_version(); test_expand_state_kept_across_refresh()
    test_refresh_no_flash_no_disturb()
    test_utility_token_explicit_sidebar_hidden()
    print("expand keep ok")
