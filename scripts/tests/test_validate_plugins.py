"""校验脚本模拟测试：正常通过、zip 占位符拦截、JS 语法拦截。只看结论不看内容。"""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
AUTO = ["ttd-juying", "ttd-wheel", "ttd-share-gate", "strm-incremental-sync", "ttd-pansou", "ttd-pt"]


def make_root(td):
    root = pathlib.Path(td)
    (root / "README.md").write_text("\n".join("%s v1.0.0" % p for p in AUTO))
    (root / "releases").mkdir()
    for pid in AUTO:
        d = root / pid
        d.mkdir()
        (d / "plugin.json").write_text(json.dumps({
            "id": pid, "version": "1.0.0", "entry": "plugin.py",
            "sidebar": {"page_js": "page.js", "page_html": "page.html",
                        "page_css": "page.css"}}))
        (d / "plugin.py").write_text("def run(params, context):\n    return {}\n")
        (d / "page.js").write_text("const x = 1;\n")
        (d / "page.html").write_text("<div></div>")
        (d / "page.css").write_text("div{}")
        (d / "README.md").write_text("# %s v1.0.0\n" % pid)
        with zipfile.ZipFile(root / "releases" / ("%s-v1.0.0.zip" % pid), "w") as z:
            for f in ["plugin.json", "plugin.py", "README.md",
                      "page.html", "page.css", "page.js"]:
                z.write(d / f, f)
    (root / "scripts").mkdir()
    (root / "scripts" / "publish_plugins.py").write_text(
        'PLUGINS=%r\n' % AUTO)
    wf = root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "publish-plugins.yml").write_text(
        "paths: [%s]\n" % ",".join('"%s/**"' % p for p in AUTO))
    return root


def validate(root):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_plugins.py"),
         "--scope", "auto", "--root", str(root)],
        capture_output=True, text=True)


class ValidateTest(unittest.TestCase):
    def test_good_root_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r = validate(make_root(td))
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("校验结论：通过", r.stdout)

    def test_placeholder_in_zip_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_root(td)
            zpath = root / "releases" / "ttd-wheel-v1.0.0.zip"
            with zipfile.ZipFile(zpath, "a") as z:
                z.writestr("extra.py", "KEY = '__APP_KEY__'\n")
            r = validate(root)
            self.assertEqual(r.returncode, 1)
            self.assertIn("zip 内含占位符", r.stdout)
            self.assertNotIn("__APP_KEY__", r.stdout)  # 只输出结论，不回显内容

    def test_js_syntax_and_missing_page_file_fail(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_root(td)
            (root / "ttd-wheel" / "page.js").write_text("const = ;\n")
            (root / "ttd-juying" / "page.css").unlink()
            r = validate(root)
            self.assertEqual(r.returncode, 1)
            self.assertIn("JS 语法错误", r.stdout)
            self.assertIn("引用的文件缺失", r.stdout)


class MarketIndexPendingTest(unittest.TestCase):
    """源码升版 zip 未打包时索引滞后只 WARN；zip 已在而索引错仍 FAIL。"""

    def _root_with_index(self, td, with_zip):
        root = pathlib.Path(td)
        (root / "releases").mkdir()
        d = root / "ttd-wheel"
        d.mkdir()
        (d / "plugin.json").write_text(json.dumps(
            {"id": "ttd-wheel", "version": "0.7.11"}))
        if with_zip:
            (root / "releases" / "ttd-wheel-v0.7.11.zip").write_bytes(b"zip")
        (root / "plugins.json").write_text(json.dumps({
            "schema_version": 1,
            "plugins": [{
                "id": "ttd-wheel", "version": "0.7.10",
                "download_url": "https://github.com/xcgtb/TgtoDrive-Plugins"
                                "/releases/download/ttd-wheel-v0.7.10"
                                "/ttd-wheel-v0.7.10.zip",
                "size": 3, "sha256": "0" * 64}]}))
        return root

    def _check(self, root):
        sys.path.insert(0, str(ROOT / "scripts"))
        import validate_plugins
        validate_plugins.results.clear()
        validate_plugins.check_market_index(root)
        return list(validate_plugins.results)

    def test_pending_zip_index_lag_warns_not_fails(self):
        with tempfile.TemporaryDirectory() as td:
            results = self._check(self._root_with_index(td, with_zip=False))
            self.assertFalse([r for r in results if r[0] == "FAIL"], results)
            self.assertTrue([r for r in results if r[0] == "WARN"], results)

    def test_zip_present_index_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            results = self._check(self._root_with_index(td, with_zip=True))
            self.assertTrue([r for r in results if r[0] == "FAIL"], results)


if __name__ == "__main__":
    unittest.main()
