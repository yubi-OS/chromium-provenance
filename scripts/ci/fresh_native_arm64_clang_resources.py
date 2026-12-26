#!/usr/bin/env python3
"""Stage pinned ARM64 resources around freshly verified native builtins and CRT."""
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

def native_crt(base,dest,official,rel,dev,boot,plan):
    llvm=dest.parents[2];inter=llvm.parent;build=inter/"llvm-host-build"
    src=inter.parent.parent
    base.owned_dir(build,dev)
    owned=build/".antimony-a2-owner.json";base.file_hash(owned,dev)
    if json.loads(owned.read_text())!={"plan":plan,"lane":"llvm","path":str(build),"source":str(src/"third_party/llvm/llvm"),"prefix":str(llvm)}:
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

def install(base,unpacked,dest,boot,builtin_sha,plan):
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
                native[rel]=native_crt(base,dest,source,rel,dev,boot,plan)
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
    origin_boot=boot
    if os.path.lexists(evidence):
        base.file_hash(evidence,dev)
        origin_boot=json.loads(evidence.read_text()).get("boot")
        if not re.fullmatch("[a-f0-9-]{36}",str(origin_boot)):raise ValueError("Invalid native CRT origin boot")
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="antimony-crt-origin-") as t:
        p=Path(t)/"receipt";p.write_text(json.dumps(dict(schema=1,plan=plan,boot=origin_boot,archive_sha256=base.DIGEST,native_crt=native,resources=resources),sort_keys=True,separators=(",",":")))
        base.transfer(p,evidence,dev,base.file_hash(p,p.stat().st_dev),time.monotonic(),0,boot)
    return resources,written

def fresh_proof(llvm):
    path=Path(__file__).resolve().with_name("verify_native_llvm_receipt.py")
    spec=importlib.util.spec_from_file_location("native_llvm_verifier",path)
    verifier=importlib.util.module_from_spec(spec);spec.loader.exec_module(verifier)
    proof=verifier.verify(llvm)
    if proof.get("schema")!=1:raise ValueError("Fresh LLVM resources require fresh LLVM proof")
    return proof

def verify(src,boot):
    base=load_base()
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install"
    dest=llvm/"lib/clang/24";build=llvm.parent/"llvm-host-build";dev=llvm.stat().st_dev
    proof=fresh_proof(llvm);base.health(boot)
    builtin=proof["native_builtins"]
    if builtin["path"]!=str((dest/base.NATIVE_BUILTINS).relative_to(llvm)):
        raise ValueError("Unexpected native builtins resource path")
    origin=llvm/".antimony-native-crt-resource-origin.json";receipt=llvm/".antimony-clang-resource-arm64.json"
    for p in (origin,receipt):base.file_hash(p,dev)
    res=json.loads(receipt.read_text());o=json.loads(origin.read_text())
    if (res.get("archive_sha256")!=base.DIGEST or res.get("generation")!=base.GENERATION
        or res.get("target")!=base.ARM or res.get("native_builtins_sha256")!=builtin["sha256"]
        or o.get("schema")!=1 or o.get("plan")!=proof["plan"] or o.get("archive_sha256")!=base.DIGEST
        or not re.fullmatch("[a-f0-9-]{36}",str(o.get("boot")))
        or o.get("resources")!=res.get("resources")):
        raise ValueError("Fresh ARM resource receipt differs")
    rows=res["resources"];crts={f"lib/{base.ARM}/{n}" for n in CRT}
    if len(rows)!=15 or "share/cfi_ignorelist.txt" not in rows or set(o["native_crt"])!=crts:
        raise ValueError("ARM resources or native CRT inventory differs")
    for rel,h in rows.items():
        if any(p in ("",".","..",".git") for p in rel.split("/")) or not rel.startswith(("share/",f"lib/{base.ARM}/")) or base.file_hash(dest/rel,dev)!=h:
            raise ValueError("Staged ARM resource differs")
    for rel,v in o["native_crt"].items():
        if v.get("sha256")!=rows[rel] or not re.fullmatch("[a-f0-9]{64}",v.get("official_sha256","")) or not v.get("build_outputs"):
            raise ValueError("Native CRT origin differs")
        elf_object(dest/rel)
        for n in v["build_outputs"]:
            p=build/n
            if not p.is_relative_to(build) or p.resolve()!=p or base.file_hash(p,dev)!=rows[rel]:
                raise ValueError("Recorded native CRT build artifact differs")
            elf_object(p)
    base.health(boot)
    return res

def main(src,boot):
    base=load_base()
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install"
    proof=fresh_proof(llvm)
    builtin=proof["native_builtins"]
    if builtin["path"]!="lib/clang/24/"+base.NATIVE_BUILTINS:
        raise ValueError("Unexpected native builtins resource path")
    if os.path.lexists(llvm/".antimony-clang-resource-arm64.json"):
        verify(src,boot);print("stage=native-arm64-clang-resources-reused",flush=True);return
    # Use the exact, pinned archive fetch/filter and non-replacing bounded transfer.
    # The only variation is the verified fresh plan and native builtins identity.
    base.NATIVE_SHA=builtin["sha256"]
    base.install_arm_resources=lambda unpacked,dest,current_boot:install(base,unpacked,dest,current_boot,builtin["sha256"],proof["plan"])
    base.main(src,boot)
    verify(src,boot)

if __name__=="__main__":main(Path(sys.argv[1]),sys.argv[2])
