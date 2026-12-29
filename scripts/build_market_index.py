#!/usr/bin/env python3
"""生成标准插件市场索引 plugins.json。

本体市场标准：根目录 plugins.json + GitHub Releases 固定 tag 附件
（download_url 必须是 releases/download/<tag>/<文件>，不能指仓库内
releases/ 文件夹，也不能用 latest）。没有索引时本体扫仓库快照，
releases/ 旧包太多（候选 >200）会仓库识别失败、可更新恒为 0。

用法：
  python3 scripts/build_market_index.py                  # 只生成 plugins.json
  python3 scripts/build_market_index.py --publish-releases
      # 先用 gh 把各插件最新 zip 发到固定 tag 的 Release 附件，再生成索引
      # （Actions 里跑，GH_TOKEN 由 workflow 注入；本地不要跑这一档）
每个插件只收录 plugin.json 声明的当前版本，zip 必须已在 releases/ 里，
且包内 manifest 的 id/version 与源码一致、无占位符，否则报错停下，
不生成指向坏包的索引。releases/ 只留各插件最新版（+ APTV 最新版），
旧 zip 直接删——堆太多会让无索引时的快照扫描候选超限、市场识别失败。
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = "xcgtb/TgtoDrive-Plugins"
# 市场收录的工具箱插件（APTV 是虚拟库订阅，不进工具箱市场）
PLUGINS = [
    "ttd-hdhaven",
    "ttd-chase-desk",
    "ttd-juying",
    "ttd-pansou",
    "ttd-share-gate",
    "strm-incremental-sync",
    "ttd-wheel",
]
CATEGORIES = {
    "ttd-hdhaven": "资源检索",
    "ttd-chase-desk": "追更",
    "ttd-juying": "资源检索",
    "ttd-pansou": "资源检索",
    "ttd-share-gate": "分享整理",
    "strm-incremental-sync": "同步",
    "ttd-wheel": "娱乐",
}
REQUIREMENTS = {
    "strm-incremental-sync": ["requests>=2.31"],
}
PLACEHOLDER = re.compile(rb"__[A-Z][A-Z0-9_]+__")


def build_entries():
    entries = []
    for pid in PLUGINS:
        manifest = json.loads((ROOT / pid / "plugin.json").read_text())
        if manifest.get("id") != pid:
            raise SystemExit(f"{pid}: plugin.json id 不一致")
        version = str(manifest["version"])
        zname = f"{pid}-v{version}.zip"
        zpath = ROOT / "releases" / zname
        if not zpath.exists():
            raise SystemExit(f"{pid}: releases/ 缺当前版本包 {zname}，先打包/上传再建索引")
        with zipfile.ZipFile(zpath) as z:
            inner = json.loads(z.read("plugin.json"))
            if inner.get("id") != pid or str(inner.get("version")) != version:
                raise SystemExit(f"{pid}: zip 内 manifest 与源码版本不一致")
            for name in z.namelist():
                if name.endswith((".py", ".js", ".json", ".md", ".html")):
                    if PLACEHOLDER.search(z.read(name)):
                        raise SystemExit(f"{pid}: zip 内含占位符 {name}，拒绝进索引")
        data = zpath.read_bytes()
        tag = f"{pid}-v{version}"
        entries.append({
            "id": pid,
            "name": manifest["name"],
            "description": manifest.get("description", ""),
            "author": manifest.get("author", "β"),
            "version": version,
            "category": CATEGORIES[pid],
            "homepage": f"https://github.com/{REPO}",
            "download_url": f"https://github.com/{REPO}/releases/download/{tag}/{zname}",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "python_requires": ">=3.11",
            "requirements": REQUIREMENTS.get(pid, []),
            "status": "active",
            "notice": "",
            "_tag": tag,
            "_zpath": str(zpath),
        })
    return entries


def publish_releases(entries):
    for e in entries:
        tag, zpath = e["_tag"], e["_zpath"]
        view = subprocess.run(
            ["gh", "release", "view", tag, "--repo", REPO],
            capture_output=True, text=True)
        if view.returncode == 0:
            # 已有同 tag Release：附件同名覆盖，保证与索引 sha256 一致
            subprocess.run(
                ["gh", "release", "upload", tag, zpath, "--repo", REPO, "--clobber"],
                check=True)
            print(f"{tag}: Release 已存在，附件已覆盖")
        else:
            subprocess.run(
                ["gh", "release", "create", tag, zpath, "--repo", REPO,
                 "--title", f"{e['name']} v{e['version']}",
                 "--notes", e["description"] or e["name"]],
                check=True)
            print(f"{tag}: Release 已创建")


def prune_old_zips(entries):
    """releases/ 只留最新版：7 个工具箱插件当前包 + APTV 最高版本包。"""
    keep = {pathlib.Path(e["_zpath"]).name for e in entries}
    aptv = sorted((ROOT / "releases").glob("tgto-aptv-v*.zip"),
                  key=lambda p: [int(x) for x in
                                 re.search(r"v([\d.]+)\.zip$", p.name).group(1).split(".")])
    if aptv:
        keep.add(aptv[-1].name)
    removed = 0
    for z in (ROOT / "releases").glob("*.zip"):
        if z.name not in keep:
            z.unlink()
            removed += 1
    if removed:
        print(f"已删旧版 zip {removed} 个，releases/ 只留最新 {len(keep)} 个")


def main():
    entries = build_entries()
    if "--publish-releases" in sys.argv:
        publish_releases(entries)
    prune_old_zips(entries)
    for e in entries:
        e.pop("_tag")
        e.pop("_zpath")
    index = {"schema_version": 1, "plugins": entries}
    out = ROOT / "plugins.json"
    out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    for e in entries:
        print(e["id"], e["version"], e["size"], e["sha256"][:12])
    print(f"plugins.json 已生成：{len(entries)} 个插件")


if __name__ == "__main__":
    main()
