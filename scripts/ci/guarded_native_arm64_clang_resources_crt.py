#!/usr/bin/env python3
"""Preserve the two native CRT objects from the verified A2 install; stage only missing official resources."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

BASE_BLOB="c418ae004134be89b30350479311607e06b0ec9b"
PLAN="1690ea08b4f8072e03ebe18ff85055ea7979c9189a879fcf8a94e621af6aaf5c"
BOOT="11e10278-b2e8-454b-ad75-331d7b319ac4"
CRT=("clang_rt.crtbegin.o","clang_rt.crtend.o")

def load_base():
    p=Path(__file__).resolve().with_name("guarded_native_arm64_clang_resources.py")
    raw=p.read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=BASE_BLOB:
        raise ValueError("Pinned resource wrapper differs")
    spec=importlib.util.spec_from_file_location("guarded_resource_base",p)
    base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
    return base

def elf_object(p):
    with p.open("rb") as f:h=f.read(20)
    if h[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(h[16:18],"little")!=1 or int.from_bytes(h[18:20],"little")!=183:
        raise ValueError("Not an ARM64 relocatable CRT object "+str(p))
    return h

def candidates(base,build,name):
    # Exact build-owned runtime output paths and generated CMake install file
    # references; no walk/glob of the Chromium checkout or host drive.
    trip=base.ARM
    roots=[build/"runtimes"/(lane+"-"+trip+"-bins") for lane in ("builtins","runtimes")]
    dirs=[build/"lib/clang/24/lib"/trip]
    scripts=[]
    for r in roots:
        for sub in ("lib/linux","lib/builtins","compiler-rt/lib/linux","compiler-rt/lib/builtins","lib/clang/24/lib/"+trip):
            dirs.append(r/sub)
        for sub in ("cmake_install.cmake","lib/builtins/cmake_install.cmake","compiler-rt/lib/builtins/cmake_install.cmake","compiler-rt/cmake_install.cmake"):
            scripts.append(r/sub)
    names=[name,name.replace(".o","-aarch64.o"),name.replace("clang_rt.","")]
    paths={d/n for d in dirs for n in names}
    marker=name.removeprefix("clang_rt.").removesuffix(".o")
    for script in scripts:
        if not os.path.lexists(script):continue
        base.file_hash(script,build.stat().st_dev)
        for raw in re.findall(r'"([^"\n]*'+marker+r'[^"\n]*\.o)"',script.read_text()):
            p=Path(raw)
            if p.is_absolute() and p.is_relative_to(build) and p.resolve()==p and p.name in names:paths.add(p)
    return sorted(p for p in paths if os.path.lexists(p))

def native_crt(base,dest,official,rel,dev,boot):
    llvm=dest.parents[2];inter=llvm.parent;build=inter/"llvm-host-build"
    src=inter.parent.parent
    base.owned_dir(build,dev)
    owned=build/".antimony-a2-owner.json";base.file_hash(owned,dev)
    if json.loads(owned.read_text())!={"plan":PLAN,"lane":"llvm","path":str(build),"source":str(src/"third_party/llvm/llvm"),"prefix":str(llvm)}:
        raise ValueError("Native LLVM build owner differs")
    target=dest/rel
    actual=base.file_hash(target,dev);official_sha=base.file_hash(official,official.stat().st_dev)
    elf_object(target);elf_object(official)
    paths=candidates(base,build,target.name)
    matching=[]
    for p in paths:
        if p.resolve()!=p or not p.is_relative_to(build):raise ValueError("Unexpected CRT build artifact")
        if base.file_hash(p,dev)==actual:
            elf_object(p);matching.append(str(p.relative_to(build)))
    if not matching:
        print("stage=native-crt-candidate-mismatch name="+target.name+" paths="+json.dumps([str(p.relative_to(build)) for p in paths]),flush=True)
        raise ValueError("Existing native CRT object cannot be matched to owned build output")
    def exports(p):
        output=subprocess.check_output([str(llvm/"bin/llvm-nm"),"--defined-only","--extern-only","--format=posix",str(p)],text=True,timeout=20)
        return sorted(x.split()[0] for x in output.splitlines() if x.split())
    if exports(target)!=exports(official):raise ValueError("Native and official CRT exported symbols differ")
    base.health(boot)
    print("stage=native-crt-preserved name="+target.name+" sha256="+actual+" matching_build="+matching[0],flush=True)
    return {"sha256":actual,"official_sha256":official_sha,"build_outputs":matching}

def install(base,unpacked,dest,boot,builtin_sha):
    dev=dest.stat().st_dev;base.owned_dir(dest,dev)
    builtin=dest/base.NATIVE_BUILTINS
    if base.file_hash(builtin,dev)!=builtin_sha:raise ValueError("Native builtins changed")
    selected=[];native={}
    for root in (unpacked/"share",unpacked/"lib"/base.ARM):
        for source in sorted(root.rglob("*")):
            if source.is_dir() and not source.is_symlink():continue
            rel=source.relative_to(unpacked).as_posix()
            if rel==base.NATIVE_BUILTINS:continue
            expected=base.file_hash(source,unpacked.stat().st_dev);target=dest/rel
            for parent in target.parents:
                if parent==dest or parent.is_relative_to(dest):
                    if os.path.lexists(parent):base.owned_dir(parent,dev)
            if rel in {f"lib/{base.ARM}/{n}" for n in CRT}:
                if not os.path.lexists(target):raise ValueError("Logged native CRT is missing; preserve state")
                native[rel]=native_crt(base,dest,source,rel,dev,boot)
                expected=native[rel]["sha256"]
            elif os.path.lexists(target) and base.file_hash(target,dev)!=expected:
                raise ValueError("Existing differing resource preserved "+str(target))
            selected.append((source,target,rel,expected))
    if set(native)!={f"lib/{base.ARM}/{n}" for n in CRT} or not any(rel=="share/cfi_ignorelist.txt" for _,_,rel,_ in selected):
        raise ValueError("Required native CRT or CFI list missing")
    if sum(source.stat().st_size for source,_,_,_ in selected)>10*base.MIB:raise ValueError("Unexpected ARM-only selected size")
    start=time.monotonic();written=0
    for source,target,rel,expected in selected:
        base.health(boot);base.ensure_parents(target,dest,dev)
        if rel in native:
            if base.file_hash(target,dev)!=expected:raise ValueError("Native CRT changed during staging")
        else:written=base.transfer(source,target,dev,expected,start,written,boot)
    if base.file_hash(builtin,dev)!=builtin_sha:raise ValueError("Native builtins changed during staging")
    resources={rel:expected for _,_,rel,expected in selected}
    evidence=dest.parents[2]/".antimony-native-crt-resource-origin.json"
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="antimony-crt-origin-") as t:
        p=Path(t)/"receipt";p.write_text(json.dumps(dict(plan=PLAN,boot=boot,archive_sha256=base.DIGEST,native_crt=native,resources=resources),sort_keys=True,separators=(",",":")))
        base.transfer(p,evidence,dev,base.file_hash(p,p.stat().st_dev),time.monotonic(),0,boot)
    return resources,written

def main(src,boot):
    if boot!=BOOT:raise ValueError("Unexpected boot; revalidate first")
    base=load_base()
    base.install_arm_resources=lambda unpacked,dest,boot,builtin_sha=base.NATIVE_SHA:install(base,unpacked,dest,boot,builtin_sha)
    base.main(src,boot)

if __name__=="__main__":main(Path(sys.argv[1]),sys.argv[2])
