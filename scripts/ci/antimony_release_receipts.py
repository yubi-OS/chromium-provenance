#!/usr/bin/env python3
"""Read and verify the two guarded release package receipts for Antimony 159."""
import hashlib, json, os, re, stat, sys
from pathlib import Path

VERSION = "159.0.8154.112"
ROOT = Path("/srv/chromium-ci/chromium-build")
ARCH = {"arm64": ("aarch64", 183, 936456, "00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444"),
        "amd64": ("x86_64", 62, 944632, "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d")}
def require(cond, message):
    if not cond:
        raise ValueError(message)
def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()
def good_hash(value):
    return isinstance(value,str) and re.fullmatch("[0-9a-f]{64}",value)
def regular(p, dev):
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode) and p.resolve()==p and s.st_uid==os.getuid()
            and s.st_dev==dev and s.st_nlink==1, "Unexpected file: "+str(p))
    return s
def directory(p, dev):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and p.resolve()==p and s.st_uid==os.getuid()
            and s.st_dev==dev, "Unexpected directory: "+str(p))
def read(p, dev):
    s=regular(p,dev)
    require(0<s.st_size<1024*1024, "Unexpected receipt size: "+str(p))
    return json.loads(p.read_text())
def records(root, arch, verify_hashes=False):
    apparch, machine, offset, runtime = ARCH[arch]
    out=root/"src/out"/(arch+"-release")
    dev=root.stat().st_dev
    for p in (root/"src",root/"src/out",out): directory(p,dev)
    receipt=read(out/f".antimony-{arch}-packages-verified.json",dev)
    owner=out/f".antimony-{arch}-release-owner.json"
    gn=out/f".antimony-{arch}-gn-verified.json"
    plan=read(owner,dev); proof=read(gn,dev)
    require(plan.get("version")==VERSION and receipt.get("version")==VERSION
            and plan.get("target")==("chrome-release" if arch=="arm64" else "amd64-release"),
            "Version/architecture does not match verified release plan")
    require(receipt.get("plan_sha256")==digest(owner) and receipt.get("gn_receipt_sha256")==digest(gn)
            and proof.get("plan_sha256")==receipt["plan_sha256"],"Package receipt is not bound to owner and GN receipts")
    deb=f"antimony-stable_{VERSION}-1_{arch}.deb"
    rpm=f"antimony-stable-{VERSION}-1.{apparch}.rpm"
    require(set(receipt["packages"])=={deb,rpm},"Unexpected package names")
    expected_metadata={deb:{"Package":"antimony-stable","Version":VERSION+"-1","Architecture":arch},
                       rpm:{"name":"antimony-stable","version":VERSION,"release":"1","arch":apparch}}
    results={}
    for name in (deb,rpm):
        r=receipt["packages"][name]; p=out/name;s=regular(p,dev)
        require(0<s.st_size<=1024**3 and type(r["bytes"]) is int and r["bytes"]==s.st_size
                and good_hash(r["sha256"]) and good_hash(r["inner_chrome_sha256"])
                and r["metadata"]==expected_metadata[name],"Invalid package verification receipt: "+name)
        if verify_hashes:
            require(digest(p)==r["sha256"],"Package digest mismatch: "+name)
        results[name]={"path":str(p),"bytes":s.st_size,"sha256":r["sha256"],"inner":r["inner_chrome_sha256"]}
    require(results[deb]["inner"]==results[rpm]["inner"],"DEB/RPM stripped binaries differ")
    return results, deb

def appimage(root,arch,packages,deb,verify_hash=True):
    apparch,machine,offset,runtime=ARCH[arch]
    name=f"Antimony-{VERSION}-{apparch}.AppImage"
    out=root/"src/out"/(arch+"-release");dev=root.stat().st_dev
    p=out/name;r=read(out/(name+".receipt.json"),dev);s=regular(p,dev)
    require(r["name"]==name and 0<s.st_size<=1024**3 and s.st_size==r["bytes"] and good_hash(r["sha256"])
            and r["deb_sha256"]==packages[deb]["sha256"] and r["browser_sha256"]==packages[deb]["inner"]
            and r["runtime_sha256"]==runtime and r["elf_machine"]==machine
            and r["structural_verification"] is True and r["browser_launch_tested"] is False,
            "AppImage receipt differs from verified native packages: "+name)
    with p.open("rb") as f:
        h=f.read(20);f.seek(offset)
        require(h[:6]==b"\x7fELF\x02\x01" and h[8:11]==b"AI\x02"
                and int.from_bytes(h[18:20],"little")==machine and f.read(4)==b"hsqs","AppImage outer/runtime layout differs")
    if verify_hash:
        require(digest(p)==r["sha256"],"AppImage digest mismatch: "+name)
    return name,{"path":str(p),"bytes":s.st_size,"sha256":r["sha256"]}

def main():
    require(len(sys.argv) in (3,4),"Usage: antimony_receipts.py ROOT deb ARCH | ROOT existing-appimage ARCH | ROOT release")
    root=Path(sys.argv[1]);require(root==ROOT and root.resolve()==root,"Wrong build root")
    mode=sys.argv[2]
    if mode in ("deb","existing-appimage"):
        arch=sys.argv[3];p,deb=records(root,arch)
        if mode=="deb":
            r=p[deb];print(r["bytes"],r["sha256"],r["inner"])
        else:
            require(digest(Path(p[deb]["path"]))==p[deb]["sha256"],"Source DEB digest differs")
            n,r=appimage(root,arch,p,deb)
            print("stage=existing-appimage-verified",n,r["bytes"],r["sha256"])
    elif mode=="release":
        all_records={}
        for arch in ARCH:
            p,deb=records(root,arch,verify_hashes=True)
            all_records.update(p)
            n,r=appimage(root,arch,p,deb);all_records[n]=r
        print(json.dumps(all_records,sort_keys=True))
    else: raise ValueError("Unknown receipt operation")
if __name__=="__main__":
    main()
