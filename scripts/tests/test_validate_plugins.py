"""校验脚本模拟测试：正常通过、zip 占位符拦截、JS 语法拦截。只看结论不看内容。"""
import base64
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
AUTO = ["ttd-juying", "ttd-wheel", "ttd-share-gate", "strm-incremental-sync", "ttd-nightbar"]


def make_root(td):
    root = pathlib.Path(td)
    (root / "README.md").write_text("\n".join("%s v1.0.0" % p for p in AUTO), encoding="utf-8")
    (root / "releases").mkdir()
    for pid in AUTO:
        d = root / pid
        d.mkdir()
        (d / "plugin.json").write_text(json.dumps({
            "id": pid, "version": "1.0.0", "entry": "plugin.py",
            "sidebar": {"page_js": "page.js", "page_html": "page.html",
                        "page_css": "page.css"}}), encoding="utf-8")
        (d / "plugin.py").write_text("def run(params):\n    return {}\n", encoding="utf-8")
        (d / "page.js").write_text("const x = 1;\n", encoding="utf-8")
        (d / "page.html").write_text("<div></div>", encoding="utf-8")
        (d / "page.css").write_text("div{}", encoding="utf-8")
        (d / "README.md").write_text("# %s v1.0.0\n" % pid, encoding="utf-8")
        with zipfile.ZipFile(root / "releases" / ("%s-v1.0.0.zip" % pid), "w") as z:
            for f in ["plugin.json", "plugin.py", "page.js", "page.html", "page.css", "README.md"]:
                z.write(d / f, f)
    wf = root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "publish-plugins.yml").write_text("paths: [" + ", ".join('"%s/**"' % p for p in AUTO) + "]\n", encoding="utf-8")
    sc = root / "scripts"
    sc.mkdir()
    (sc / "publish_plugins.py").write_text("PLUGINS = %r\n" % AUTO, encoding="utf-8")
    aptv = root / "tgto-aptv"
    (aptv / "packages").mkdir(parents=True)
    desc = "31 个分组，1939 个频道。"
    meta = {"id": "local.aptv.tgtolive", "name": "APTV 电视直播", "version": "1.3.2",
            "type": "video", "adult": False, "description": desc}
    sub = dict(meta, manifest="https://raw.githubusercontent.com/xcgtb/TgtoDrive-Plugins/main/tgto-aptv/plugin.json")
    (aptv / "subscription.json").write_text(json.dumps({"plugins": [sub]}), encoding="utf-8")
    main_js = "const x = 1;\n"
    digest = "sha256-" + base64.b64encode(hashlib.sha256(main_js.encode()).digest()).decode()
    pkg_manifest = dict(meta, entry="main.js", integrity={"files": {"main.js": digest}})
    (aptv / "packages" / "aptv.idjplugin").write_text(json.dumps({"manifest": pkg_manifest, "files": {"main.js": main_js}}), encoding="utf-8")
    with open(root / "README.md", "a", encoding="utf-8") as f:
        f.write("\ntgto-aptv v1.3.2 31 分组 1939 频道\n")
    return root


def run_validate(root):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_plugins.py"), "--root", str(root)],
                          capture_output=True, text=True)


class ValidateSim(unittest.TestCase):
    def test_ok_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_validate(make_root(td))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_placeholder_zip_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_root(td)
            (root / "releases" / "ttd-wheel-v1.0.0.zip").write_bytes(b"placeholder")
            r = run_validate(root)
            self.assertNotEqual(r.returncode, 0)

    def test_bad_js_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = make_root(td)
            (root / "ttd-wheel" / "page.js").write_text("const = ;\n", encoding="utf-8")
            r = run_validate(root)
            self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
