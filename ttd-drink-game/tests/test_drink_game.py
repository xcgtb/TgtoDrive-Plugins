import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_plugin():
    spec = importlib.util.spec_from_file_location("drink", ROOT / "plugin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_returns_punishment():
    mod = load_plugin()
    out = mod.run({}, {})
    assert out["message"].startswith("🍻 惩罚抽中：")
    assert any(p in out["message"] for p in mod.PUNISHMENTS)
    assert out["ui"]


def test_manifest_sidebar():
    m = json.loads((ROOT / "plugin.json").read_text())
    assert m["id"] == "ttd-drink-game"
    assert m["author"] == "β"
    assert m["sidebar"]["label"] == "喝酒小游戏"
    for f in ("page.js", "page.html", "page.css"):
        assert (ROOT / f).exists()


def test_page_has_five_games():
    js = (ROOT / "page.js").read_text()
    for kw in ("转盘", "国王牌", "真心话", "骰子猜大小", "成人走步棋", "记杯数", "随机点名"):
        assert kw in js
    assert js.count("task:") >= 24  # 走步棋 24 格
