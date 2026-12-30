import hashlib, json, os, re, subprocess, sys, zipfile, pathlib, time
# ttd-chase-desk 源码不内置栖影应用凭证（占位符），完整包只在 tgto 群分发，Actions 不打包它。
# ttd-hdhaven 源码同样占位，完整包 zip 手动传 releases/，Actions 不打包，避免占位包覆盖完整包。
PLUGINS=["ttd-juying","ttd-wheel","ttd-share-gate","strm-incremental-sync","ttd-pansou"]

# 市场走 plugins.json 索引（删索引后本体缓存报错不走扫描，2026-12-30 恢复）。
# releases 只留每插件最新 1 包，旧包自动清；
# 旧包回退靠 git 历史（releases-archive-manifest.json 有清单），勿 force-push。
ALL_PLUGINS=PLUGINS+["ttd-hdhaven","ttd-chase-desk","tgto-aptv"]
def prune_releases(out):
    pat=re.compile(r"^(.+)-v(\d+(?:\.\d+)*)\.zip$")
    by={}
    for z in out.glob("*.zip"):
        m=pat.match(z.name)
        if m and m.group(1) in ALL_PLUGINS:
            by.setdefault(m.group(1),[]).append((tuple(int(x) for x in m.group(2).split(".")),z))
    for pid,items in by.items():
        items.sort()
        for _,z in items[:-1]:
            print("清旧包",z); z.unlink()
def validate(prepackage=False):
    # 只校验自动打包的插件（语法/manifest/占位符/zip），结论输出、失败即停，不打包坏包。
    # 手动完整包（栖影/追更）与 APTV 由 validate-plugins 工作流单独校验，不阻塞自动打包。
    # 打包前容忍自动插件旧 zip 与新源码不一致（同版改源码时旧 zip 待重新生成，
    # 否则校验先失败永不打包）；打包后再全量严校验。
    cmd=[sys.executable,"scripts/validate_plugins.py","--scope","auto"]
    if prepackage: cmd.append("--prepackage")
    subprocess.run(cmd,check=True)
if "--validate-only" in sys.argv:
    validate(); raise SystemExit(0)
validate(prepackage=True)
out=pathlib.Path("releases"); out.mkdir(exist_ok=True)
for pid in PLUGINS:
    d=pathlib.Path(pid); meta=json.loads((d/"plugin.json").read_text())
    zname=out/f"{pid}-v{meta['version']}.zip"
    page=[f for f in ["page.html","page.css","page.js"] if (d/f).exists()]
    files=["plugin.json","plugin.py","README.md"]+(page or sorted(f.name for f in d.glob("*.js")))+sorted(f.relative_to(d).as_posix() for f in (d/"icons").glob("*") if f.is_file())
    with zipfile.ZipFile(zname,"w",zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if (d/f).exists():
                # 固定时间戳：内容没变 zip 字节就不变，避免每次运行都产生假 diff
                info=zipfile.ZipInfo(f,date_time=(2020,1,1,0,0,0))
                info.external_attr=0o644<<16
                info.compress_type=zipfile.ZIP_DEFLATED
                z.writestr(info,(d/f).read_bytes())
    print(zname, zname.stat().st_size, "sha256="+hashlib.sha256(zname.read_bytes()).hexdigest(), files)
prune_releases(out)
validate()  # 打包后再查一遍 zip 内容与占位符，过了才提交
# 市场索引：bot 提交不会触发其它工作流，这里顺手发 Release 附件+重建
# plugins.json 一起提交。发布前先校验本地完整包和索引，附件失败不得报成功。
if "--package-only" in sys.argv:
    raise SystemExit(0)
if os.environ.get("GITHUB_ACTIONS") == "true":
    subprocess.run([sys.executable, "scripts/build_market_index.py"], check=True)
    subprocess.run([sys.executable, "scripts/validate_plugins.py"], check=True)
    subprocess.run([sys.executable, "scripts/build_market_index.py", "--publish-releases"], check=True)
def git(*args,check=True):
    return subprocess.run(["git",*args],check=check)
git("config","user.name","github-actions[bot]")
git("config","user.email","41898282+github-actions[bot]@users.noreply.github.com")
git("add","-A","releases","plugins.json")
if subprocess.run(["git","diff","--cached","--quiet"]).returncode:
    git("commit","-m","打包插件zip到releases（含侧栏js）")
    # 并发提交（手动上传 zip 等）会让 push 被拒：拉取变基后重试
    for attempt in range(5):
        if subprocess.run(["git","push"]).returncode==0:
            break
        print(f"push 被拒，第 {attempt+1} 次变基重试")
        time.sleep(5)
        git("fetch","origin","main")
        if subprocess.run(["git","rebase","origin/main"]).returncode:
            git("rebase","--abort",check=False)
            raise SystemExit("主分支发布文件已变化，停止覆盖，请基于最新 main 重新发布")
        # 新源码即使没有文本冲突，也不能用旧任务的 ZIP/索引覆盖。
        subprocess.run([sys.executable, "scripts/validate_plugins.py"],check=True)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            subprocess.run([sys.executable, "scripts/build_market_index.py"], check=True)
            git("diff","--exit-code","--quiet","--","plugins.json","releases")
    else:
        raise SystemExit("push 重试 5 次仍失败")
print("ok")
