import hashlib, json, os, pathlib, re, subprocess, sys, tempfile, urllib.error, urllib.parse, urllib.request
repo, tag, target, root = sys.argv[1:]
assert (repo,target,root)==("yubi-OS/chromium-provenance","6e1f883f424d506de6433b425ab034bb762296d8","/srv/chromium-ci/chromium-build")
assert re.fullmatch(r"antimony-v159\.0\.8154\.112-r[1-9][0-9]*",tag)
assert os.environ.get("RUNNER_NAME")=="ubuntu" and os.uname().machine=="aarch64"
assert os.environ.get("GITHUB_REPOSITORY") == repo
assert subprocess.check_output(["findmnt","-n","-o","SOURCE,FSTYPE,UUID","-T",root],text=True).strip()=="/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd"
boot=pathlib.Path("/proc/sys/kernel/random/boot_id").read_text()
def health():
    assert pathlib.Path("/proc/sys/kernel/random/boot_id").read_text()==boot
    assert pathlib.Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip()=="0"
health()
base="https://api.github.com/repos/"+repo
headers={"Authorization":"Bearer "+os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2026-03-10","User-Agent":"antimony-draft-release"}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
opener=urllib.request.build_opener(NoRedirect())
def request(url,method="GET",data=None,extra=None):
    u=urllib.parse.urlsplit(url)
    assert u.scheme=="https" and u.netloc in {"api.github.com","uploads.github.com"} and u.path.startswith("/repos/"+repo+"/")
    req=urllib.request.Request(url,data=data,headers={**headers,**(extra or {})},method=method)
    try:
        with opener.open(req,timeout=180) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        raise SystemExit(f"GitHub {method} {u.path}: HTTP {err.code}") from None
def pages(path):
    for page in range(1,101):
        batch=request(base+path+f"?per_page=100&page={page}")
        assert isinstance(batch,list)
        yield from batch
        if len(batch)<100:
            return
    raise SystemExit("Pagination bound reached; refusing to create a draft")
def check_identity(r):
    assert r["tag_name"]==tag and r["draft"] is True and r["prerelease"] is True and r["target_commitish"]==target
# Never overwrite any existing draft, release or tag.
assert all(r["tag_name"]!=tag for r in pages("/releases")), "Release already exists"
assert all(r["name"]!=tag for r in pages("/tags")), "Tag already exists"
print("stage=no-existing-release-or-tag",flush=True)
# Validate current package receipts; never depend on historical 159 file hashes.
helper=pathlib.Path(__file__).resolve().with_name("antimony_release_receipts.py")
raw=subprocess.check_output([sys.executable,"-I","-B",str(helper),root,"release"],text=True,timeout=900)
records=json.loads(raw)
assert len(records)==6
with tempfile.TemporaryDirectory(prefix="antimony-release-") as td:
    work=pathlib.Path(td)
    manifest=work/"SHA256SUMS"
    manifest.write_text("".join(records[n]["sha256"]+"  "+n+"\n" for n in sorted(records)))
    files=[pathlib.Path(records[n]["path"]) for n in sorted(records)]+[manifest]
    expected={n:(r["bytes"],"sha256:"+r["sha256"]) for n,r in records.items()}
    expected["SHA256SUMS"]=(manifest.stat().st_size,"sha256:"+hashlib.sha256(manifest.read_bytes()).hexdigest())
    notes=("### yubi-OS/Antimony\n\nA Chromium-based browser that says no thanks to AI-generated content.\n\n"
           "Antimony **159.0.8154.112** — Linux ARM64 and AMD64 (AppImage, DEB and RPM).\n\n"
           "## SHA256\n\n```\n"+manifest.read_text()+"```\n\n"
           "Verify all assets with the attached SHA256SUMS. Package architecture, stripped browser binaries and AppImage structures were checked against the guarded build receipts. Installed browser launch is not asserted.\n\n"
           "AppImages require unprivileged user namespaces; on Ubuntu 24.04 and later see the [AppArmor profile instructions](https://github.com/yubi-OS/chromium-provenance/blob/6e1f883f424d506de6433b425ab034bb762296d8/packaging/appimage/README.md).\n\n"
           "Source: [Chromium 159.0.8154.112](https://chromium.googlesource.com/chromium/src/+/320e043c27115e490236803d38a3bac84239eff5).\n\n"
           "*an 0mniteck.com production*\n\n[@0mniteck](https://github.com/0mniteck) [@foil-copy-overrate](https://github.com/foil-copy-overrate) [@corning-croak-cable](https://github.com/corning-croak-cable)\n\nspecial thanks to Michael V., and David S.\n\n"
           "**Full Changelog**: [156.0.8078.47-r1 to 159](https://github.com/yubi-OS/chromium-provenance/compare/antimony-v156.0.8078.47-r1...6e1f883f424d506de6433b425ab034bb762296d8)\n")
    title=os.environ.get("RELEASE_TITLE") or tag
    assert len(title)<=200 and title.strip() and not any(ord(c)<32 for c in title)
    body=json.dumps({"tag_name":tag,"target_commitish":target,"draft":True,"prerelease":True,"name":title,"body":notes}).encode()
    health()
    r=request(base+"/releases","POST",body,{"Content-Type":"application/json"})
    check_identity(r)
    rid=r["id"]
    assert isinstance(rid,int) and rid>0
    endpoint="https://uploads.github.com/repos/"+repo+f"/releases/{rid}/assets"
    assert r["upload_url"].split("{",1)[0].lower()==endpoint.lower()
    print("stage=draft-created",rid,r["html_url"],flush=True)
    for f in files:
        # Recheck draft and exact target before each upload. No deletion, publication or other mutation.
        health()
        check_identity(request(base+f"/releases/{rid}"))
        size,digest=expected[f.name]
        with f.open("rb") as stream:
            a=request(endpoint+"?"+urllib.parse.urlencode({"name":f.name}),"POST",stream,{"Content-Type":"application/octet-stream","Content-Length":str(size)})
        assert a["name"]==f.name and a["state"]=="uploaded" and a["size"]==size and a.get("digest")==digest,f.name
        print("uploaded and verified",f.name,size,digest,flush=True)
    r=request(base+f"/releases/{rid}")
    check_identity(r)
    assets=list(pages(f"/releases/{rid}/assets"))
    assert len(assets)==len(expected) and {a["name"] for a in assets}==set(expected)
    for a in assets:
        size,digest=expected[a["name"]]
        assert a["state"]=="uploaded" and a["size"]==size and a.get("digest")==digest,a["name"]
        print("verified release asset",a["name"],size,digest)
    health()
    print("stage=draft-release-verified",r["html_url"],"draft=true prerelease=true",flush=True)
