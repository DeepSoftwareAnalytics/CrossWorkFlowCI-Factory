"""Recover an omitted public developer diff and prove its application recreates the PR repair tree."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import requests
from collect import ROOT, H, api, load, save

def recover(name):
    task=ROOT/"tasks"/name;data=load(task/"task.json")
    slug=data["repository"]["repo"];fault=data["commits"]["fault"];repair=data["commits"]["repair"]
    path=f"repos/{slug}/compare/{fault}...{repair}"
    meta=api(path)
    assert meta["status"]=="ahead" and meta["merge_base_commit"]["sha"]==fault
    assert meta["commits"][-1]["sha"]==repair
    with tempfile.TemporaryDirectory() as tmp:
        temp=Path(tmp);patch=temp/"compare.diff"
        response=requests.get("https://api.github.com/"+path,headers={"Accept":"application/vnd.github.diff"},timeout=40)
        response.raise_for_status()
        patch.write_bytes(response.content)
        raw=patch.read_bytes()
        assert raw.startswith(b"diff --git ")
        repo=H/"sources"/slug.replace("/","__")
        if not repo.exists():subprocess.run(["git","init","-q","--bare",repo],check=True)
        git=["git","-c","core.hooksPath=/dev/null","-C",str(repo)]
        subprocess.run(git+["fetch","-q","--depth=1","--no-tags","https://github.com/"+slug+".git",fault,repair],check=True)
        env=dict(os.environ,GIT_INDEX_FILE=str(temp/"index"))
        subprocess.run(git+["read-tree",fault],env=env,check=True)
        subprocess.run(git+["apply","--cached","--binary",patch],env=env,check=True)
        result=subprocess.check_output(git+["write-tree"],env=env,text=True).strip()
        tree=subprocess.check_output(git+["rev-parse",repair+"^{tree}"],text=True).strip()
        assert result==tree
        files=subprocess.check_output(git+["diff","--no-renames","--name-only",fault,repair],text=True).splitlines()
        assert sorted(files)==sorted(v["filename"] for v in meta["files"])
        dest=task/"developer-fix.patch"
        if dest.exists() and dest.read_bytes()!=raw and data["developer_patch"].get("file"):raise ValueError("different archived patch")
        new=dest.with_suffix(".patch.tmp");new.write_bytes(raw);new.replace(dest)
    url=f"https://github.com/{slug}/compare/{fault}...{repair}"
    data["developer_patch"]=dict(file=dest.name,changed_file_headers=[l[11:].decode(errors="replace") for l in raw.splitlines() if l.startswith(b"diff --git ")],
                                 changed_files=files,comparison_url=url,sha256=hashlib.sha256(raw).hexdigest())
    data["coverage"]["developer_patch"]="present"
    data["material_count"]=sum(v=="present" for v in data["coverage"].values())
    save(task/"developer-patch-verification.json",dict(fault=fault,repair=repair,comparison=url,source="GitHub compare API",
        source_patch_sha256=data["developer_patch"]["sha256"],applied_tree=result,repair_tree=tree,files=files))
    save(task/"task.json",data)
    print(name,len(files),tree,data["material_count"])
if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("name");recover(cli.parse_args().name)
