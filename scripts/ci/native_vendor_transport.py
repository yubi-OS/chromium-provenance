#!/usr/bin/env python3
"""Resolve one same-run vendor artifact transport receipt using read-only GitHub metadata."""
import json, os, re, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path
REPO="yubi-OS/chromium-provenance"
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def get(path):
    req=urllib.request.Request("https://api.github.com/repos/"+REPO+path,headers={
        "Authorization":"Bearer "+os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json",
        "X-GitHub-Api-Version":"2026-03-10","User-Agent":"chromium-native-vendor-receipt"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as r:return json.load(r)
    except urllib.error.HTTPError as e:raise SystemExit(f"GitHub metadata HTTP {e.code}") from None
def main(profile,out):
    if profile!="git" and (not re.fullmatch(r"\d{1,2}",profile) or not 0<=int(profile)<26 or str(int(profile))!=profile):
        raise ValueError("Unexpected vendor profile")
    name="chromium-159-native-git-vendor" if profile=="git" else f"chromium-159-native-registry-vendor-{profile}"
    assert os.environ["GITHUB_REPOSITORY"]==REPO
    rid=int(os.environ["GITHUB_RUN_ID"]);head=os.environ["GITHUB_SHA"];assert rid>0 and re.fullmatch("[a-f0-9]{40}",head)
    run=get(f"/actions/runs/{rid}")
    assert run["id"]==rid and run["head_sha"]==head and run["head_branch"]=="main"
    assert run["path"].split("@",1)[0]==".github/workflows/chromium-guarded-arm64-release.yml"
    data=get(f"/actions/runs/{rid}/artifacts?"+urllib.parse.urlencode({"name":name,"per_page":100}))
    rows=data["artifacts"]
    assert data["total_count"]==1 and len(rows)==1
    a=rows[0];assert a["name"]==name and a["expired"] is False and a["size_in_bytes"]>0
    assert re.fullmatch("sha256:[a-f0-9]{64}",a["digest"])
    receipt={"run_id":rid,"head_sha":head,"name":name,"artifact_id":a["id"],"artifact_bytes":a["size_in_bytes"],"artifact_sha256":a["digest"][7:]}
    with out.open("x") as w:json.dump(receipt,w,sort_keys=True)
    print("stage=current-run-artifact-verified",name,a["id"],a["digest"],flush=True)
if __name__=="__main__":main(sys.argv[1],Path(sys.argv[2]))
