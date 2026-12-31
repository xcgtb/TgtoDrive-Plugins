"""中转登录的状态隔离、失败脱敏和请求头保护。"""
import importlib.util
from pathlib import Path
from unittest.mock import patch
from urllib.request import HTTPRedirectHandler

SPEC = importlib.util.spec_from_file_location(
    "relay_auth", Path(__file__).resolve().parents[1] / "plugin.py")
plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plugin)


def test_invalid_window_or_expired_attempt_never_exchanges(tmp_path):
    ctx = {"data_dir": str(tmp_path), "redirect_uri": "https://nas.invalid/cb", "state": "first"}
    with patch.object(plugin.time, "time", return_value=1000):
        plugin.build_oauth_url(ctx)
    with patch.object(plugin, "_request") as request:
        with patch.object(plugin.time, "time", return_value=1100):
            assert plugin._pending_attempt(ctx, "first")
            plugin._save_json(tmp_path / "token.json", {"access_token": "other-login"})
            assert not plugin.handle_oauth_callback("c", "second", ctx)["authorized"]
        with patch.object(plugin.time, "time", return_value=1600):
            assert not plugin.handle_oauth_callback("c", "first", ctx)["authorized"]
        request.assert_not_called()


def test_failure_only_returns_public_error(tmp_path):
    ctx = {"data_dir": str(tmp_path), "redirect_uri": "https://nas.invalid/cb", "state": "s"}
    plugin.build_oauth_url(ctx)
    with patch.object(plugin, "_request", side_effect=plugin.HavenError("invalid_grant", "test-private-detail")):
        result = plugin.handle_oauth_callback("c", "s", ctx)
    assert not result["authorized"] and result["error_code"] == "invalid_grant"
    assert "test-private-detail" not in str(result)
    assert not (tmp_path / "oauth_debug.log").exists()


def test_no_bearer_forwarding_on_redirect():
    with patch.object(plugin.urllib.request, "urlopen") as send:
        send.return_value.__enter__.return_value.read.return_value = b"{}"
        plugin._request("GET", plugin.API + "/me", token="fake")
        original = send.call_args.args[0]
    assert original.get_header("Authorization") == "Bearer fake"
    redirected = HTTPRedirectHandler().redirect_request(
        original, None, 302, "Found", {}, "https://other.invalid/")
    assert not redirected.has_header("Authorization")
