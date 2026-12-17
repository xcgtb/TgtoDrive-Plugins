import json, subprocess, zipfile, pathlib, os
PLUGINS=["ttd-chase-desk","ttd-wheel","ttd-share-gate","strm-incremental-sync"]
out=pathlib.Path("releases"); out.mkdir(exist_ok=True)
for pid in PLUGINS:
    d=pathlib.Path(pid); meta=json.loads((d/"plugin.json").read_text())
    zname=out/f"{pid}-{meta['version']}.zip"
    with zipfile.ZipFile(zname,"w",zipfile.ZIP_DEFLATED) as z:
        for f in ["plugin.json","plugin.py","README.md"]:
            if (d/f).exists(): z.write(d/f,f)
    print(zname, zname.stat().st_size)
# remove marketplace subscription files (left unstaged; workflow stages them)
for p in [pathlib.Path("plugins.json")]+[pathlib.Path(pid,"plugins.json") for pid in PLUGINS]:
    p.unlink(missing_ok=True)
subprocess.run(["git","config","user.name","github-actions[bot]"],check=True)
subprocess.run(["git","config","user.email","41898282+github-actions[bot]@users.noreply.github.com"],check=True)
subprocess.run(["git","add","releases"],check=True)
subprocess.run(["git","rm","-q","--ignore-unmatch",".github/workflows/publish-plugins.yml","scripts/publish_plugins.py"],check=True)
subprocess.run(["git","commit","-m","打包4个插件zip到releases，去掉插件市场订阅"],check=True)
subprocess.run(["git","push"],check=True)
print("ok")
