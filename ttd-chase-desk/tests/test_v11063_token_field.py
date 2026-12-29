import importlib.util, json, pathlib
root = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("chase", root / "plugin.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
js = (root / "page.js").read_text()
j = json.loads((root / "plugin.json").read_text())
inputs = {i["name"]: i for i in j["inputs"]}

def test_version():
    assert j["version"] == "1.10.64" and m.__version__ == "1.10.64"
    assert (root / "README.md").read_text().startswith("# 追更订阅 v1.10.64")

def test_token_matches_incremental_field():
    # 与增量 strm-incremental-sync 的 token 字段逐项对照一致
    inc = json.loads((root.parent / "strm-incremental-sync"
                      / "plugin.json").read_text())
    inc_tok = [i for i in inc["inputs"] if i["name"] == "token"][0]
    assert inputs["token"] == inc_tok
    assert inputs["token"]["type"] == "password"
    assert inputs["token"]["default"] == ""
    assert "placeholder" not in inputs["token"]

def test_hdhaven_token_same_shape():
    hd = inputs["hdhaven_token"]
    assert hd["type"] == "password" and hd["default"] == ""
    assert "placeholder" not in hd
    assert hd["label"] == "栖影Token（一般不用填）"
    assert hd["help"] == "留空复用栖影授权。"

def test_no_fake_mask_copy_anywhere():
    raw = (root / "plugin.json").read_text()
    for fake in ("掩码", "不回显", "••••", "placeholder"):
        assert fake not in raw, fake
    alerts = [c["text"] for c in j["ui"]["components"]
              if c.get("type") == "alert"]
    assert alerts == ["令牌只在这里填，侧边栏只看已保存/未填状态。"]
    # 侧栏状态文案不再声称实用工具显示为空
    assert "显示为空属正常" not in js
    assert "'②令牌：' + (s.token_saved ? '已保存 ✓'" in js

def test_sidebar_token_area_still_hidden():
    assert "令牌与积分" not in js
    assert '<input type="hidden" id="set-token"' in js
    assert '<input type="hidden" id="set-hd-token"' in js
    assert "请到实用工具" in js

if __name__ == "__main__":
    test_version(); test_token_matches_incremental_field()
    test_hdhaven_token_same_shape(); test_no_fake_mask_copy_anywhere()
    test_sidebar_token_area_still_hidden()
    print("token field ok")
