import json, subprocess, zipfile, pathlib
# ttd-chase-desk 源码不内置栖影应用凭证（占位符），完整包只在 tgto 群分发，Actions 不打包它。
# ttd-hdhaven 源码同样占位，完整包 zip 手动传 releases/，Actions 不打包，避免占位包覆盖完整包。
PLUGINS=["ttd-wheel","ttd-share-gate","strm-incremental-sync"]
out=pathlib.Path("releases"); out.mkdir(exist_ok=True)
for pid in PLUGINS:
    d=pathlib.Path(pid); meta=json.loads((d/"plugin.json").read_text())
    zname=out/f"{pid}-v{meta['version']}.zip"
    page=[f for f in ["page.html","page.css","page.js"] if (d/f).exists()]
    files=["plugin.json","plugin.py","README.md"]+(page or sorted(f.name for f in d.glob("*.js")))
    with zipfile.ZipFile(zname,"w",zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if (d/f).exists(): z.write(d/f,f)
    print(zname, zname.stat().st_size, files)
subprocess.run(["git","config","user.name","github-actions[bot]"],check=True)
subprocess.run(["git","config","user.email","41898282+github-actions[bot]@users.noreply.github.com"],check=True)
subprocess.run(["git","add","releases"],check=True)
if subprocess.run(["git","diff","--cached","--quiet"]).returncode:
    subprocess.run(["git","commit","-m","打包插件zip到releases（含侧栏js）"],check=True)
    subprocess.run(["git","push"],check=True)
print("ok")
