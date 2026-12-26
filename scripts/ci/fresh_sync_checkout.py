#!/usr/bin/env python3
"""Create and verify the owned initial Chromium/depot_tools checkout."""
import hashlib, json, os, stat, subprocess, sys
from pathlib import Path
import importlib.util
spec=importlib.util.spec_from_file_location("fresh_gclient_sync",Path(__file__).resolve().with_name("fresh_gclient_sync.py"))
sync=importlib.util.module_from_spec(spec);spec.loader.exec_module(sync)
PIN,DEPOT,RULES=sync.PIN,sync.DEPOT,sync.RULES
verify_depot,verify_parent=sync.verify_depot,sync.verify_parent

ROOT=Path("/srv/chromium-ci/chromium-build")
OWNER=".antimony-fresh-checkout.json"
SYNC=".antimony-fresh-gclient.json"
URLS={"src":("https://chromium.googlesource.com/chromium/src.git",PIN),
      "depot_tools":("https://chromium.googlesource.com/chromium/tools/depot_tools.git",DEPOT)}
CONFIG=(
    'solutions = [\n'
    '  {\n'
    '    "name": "src",\n'
    '    "url": "https://chromium.googlesource.com/chromium/src.git",\n'
    '    "managed": False,\n'
    '    "custom_deps": {},\n'
    '    "custom_vars": {},\n'
    '  },\n'
    ']\n'
    'target_cpu = ["arm64", "x64"]\n'
).encode()
def health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip()!=boot
        or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip()!="0"):
        raise ValueError("Host/filesystem state changed")
def own(p,dev):
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or p.resolve()!=p:
        raise ValueError("Unexpected owned directory "+str(p))
    return st
def read(p,dev,limit=16*1024**2):
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink!=1 or p.resolve()!=p or st.st_size>limit:
        raise ValueError("Unexpected input "+str(p))
    raw=p.read_bytes()
    if len(raw)!=st.st_size:raise ValueError("Unexpected input size")
    return raw
def canonical(r):return (json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode()
def sha(raw):return hashlib.sha256(raw).hexdigest()
def put(p,raw,dev,allow_create=True):
    if os.path.lexists(p):
        if read(p,dev)!=raw:raise ValueError("Different existing input preserved: "+str(p))
    elif allow_create:
        with p.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    else:raise ValueError("Owned input absent "+str(p))
def owner(root,dev):
    st=own(root,dev)
    return {"schema":1,"root_device":dev,"root_inode":st.st_ino,
            "sources":URLS,"gclient_sha256":sha(CONFIG)}
def git(p,*args,check=True):
    return subprocess.run(["git","-C",str(p),*args],check=check,text=True,capture_output=True,timeout=30)
def checkout(root,boot):
    dev=root.stat().st_dev;plan=canonical(owner(root,dev));p=root/OWNER
    if not os.path.lexists(p):
        if any(os.path.lexists(root/n) for n in (*URLS,".gclient",".gclient_entries",SYNC)):
            raise ValueError("Existing unowned checkout/config preserved; use explicit legacy/repair lane")
        put(p,plan,dev)
    else:put(p,plan,dev,False)
    for name,(url,pin) in URLS.items():
        dest=root/name
        if not os.path.lexists(dest):dest.mkdir(mode=0o755)
        own(dest,dev)
        if not os.path.lexists(dest/".git"):
            if any(dest.iterdir()):raise ValueError("Existing unowned source preserved")
            subprocess.run(["git","init","-q",str(dest)],check=True,timeout=30)
            git(dest,"remote","add","origin",url)
        own(dest/".git",dev)
        if git(dest,"remote","get-url","origin").stdout.strip()!=url:
            raise ValueError("Source remote differs: "+name)
        head=git(dest,"rev-parse","-q","--verify","HEAD",check=False)
        if head.returncode==0:
            if head.stdout.strip()!=pin:raise ValueError("Different existing source HEAD preserved: "+name)
        else:
            health(boot)
            subprocess.run(["nice","-n","19","ionice","-c3","git","-C",str(dest),"-c","gc.auto=0",
                            "fetch","--depth=2","--no-tags","origin",pin],check=True,timeout=15000)
            if git(dest,"rev-parse","FETCH_HEAD").stdout.strip()!=pin:raise ValueError("Fetched commit differs")
            # No force: unknown local content never gets overwritten.
            subprocess.run(["nice","-n","19","ionice","-c3","git","-C",str(dest),"checkout","--detach","-q",pin],check=True,timeout=2400)
        health(boot)
    put(root/".gclient",CONFIG,dev)
    verify_checkout(root,boot)
    print("stage=fresh-checkout-verified",flush=True)
def verify_checkout(root,boot):
    dev=root.stat().st_dev;put(root/OWNER,canonical(owner(root,dev)),dev,False)
    put(root/".gclient",CONFIG,dev,False)
    for name,(url,pin) in URLS.items():
        p=root/name;own(p,dev);own(p/".git",dev)
        if git(p,"remote","get-url","origin").stdout.strip()!=url or git(p,"rev-parse","HEAD").stdout.strip()!=pin:
            raise ValueError("Owned checkout differs "+name)
    verify_depot(root);verify_parent(root,"src");health(boot)
def sync_record(root,boot,observed):
    verify_checkout(root,boot);dev=root.stat().st_dev
    expected={parent:{n:{"type":kind,"stage":stage} for n,(kind,stage) in rows.items()} for parent,rows in RULES.items()}
    if observed!=expected:raise ValueError("Deferred dependency manifest differs")
    for parent in RULES:verify_parent(root,parent)
    entries=read(root/".gclient_entries",dev)
    args=read(root/"src/build/config/gclient_args.gni",dev,8192)
    if not entries or not args.startswith(b"# Generated from 'DEPS'"):raise ValueError("Generated gclient evidence absent")
    return {"schema":1,"checkout_sha256":sha(read(root/OWNER,dev)),"deferred":expected,
            "gclient_entries_sha256":sha(entries),"gclient_args_sha256":sha(args)}
def verify_sync(root,boot):
    dev=root.stat().st_dev;p=root/SYNC;prior=json.loads(read(p,dev))
    if canonical(sync_record(root,boot,prior["deferred"]))!=read(p,dev):
        raise ValueError("Owned dependency receipt differs")
    return prior
def main():
    mode,root,boot=sys.argv[1:4];root=Path(root)
    if root!=ROOT or root.resolve()!=root:raise ValueError("Unexpected checkout root")
    health(boot)
    if mode=="checkout":checkout(root,boot)
    elif mode=="verify-checkout":verify_checkout(root,boot)
    elif mode=="verify-sync":verify_sync(root,boot)
    elif mode=="seal-sync":
        observed=json.loads(Path(sys.argv[4]).read_text())
        record=sync_record(root,boot,observed);put(root/SYNC,canonical(record),root.stat().st_dev)
        print("stage=fresh-gclient-sync-receipt-verified sha256="+sha(canonical(record)),flush=True)
    else:raise ValueError("Unknown checkout operation")
if __name__=="__main__":main()
