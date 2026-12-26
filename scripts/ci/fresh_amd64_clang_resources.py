#!/usr/bin/env python3
"""Fresh AMD64 resources tied to the verified current native build."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

helper = Path(__file__).resolve().with_name("guarded_native_arm64_clang_resources.py")
spec = importlib.util.spec_from_file_location("verified_clang_resources", helper)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)

TARGET = base.X86
EXPECTED_COUNT = 21
EXPECTED_BYTES = 12263865
REQUIRED = {"libclang_rt.builtins.a", "clang_rt.crtbegin.o", "clang_rt.crtend.o"}
RECEIPT = ".antimony-clang-resource-amd64.json"

def inventory(unpacked):
    root = unpacked / "lib" / TARGET
    sources = {}
    for p in sorted(root.rglob("*")):
        if p.is_dir() and not p.is_symlink():
            continue
        rel = p.relative_to(unpacked).as_posix()
        if not rel.startswith(f"lib/{TARGET}/") or p.is_symlink():
            raise ValueError("Unexpected target resource")
        sources[rel] = (p, base.file_hash(p, unpacked.stat().st_dev))
    if len(sources) != EXPECTED_COUNT or sum(p.stat().st_size for p,_ in sources.values()) != EXPECTED_BYTES:
        raise ValueError("X86 receipt count or size differs")
    if not REQUIRED <= {p.name for p,_ in sources.values()}:
        raise ValueError("Expected target builtins/CRT absent")
    return sources

def verify_machine(path):
    output = subprocess.check_output(["/usr/bin/readelf","-h",str(path)],text=True,timeout=20)
    machines = [line.split(":",1)[1].strip() for line in output.splitlines() if "Machine:" in line]
    if not machines or any(m!="Advanced Micro Devices X86-64" for m in machines):
        raise ValueError("Non-AMD64 object in "+path.name)

def promote(unpacked, dest, boot, native_sha):
    dev = dest.stat().st_dev
    base.owned_dir(dest,dev)
    native = dest / base.NATIVE_BUILTINS
    if base.file_hash(native,dev) != native_sha:
        raise ValueError("Native ARM64 builtins differs before staging")
    files = inventory(unpacked)
    for rel,(src,digest) in files.items():
        target = dest / rel
        for parent in target.parents:
            if (parent==dest or parent.is_relative_to(dest)) and os.path.lexists(parent):
                base.owned_dir(parent,dev)
        if os.path.lexists(target) and base.file_hash(target,dev)!=digest:
            raise ValueError("Existing differing target resource preserved "+str(target))
        if src.name in REQUIRED:
            verify_machine(src)
    start=time.monotonic()
    written=0
    for rel,(src,digest) in files.items():
        base.health(boot)
        target=dest/rel
        base.ensure_parents(target,dest,dev)
        written=base.transfer(src,target,dev,digest,start,written,boot)
    if base.file_hash(native,dev) != native_sha:
        raise ValueError("Native ARM64 builtins differs after staging")
    return {rel:digest for rel,(_,digest) in files.items()},written

def fresh_native(src,boot):
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install"
    verifier_path=Path(__file__).resolve().with_name("verify_native_llvm_receipt.py")
    spec=importlib.util.spec_from_file_location("fresh_llvm_verifier",verifier_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    proof=module.verify(llvm)
    if proof.get("schema")!=1:raise ValueError("Fresh AMD64 resources require fresh native LLVM")
    builtin=proof["native_builtins"]
    if builtin["path"]!="lib/clang/24/"+base.NATIVE_BUILTINS:
        raise ValueError("Native compiler resource path differs")
    return proof

def verify(src,boot,native_raw=None):
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install";dest=llvm/"lib/clang/24";dev=llvm.stat().st_dev
    proof=fresh_native(src,boot);native_sha=proof["native_builtins"]["sha256"]
    p=llvm/RECEIPT
    base.file_hash(p,dev);r=json.loads(p.read_bytes())
    if native_raw is None:
        native_raw=subprocess.check_output([sys.executable,"-I","-B",str(Path(__file__).resolve().with_name("seal_native_arm64_release.py")),str(src),boot],timeout=600)
    if json.loads(native_raw.splitlines()[-1]).get("schema")!="fresh-native-seal-v1":
        raise ValueError("Fresh native seal required")
    if (r.get("schema")!=1 or r.get("native_llvm_plan")!=proof["plan"] or r.get("native_builtins_sha256")!=native_sha
        or r.get("archive_sha256")!=base.DIGEST or r.get("generation")!=base.GENERATION or r.get("target")!=TARGET
        or r.get("arm64_toolchain_seal_sha256")!=hashlib.sha256(native_raw).hexdigest()):
        raise ValueError("AMD64 resource receipt identity differs")
    rows=r.get("resources",{});root=dest/"lib"/TARGET;base.owned_dir(root,dev)
    actual={}
    for q in sorted(root.rglob("*")):
        if q.is_dir() and not q.is_symlink():base.owned_dir(q,dev);continue
        actual[q.relative_to(dest).as_posix()]=base.file_hash(q,dev)
    if actual!=rows or len(rows)!=EXPECTED_COUNT or sum((dest/n).stat().st_size for n in rows)!=EXPECTED_BYTES:
        raise ValueError("AMD64 installed resource inventory differs")
    if not REQUIRED<={Path(n).name for n in rows}:raise ValueError("Target builtins/CRT missing")
    for n in rows:
        if Path(n).name in REQUIRED:verify_machine(dest/n)
    resolved=Path(subprocess.check_output([str(llvm/"bin/clang"),f"--target={TARGET}","--rtlib=compiler-rt","-print-libgcc-file-name"],text=True,timeout=20).strip()).resolve()
    if resolved!=root/"libclang_rt.builtins.a":raise ValueError("Target resource resolution differs")
    base.health(boot)
    return r

def main(src,boot):
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install"
    dest=llvm/"lib/clang/24"
    verifier=Path(__file__).resolve().with_name("seal_native_arm64_release.py")
    proof=fresh_native(src,boot);native_sha=proof["native_builtins"]["sha256"]
    def verify_native():
        raw=subprocess.check_output([sys.executable,"-I","-B",str(verifier),str(src),boot],timeout=600)
        result=json.loads(raw.splitlines()[-1])
        if result.get("schema")!="fresh-native-seal-v1" or not result.get("toolchain_receipts",{}).get("metagen"):
            raise ValueError("Complete fresh native seal required")
        return raw
    native_raw=verify_native();before=hashlib.sha256(native_raw).hexdigest()
    if os.path.lexists(llvm/RECEIPT):
        verify(src,boot,native_raw)
        print("stage=fresh-amd64-clang-resources-reused",flush=True);return
    if Path(subprocess.check_output([str(llvm/"bin/clang"),"-print-resource-dir"],text=True,timeout=20).strip()).resolve()!=dest:
        raise ValueError("Native Clang resource directory differs")
    if any(shutil.disk_usage(d).free<256*base.MIB for d in (src,Path("/dev/shm"))):
        raise ValueError("Insufficient scratch capacity")
    base.health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="chromium-amd64-clang-") as t:
        ram=Path(t); pkg=ram/"official"; unpacked=ram/"filtered"; unpacked.mkdir()
        digest=hashlib.sha256(); total=0
        url=("https://storage.googleapis.com/download/storage/v1/b/chromium-browser-clang/o/"
             +urllib.parse.quote(base.OBJECT,safe="")+"?alt=media&generation="+base.GENERATION)
        with urllib.request.build_opener(base.NoRedirect).open(url,timeout=25) as r,pkg.open("xb") as f:
            if r.status!=200 or int(r.headers.get("Content-Length","-1"))!=base.COMPRESSED:
                raise ValueError("Official archive length differs")
            if r.headers.get("x-goog-generation",base.GENERATION)!=base.GENERATION:
                raise ValueError("Official archive generation differs")
            for chunk in iter(lambda:r.read(base.MIB//4),b""):
                total+=len(chunk)
                if total>base.COMPRESSED: raise ValueError("Compressed archive cap")
                digest.update(chunk); f.write(chunk)
        if total!=base.COMPRESSED or digest.hexdigest()!=base.DIGEST:
            raise ValueError("Official archive SHA differs")
        base.collect_resources(pkg,unpacked)
        files,written=promote(unpacked,dest,boot,native_sha)
        after=hashlib.sha256(verify_native()).hexdigest()
        if before!=after:
            raise ValueError("Verified ARM64 toolchain seal differs")
        resolved=Path(subprocess.check_output([str(llvm/"bin/clang"),f"--target={TARGET}","--rtlib=compiler-rt","-print-libgcc-file-name"],text=True,timeout=20).strip()).resolve()
        if resolved!=dest/"lib"/TARGET/"libclang_rt.builtins.a":
            raise ValueError("Clang resolves unexpected AMD64 builtins")
        receipt={"schema":1,"native_llvm_plan":proof["plan"],"native_builtins_sha256":native_sha,"archive_sha256":base.DIGEST,"generation":base.GENERATION,"target":TARGET,"resources":files,"arm64_toolchain_seal_sha256":before}
        cached=ram/"receipt"
        cached.write_text(json.dumps(receipt,sort_keys=True,separators=(",",":")))
        expected=base.file_hash(cached,ram.stat().st_dev)
        base.transfer(cached,llvm/RECEIPT,llvm.stat().st_dev,expected,time.monotonic(),0,boot)
        base.health(boot)
        print(f"stage=amd64-clang-resources-verified files={len(files)} bytes={written} receipt_sha256={expected}",flush=True)

if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
