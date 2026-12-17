import json, hashlib, os, subprocess, zipfile, pathlib
PLUGINS=["ttd-chase-desk","ttd-wheel","ttd-share-gate","strm-incremental-sync"]
repo=os.environ["GITHUB_REPOSITORY"]
entries=[]
for pid in PLUGINS:
    d=pathlib.Path(pid); meta=json.loads((d/"plugin.json").read_text())
    ver=meta["version"]; tag=f"{pid}-v{ver}"; zname=f"{pid}-{ver}.zip"
    with zipfile.ZipFile(zname,"w",zipfile.ZIP_DEFLATED) as z:
        for f in ["plugin.json","plugin.py","README.md"]:
            if (d/f).exists(): z.write(d/f,f)
    data=pathlib.Path(zname).read_bytes()
    subprocess.run(["gh","release","view",tag],capture_output=True).returncode==0 or \
        subprocess.run(["gh","release","create",tag,"--title",f"{meta.get('name',pid)} v{ver}","--notes",meta.get("description","")],check=True)
    subprocess.run(["gh","release","upload",tag,zname,"--clobber"],check=True)
    entries.append({"id":pid,"name":meta.get("name",pid),"description":meta.get("description",""),
      "author":meta.get("author",""),"version":ver,"category":"实用工具",
      "homepage":f"https://github.com/{repo}",
      "download_url":f"https://github.com/{repo}/releases/download/{tag}/{zname}",
      "sha256":hashlib.sha256(data).hexdigest(),"size":len(data),
      "python_requires":">=3.10","requirements":[],"status":"active","notice":""})
pathlib.Path("plugins.json").write_text(json.dumps({"schema_version":1,"plugins":entries},ensure_ascii=False,indent=2)+"\n")
for e in entries:
    pathlib.Path(e["id"],"plugins.json").write_text(json.dumps({"schema_version":1,"plugins":[e]},ensure_ascii=False,indent=2)+"\n")
print("ok",len(entries))
