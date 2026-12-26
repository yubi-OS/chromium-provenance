#!/usr/bin/env python3
"""Fresh native LLVM plan and installed receipt. Never adopt a legacy or unowned installation."""
import hashlib, importlib.util, json, os, re, stat, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path("/srv/chromium-ci/chromium-build/src")
NATIVE="aarch64-unknown-linux-gnu"
PIN="c3223914b50811fb3be915840f06456acb83d096"
FRESH_BLOB="6aaf33a51fb9e747c481035a4a70feb16dd3864c"
FRESH_PATCH="7df523ae2633ab01f88175a06291c62fc15693cdb1198be4d3e810030691b154"
SYSROOT="308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f"
XML2="98bfa7a9a5e2a75638422050740448ee9f02bf4dc2075c9822d7747d5ff9e617"
TOOLS=("llvm-config","clang","clang++","llvm-ar","ld.lld","llvm-nm","llvm-ranlib","llvm-objcopy","llvm-strip","FileCheck")
HERE=Path(__file__).resolve().parent
def load(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+".py"))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
# Pure archive/link/path validators from the prior work; never call its repair main.
legacy=load("resume_native_a2_arm64")
xml=load("repair_native_rust_xml2_link")
def need(cond,msg):
    if not cond:raise ValueError(msg)
def canonical(d):return (json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode()
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def sha(data):return hashlib.sha256(data).hexdigest()
def file(p,dev,limit=16*1024**2):return legacy.read(p,dev,limit)
def jread(p,dev):return json.loads(file(p,dev))
def put(p,data,dev):legacy.put(p,data,dev)
def host_tool(p):
    dest=p.resolve(strict=True)
    need(dest.is_relative_to("/usr") and dest.is_file() and os.access(dest,os.X_OK),"Unexpected host executable")
    with dest.open("rb") as f:h=f.read(20)
    need(h[:6]==b"\x7fELF\x02\x01" and int.from_bytes(h[18:20],"little")==183,"Host tool is not ARM64")
    return {"path":str(dest),"sha256":digest(dest)}
def check_source(src,repo,boot):
    need(src==ROOT and src.resolve()==src,"Unexpected source root")
    medium=subprocess.check_output(["findmnt","-n","-o","SOURCE,FSTYPE,UUID","-T",str(src)],text=True).strip()
    need(medium=="/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd","Unexpected source medium")
    legacy.health(boot);dev=src.stat().st_dev
    need(subprocess.check_output(['git','-C',str(src),'rev-parse','HEAD'],text=True,timeout=10).strip()=='320e043c27115e490236803d38a3bac84239eff5','Chromium source pin differs')
    overlay=src.parent/".antimony-source-overlay-43.json"
    record=jread(overlay,dev)
    need(record.get("schema")==1 and record.get("pin")=="320e043c27115e490236803d38a3bac84239eff5"
         and record.get("overlay")=="4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1"
         and record.get("path")==str(src) and record.get("device")==dev and record.get("inode")==src.stat().st_ino,"Fresh source receipt differs")
    native=src/"third_party/llvm"
    sr=src.parent/".antimony-native-source-receipts/llvm-native-source.json"
    nr=jread(sr,dev);legacy.realdir(native,dev)
    need(nr.get("profile")=="llvm-native-source" and nr.get("pin")==PIN and nr.get("path")=="third_party/llvm"
         and nr.get("device")==dev and nr.get("inode")==native.stat().st_ino
         and subprocess.check_output(["git","-C",str(native),"rev-parse","HEAD"],text=True,timeout=10).strip()==PIN,"Native LLVM source receipt differs")
    need(subprocess.check_output(["git","-C",str(native),"rev-parse","HEAD^{tree}"],text=True,timeout=10).strip()==nr.get("tree"),"Native LLVM tree differs")
    arch=src/"third_party/llvm-build-tools/libxml2-v2.9.12/.antimony-archive-receipt.json"
    a=jread(arch,dev)
    need((a.get("profile"),a.get("sha256"),a.get("files"))==("libxml2",XML2,4666),"libxml2 input differs")
    stamp=src/"third_party/llvm-build-tools/debian_bullseye_arm64_sysroot/stamp"
    need(file(stamp,dev).decode().strip()==SYSROOT,"Native sysroot stamp differs")
    sysr=src.parent/".antimony-fresh-llvm-sysroot.json";sr2=jread(sysr,dev);sysdir=stamp.parent
    legacy.realdir(sysdir,dev)
    need(sr2=={"archive":SYSROOT,"path":str(sysdir),"device":dev,"inode":sysdir.stat().st_ino},"Fresh native sysroot receipt differs")
    need(sha(file(repo/"scripts/ci/native-a2-fresh.patch",(repo/"scripts/ci/native-a2-fresh.patch").stat().st_dev))==FRESH_PATCH,"Fresh derivative patch differs")
    return {"schema":1,"source_pin":PIN,"overlay_receipt_sha256":sha(file(overlay,dev)),
            "native_source_receipt_sha256":sha(file(sr,dev)),"xml2_archive_receipt_sha256":sha(file(arch,dev)),
            "sysroot_stamp_sha256":sha(file(stamp,dev)),"sysroot_receipt_sha256":sha(file(sysr,dev)),"derivative_blob":FRESH_BLOB,
            "host_tools":{name:host_tool(Path("/usr/bin")/name) for name in ("clang","clang++","cmake","ninja","ld.lld")}}
def plan(src,repo,boot,create):
    data=check_source(src,repo,boot);inter=src/"third_party/rust-toolchain-intermediate";dev=src.stat().st_dev
    legacy.realdir(inter,dev)
    path=inter/".antimony-a2-fresh-plan.json";raw=canonical(data)
    if create:put(path,raw,dev)
    else:need(file(path,dev)==raw,"Fresh LLVM plan differs")
    return sha(raw)
def tool_rows(dest):
    result={}
    for name in TOOLS:
        p=dest/"bin"/name;q=p.resolve(strict=True);s=q.lstat()
        need(q.is_relative_to(dest) and stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_dev==dest.stat().st_dev
             and os.access(q,os.X_OK),"Unexpected installed LLVM tool "+name)
        with q.open("rb") as f:h=f.read(20)
        need(h[:6]==b"\x7fELF\x02\x01" and int.from_bytes(h[18:20],"little")==183,"Installed LLVM tool has wrong architecture "+name)
        result[name]={"path":q.relative_to(dest).as_posix(),"sha256":digest(q)}
    return result
def build_state(src,repo,boot,require_link,binary_rows=None):
    inter=src/"third_party/rust-toolchain-intermediate";dest=inter/"llvm-host-install";b=inter/"llvm-host-build";dev=src.stat().st_dev
    owner=plan(src,repo,boot,False);legacy.realdir(dest,dev);legacy.realdir(b,dev)
    need(jread(b/".antimony-a2-owner.json",dev)=={"plan":owner,"lane":"llvm","path":str(b),"source":str(src/"third_party/llvm/llvm"),"prefix":str(dest)},"Fresh LLVM build owner differs")
    need(jread(dest/".antimony-a2-owner.json",dev)=={"plan":owner,"dest":str(dest)},"Fresh LLVM install owner differs")
    cache=file(b/"CMakeCache.txt",dev)
    need(legacy.classify(legacy.cache_values(cache),src,inter)=="native","Fresh LLVM config is not native-only runtime")
    xmlsrc=src/"third_party/llvm-build-tools/libxml2-v2.9.12";xb=xmlsrc/"build";xinst=xb/"install";archive=xinst/"lib/libxml2.a"
    for q in (xmlsrc,xb,xinst,xinst/"lib",dest/"lib"):legacy.realdir(q,dev)
    need(jread(xb/".antimony-a2-owner.json",dev)=={"plan":owner,"lane":"libxml2","path":str(xb),"source":str(xmlsrc),"prefix":str(xinst)},"Fresh libxml2 build owner differs")
    need(jread(xinst/".antimony-a2-owner.json",dev)=={"plan":owner,"dest":str(xinst)},"Fresh libxml2 install owner differs")
    xc=legacy.cache_values(file(xb/"CMakeCache.txt",dev))
    need(xc.get("BUILD_SHARED_LIBS")=="OFF" and xc.get("CMAKE_POSITION_INDEPENDENT_CODE")=="ON"
         and xc.get("CMAKE_HOME_DIRECTORY")==str(xmlsrc) and xc.get("CMAKE_INSTALL_PREFIX")==str(xinst),"Fresh libxml2 PIC configuration differs")
    v=legacy.cache_values(cache)
    need(v.get("LIBXML2_LIBRARY")==str(archive) and v.get("LLVM_ENABLE_LIBXML2")=="FORCE_ON","LLVM link inputs differ")
    count=xml.archive_count(archive,dev);h=xml.digest(archive,dev)
    target=dest/"lib/libxml2.a"
    if require_link:need(xml.digest(target,dev)==h,"Published libxml2 archive differs")
    return {"schema":1,"plan":owner,"dest":str(dest),"build_cache_sha256":sha(cache),"native_builtins":legacy.verify_native_builtins(dest),
            "all_llvm_backends":legacy.TARGETS,"libxml2":{"source":str(archive),"target":str(target),"sha256":h,"objects":count},
            "binaries":tool_rows(dest) if binary_rows is None else binary_rows}
def install_receipt(src,repo,boot):
    state=build_state(src,repo,boot,False)
    dev=src.stat().st_dev;dest=Path(state["dest"]);xmlr=state["libxml2"]
    archive=Path(xmlr["source"]);target=Path(xmlr["target"])
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="antimony-fresh-xml2-") as td:
        td=Path(td)
        xml.probe(dest/"bin/clang",archive,td/"before.so")
        legacy.health(boot)
        xml.place(archive,target,xmlr["sha256"],dev,boot)
        xml.probe(dest/"bin/clang",target,td/"after.so",search=True)
        state["libxml2"]["shared_link_verified"]=True
    legacy.health(boot)
    put(dest/".antimony-a2-fresh.json",canonical(state),dev)
    print("stage=fresh-native-llvm-verified plan="+state["plan"],flush=True)
def verify(dest):
    src=ROOT;repo=HERE.parents[1];boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    need(dest==src/"third_party/rust-toolchain-intermediate/llvm-host-install","Unexpected LLVM path")
    stored=jread(dest/".antimony-a2-fresh.json",dest.stat().st_dev)
    rows=tool_rows(dest)
    need(rows==stored.get("binaries"),"Fresh LLVM binaries differ before execution")
    actual=build_state(src,repo,boot,True,rows);actual["libxml2"]["shared_link_verified"]=True
    need(stored==actual,"Fresh LLVM output receipt differs")
    legacy.health(boot)
    return actual
if __name__=="__main__":
    cmd,src,repo,boot=sys.argv[1:];src=Path(src);repo=Path(repo)
    if cmd=="plan":print(plan(src,repo,boot,True))
    elif cmd=="seal":install_receipt(src,repo,boot)
    elif cmd=="verify":print(verify(src/"third_party/rust-toolchain-intermediate/llvm-host-install")["plan"])
    else:raise ValueError("Unknown fresh LLVM command")
