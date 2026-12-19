import json, subprocess, zipfile, pathlib
PLUGINS=["ttd-chase-desk","ttd-wheel","ttd-share-gate","strm-incremental-sync"]
out=pathlib.Path("releases"); out.mkdir(exist_ok=True)
for pid in PLUGINS:
    d=pathlib.Path(pid); meta=json.loads((d/"plugin.json").read_text())
    zname=out/f"{pid}-v{meta['version']}.zip"
    files=["plugin.json","plugin.py","README.md"]+sorted(f.name for f in d.glob("*.js"))
    with zipfile.ZipFile(zname,"w",zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if (d/f).exists(): z.write(d/f,f)
    print(zname, zname.stat().st_size, files)
subprocess.run(["git","config","user.name","github-actions[bot]"],check=True)
subprocess.run(["git","config","user.email","41898282+github-actions[bot]@users.noreply.github.com"],check=True)
subprocess.run(["git","add","releases"],check=True)
if subprocess.run(["git","diff","--cached","--quiet"]).returncode:
    subprocess.run(["git","commit","-m","打包4个插件zip到releases（含侧栏js）"],check=True)
    subprocess.run(["git","push"],check=True)
print("ok")
