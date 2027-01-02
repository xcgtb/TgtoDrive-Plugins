#!/usr/bin/env python3
"""发布前校验：语法 / manifest / 页面与图标文件 / ZIP 内容 / 占位符 / 版本一致性。

只输出校验结论（插件名 + OK/WARN/FAIL + 原因类别），不输出任何文件内容或凭证值。
用法：
  python3 scripts/validate_plugins.py            # 全部插件 + APTV（仅校验工作流）
  python3 scripts/validate_plugins.py --scope auto   # 只查 Actions 自动打包的插件（发布前）
退出码：有 FAIL 为 1，否则 0。当前版本 zip 尚未生成只记 WARN（待打包/待手动上传）。
"""
import argparse
import base64
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

# Actions 自动打包的插件（与 publish_plugins.py 保持一致，校验时会互相核对）
AUTO_PLUGINS = ["ttd-juying", "ttd-wheel", "ttd-share-gate", "strm-incremental-sync", "ttd-pansou", "ttd-pt"]
# 源码含应用凭证占位符、完整包手动上传的插件：源码占位正常，正式 zip 里绝不能有
MANUAL_PLUGINS = ["ttd-hdhaven", "ttd-chase-desk"]
PLACEHOLDER = re.compile(r"__[A-Z][A-Z0-9_]+__")
VERSION = re.compile(r"^\d+\.\d+\.\d+$")

results = []  # (level, scope_name, message)


def report(level, name, message):
    results.append((level, name, message))


def js_syntax_ok(source_text):
    """用 node --check 查 JS 语法；无 node 时返回 None（记 WARN 不误判）。"""
    node = shutil.which("node")
    if not node:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as f:
        f.write(source_text)
        path = f.name
    try:
        return subprocess.run([node, "--check", path],
                              capture_output=True).returncode == 0
    finally:
        pathlib.Path(path).unlink(missing_ok=True)


def local_refs(manifest):
    """manifest 里引用的本地文件：entry、侧栏 page_*、plugin:// 图标、注入 js。"""
    refs = set()
    if manifest.get("entry"):
        refs.add(manifest["entry"])
    sidebars = manifest.get("sidebar") or []
    if isinstance(sidebars, dict):
        sidebars = [sidebars]
    for sb in sidebars:
        if not isinstance(sb, dict):
            continue
        for key in ("page_js", "page_html", "page_css"):
            if sb.get(key):
                refs.add(sb[key])
        icon = sb.get("icon") or ""
        if icon.startswith("plugin://"):
            refs.add(icon[len("plugin://"):])

    def walk(value):
        if isinstance(value, str):
            if value.startswith("plugin://"):
                refs.add(value[len("plugin://"):])
            elif re.fullmatch(r"[\w./-]+\.js", value) and "://" not in value:
                refs.add(value)
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    walk(manifest)
    return sorted(r for r in refs if r and not r.startswith(("http://", "https://")))


def check_page_help_consistency(root, pid, manifest):
    """page.js CONFIG 字段说明与 plugin.json inputs 说明必须一致，
    防页面显示旧文案（第三轮复查 P1）。无 CONFIG 的页面跳过。"""
    pj = root / pid / "page.js"
    if not pj.exists():
        return
    m = re.search(r"const CONFIG = (\{.*?\});\n", pj.read_text(errors="ignore"), re.S)
    if not m:
        return
    try:
        cfg = json.loads(m.group(1))
    except Exception:
        report("FAIL", pid, "page.js CONFIG 不是合法 JSON")
        return
    inputs = {x.get("name"): x.get("help") for x in manifest.get("inputs") or []}
    for f in cfg.get("fields") or []:
        if f.get("name") in inputs and (f.get("help") or None) != (inputs[f["name"]] or None):
            report("FAIL", pid, "page.js 与 plugin.json 字段说明不一致：%s" % f["name"])


# 中转启用后，手动包仅可填入公开的 UUID，所有附件禁止夹带应用密钥。
PUBLIC_ID = rb"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}"
HAVEN_SECRET = re.compile(rb"hda_[A-Za-z0-9_-]{12,}|X-HDHaven-App-Key", re.I)


def matches_source(pid, name, source, packed):
    if name.endswith((".py", ".js", ".md", ".html", ".json", ".css", ".svg")):
        source = source.replace(b"\r\n", b"\n")
        packed = packed.replace(b"\r\n", b"\n")
    if source == packed:
        return True
    # 完整包只允许替换栖影公开标识 client_id（密钥走中转、不进包），
    # 除此之外逐字节校验。
    if pid in MANUAL_PLUGINS and name in ("plugin.py", "plugin.json"):
        parts = re.split(rb"__HDHAVEN_CLIENT_ID__", source)
        if len(parts) > 1:
            return bool(re.fullmatch(PUBLIC_ID.join(map(re.escape, parts)), packed))
    return False


def check_toolbox(root, pid, root_readme, prepackage=False):
    d = root / pid
    name = pid
    manifest_path = d / "plugin.json"
    if not manifest_path.exists():
        report("FAIL", name, "缺 plugin.json")
        return
    try:
        manifest = json.loads(manifest_path.read_text())
    except Exception:
        report("FAIL", name, "plugin.json 不是合法 JSON")
        return
    version = str(manifest.get("version") or "")
    if manifest.get("id") != pid:
        report("FAIL", name, "manifest id 与目录名不一致")
    if not VERSION.match(version):
        report("FAIL", name, "manifest version 格式异常")
    check_page_help_consistency(root, pid, manifest)
    refs = local_refs(manifest)
    for ref in refs:
        if not (d / ref).exists():
            report("FAIL", name, "manifest 引用的文件缺失：%s" % ref)
    # Python 语法（只编译不执行）
    entry = d / (manifest.get("entry") or "plugin.py")
    if entry.exists():
        try:
            compile(entry.read_text(), str(entry), "exec")
        except SyntaxError:
            report("FAIL", name, "plugin.py 语法错误")
        # 自动打包插件源码不该有占位符（手动插件源码占位是设计，只查 zip）
        if pid in AUTO_PLUGINS and PLACEHOLDER.search(entry.read_text()):
            report("FAIL", name, "自动打包插件源码含占位符")
    # JS 语法：侧栏 page.js 与 manifest 引用的注入 js
    for ref in refs:
        if ref.endswith(".js") and (d / ref).exists():
            ok = js_syntax_ok((d / ref).read_text(errors="ignore"))
            if ok is None:
                report("WARN", name, "无 node，未查 JS 语法：%s" % ref)
            elif not ok:
                report("FAIL", name, "JS 语法错误：%s" % ref)
    # README 与根 README 版本一致
    readme = d / "README.md"
    if not readme.exists():
        report("FAIL", name, "缺 README.md")
    elif version and ("v" + version) not in readme.read_text(errors="ignore"):
        report("FAIL", name, "README 未写当前版本 v%s" % version)
    if root_readme and version and ("v" + version) not in root_readme:
        report("FAIL", name, "根 README 未写当前版本 v%s" % version)
    # 当前版本 zip：有则查内容，无则 WARN 待打包/待手动上传
    zpath = root / "releases" / ("%s-v%s.zip" % (pid, version))
    if not zpath.exists():
        report("WARN", name, "releases 暂无 v%s zip（待打包/待手动上传）" % version)
    else:
        try:
            with zipfile.ZipFile(zpath) as z:
                names = z.namelist()
                required = {"plugin.json", "plugin.py", "README.md"} | set(refs)
                missing = sorted(required - set(names))
                if missing:
                    report("FAIL", name, "zip 缺文件：%s" % ",".join(missing))
                if "plugin.json" in names:
                    inner = json.loads(z.read("plugin.json"))
                    if str(inner.get("version")) != version or inner.get("id") != pid:
                        report("FAIL", name, "zip 内 manifest 与源码版本不一致")
                if len(names) != len(set(names)):
                    report("FAIL", name, "zip 文件名重复")
                for n in sorted(required | {"page.js", "page.css", "page.html"}):
                    if n in names and (d / n).is_file() and not matches_source(
                            pid, n, (d / n).read_bytes(), z.read(n)):
                        # 打包前校验：自动打包插件的旧 zip 将被重新
                        # 生成，同版改源码不能被旧 zip 拦住永不打包；
                        # 打包后全量校验仍 FAIL 严查。
                        level = "WARN" if prepackage and pid in AUTO_PLUGINS else "FAIL"
                        report(level, name, "zip 内 %s 与源码不一致%s" % (
                            n, "（待重新打包）" if level == "WARN" else ""))
                for n in names:
                    if pid in MANUAL_PLUGINS and HAVEN_SECRET.search(z.read(n)):
                        report("FAIL", name, "完整包疑似包含栖影应用凭证，禁止发布")
                    if n.endswith((".py", ".js", ".json", ".md", ".html")):
                        if PLACEHOLDER.search(z.read(n).decode("utf-8", "ignore")):
                            report("FAIL", name, "zip 内含占位符：%s" % n)
        except Exception:
            report("FAIL", name, "zip 无法读取")
    if not any(l == "FAIL" and n == name for l, n, _ in results):
        report("OK", name, "v%s 校验通过" % version)


def check_aptv(root, root_readme):
    name = "tgto-aptv"
    d = root / name
    try:
        sub = json.loads((d / "subscription.json").read_text())
        pkg = json.loads((d / "packages" / "aptv.idjplugin").read_text())
    except Exception:
        report("FAIL", name, "subscription.json 或插件包不是合法 JSON")
        return
    desc = (sub.get("plugins") or [{}])[0]
    manifest = pkg.get("manifest") or {}
    version = str(manifest.get("version") or "")
    for key in ("id", "version", "name", "type", "adult", "description"):
        if desc.get(key) != manifest.get(key):
            report("FAIL", name, "订阅与插件包 %s 不一致" % key)
    if "xcgtb/TgtoDrive-Plugins" not in str(desc.get("manifest") or ""):
        report("FAIL", name, "订阅 manifest 未指向主仓库入口")
    entry = manifest.get("entry") or "main.js"
    js = (pkg.get("files") or {}).get(entry)
    if not js:
        report("FAIL", name, "插件包缺入口脚本")
    else:
        digest = "sha256-" + base64.b64encode(
            hashlib.sha256(js.encode()).digest()).decode()
        if (manifest.get("integrity", {}).get("files", {}).get(entry)) != digest:
            report("FAIL", name, "插件包完整性校验值不一致")
        if PLACEHOLDER.search(js):
            report("FAIL", name, "插件包内含构建占位符")
        ok = js_syntax_ok(js)
        if ok is False:
            report("FAIL", name, "插件包 JS 语法错误")
        elif ok is None:
            report("WARN", name, "无 node，未查插件包 JS 语法")
    # 根 README 版本与分组/频道数跟订阅描述对齐
    m = re.search(r"(\d+) 个分组，(\d+) 个频道", str(manifest.get("description") or ""))
    if root_readme:
        if version and ("v" + version) not in root_readme:
            report("FAIL", name, "根 README 未写当前版本 v%s" % version)
        if m and ("%s 分组 %s 频道" % m.groups()) not in root_readme:
            report("FAIL", name, "根 README 分组/频道数与订阅不一致")
    if not any(l == "FAIL" and n == name for l, n, _ in results):
        report("OK", name, "v%s 校验通过" % version)


def check_publish_wiring(root):
    """自动打包清单与工作流触发路径互相对齐，手动插件不进发布触发。"""
    name = "publish"
    script = root / "scripts" / "publish_plugins.py"
    workflow = root / ".github" / "workflows" / "publish-plugins.yml"
    if script.exists():
        text = script.read_text(errors="ignore")
        for pid in AUTO_PLUGINS:
            if pid not in text:
                report("FAIL", name, "publish_plugins.py 未包含 %s" % pid)
        for pid in MANUAL_PLUGINS:
            # 只查 PLUGINS 清单行，注释里提到手动插件是正常的
            for line in text.splitlines():
                if line.startswith("PLUGINS") and pid in line:
                    report("FAIL", name, "手动插件 %s 不应进自动打包清单" % pid)
    if workflow.exists():
        text = workflow.read_text(errors="ignore")
        for pid in AUTO_PLUGINS:
            if ("%s/**" % pid) not in text:
                report("FAIL", name, "发布工作流触发路径缺 %s/**" % pid)
        for pid in MANUAL_PLUGINS:
            if ("%s/**" % pid) in text:
                report("FAIL", name, "手动插件 %s 不应触发自动打包" % pid)
    else:
        report("WARN", name, "本地无发布工作流文件，未查触发路径")
    if not any(l == "FAIL" and n == name for l, n, _ in results):
        report("OK", name, "自动打包清单与触发路径对齐")


def check_market_index(root, prepackage=False):
    """plugins.json 市场索引与各插件当前版本 zip 逐项对齐。

    索引缺失是 FAIL（本体缓存过索引后删掉会报错、不走扫描）；版本/sha256/
    download_url 对不上是 FAIL——市场会按索引校验，错了装不上也看不到更新。
    例外：源码刚升版、当前版本 zip 还没打包/上传时索引必然滞后一版，
    此时只 WARN（待打包，publish bot 或手动上传后同轮更新索引再严查），
    否则每次升版提交 validate 必红、红叉失去信号意义。zip 已在 releases
    而索引对不上仍 FAIL。
    """
    name = "market-index"
    index_path = root / "plugins.json"
    if not index_path.exists():
        report("FAIL", name, "根目录缺 plugins.json（删索引本体报错，恢复索引）")
        return
    try:
        index = json.loads(index_path.read_text())
        entries = {e["id"]: e for e in index["plugins"]}
        if len(entries) != len(index["plugins"]):
            report("FAIL", name, "市场索引存在重复插件 ID")
    except Exception:
        report("FAIL", name, "plugins.json 不是合法市场索引")
        return
    if index.get("schema_version") != 1:
        report("FAIL", name, "plugins.json schema_version 不是 1")
    for pid in AUTO_PLUGINS + MANUAL_PLUGINS:
        manifest_path = root / pid / "plugin.json"
        if not manifest_path.exists():
            continue
        version = str(json.loads(manifest_path.read_text()).get("version") or "")
        entry = entries.get(pid)
        if entry is None:
            report("FAIL", name, "%s 未进市场索引" % pid)
            continue
        zname = "%s-v%s.zip" % (pid, version)
        zpath = root / "releases" / zname
        # 待打包：当前版本 zip 还不在 releases，索引滞后只 WARN
        pending = not zpath.exists()
        level = "WARN" if pending else "FAIL"
        suffix = "（待打包/待手动上传后更新索引）" if pending else ""
        if str(entry.get("version")) != version:
            report(level, name, "%s 索引版本 %s 与源码 %s 不一致%s"
                   % (pid, entry.get("version"), version, suffix))
        expected_url = ("https://github.com/xcgtb/TgtoDrive-Plugins"
                        "/releases/download/%s-v%s/%s" % (pid, version, zname))
        if entry.get("download_url") != expected_url:
            report(level, name, "%s download_url 不是固定 tag Release 附件%s"
                   % (pid, suffix))
        if zpath.exists():
            data = zpath.read_bytes()
            if entry.get("size") != len(data) or \
                    entry.get("sha256") != hashlib.sha256(data).hexdigest():
                report("FAIL", name, "%s 索引 size/sha256 与 zip 不一致" % pid)
    pat = re.compile(r"^(.+)-v(\d+(?:\.\d+)*)\.zip$")
    by = {}
    rel = root / "releases"
    if rel.exists():
        for z in sorted(rel.glob("*.zip")):
            mm = pat.match(z.name)
            if mm:
                by.setdefault(mm.group(1), []).append(z.name)
    for pid, names in sorted(by.items()):
        if len(names) > 1:
            report("WARN" if prepackage else "FAIL", name,
                   "%s releases 有 %d 个包只许留最新：%s" % (pid, len(names), ", ".join(names)))
    if not any(l == "FAIL" and n == name for l, n, _ in results):
        pending_warn = any(l == "WARN" and n == name for l, n, _ in results)
        report("OK", name, "plugins.json %s，releases 共 %d 包只留最新"
               % ("有插件待打包后更新索引" if pending_warn
                  else "与 %d 个插件当前版本对齐" % len(entries),
                  sum(len(v) for v in by.values())))

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--scope", choices=["all", "auto"], default="all")
    parser.add_argument("--root", default=None, help="仓库根目录（默认脚本上级）")
    parser.add_argument("--prepackage", action="store_true",
                        help="打包前校验：自动插件旧 zip 与源码不一致只 WARN")
    args = parser.parse_args(argv)
    root = pathlib.Path(args.root) if args.root else pathlib.Path(__file__).resolve().parent.parent
    root_readme_path = root / "README.md"
    root_readme = root_readme_path.read_text(errors="ignore") if root_readme_path.exists() else ""
    if args.scope == "auto":
        plugins = AUTO_PLUGINS
    else:
        plugins = sorted(p.parent.name for p in root.glob("*/plugin.json"))
    for pid in plugins:
        check_toolbox(root, pid, root_readme, prepackage=args.prepackage)
    if args.scope == "all":
        check_aptv(root, root_readme)
    check_publish_wiring(root)
    if args.scope == "all":
        check_market_index(root, prepackage=args.prepackage)
    fails = 0
    for level, name, message in results:
        print("%s %s：%s" % (level, name, message))
        fails += level == "FAIL"
    print("校验结论：%s（FAIL %d，WARN %d）" % (
        "不通过" if fails else "通过", fails,
        sum(1 for l, _, _ in results if l == "WARN")))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
