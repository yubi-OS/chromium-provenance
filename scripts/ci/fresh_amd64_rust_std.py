#!/usr/bin/env python3
"""Build and verify AMD64 Rust std from the fresh native toolchain and target receipts."""
import ctypes
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TRIPLE="x86_64-unknown-linux-gnu"
NATIVE="aarch64-unknown-linux-gnu"
SOURCES={"Cargo.lock":"e3007071f73ee4fddcf817e4a19c1ecea766b590c9a5469980341aa79473914e",
"Cargo.toml":"b346ae33bd9648949894510a2bcc1d1f8b78c7301c3110e4a98b68bacd3b4584",
"core/src/lib.rs":"a5087705cedf6a24e505c5d3d723e7ceb3185a631576c3dab085c4dc16ab1ea0",
"std/src/lib.rs":"833b80d008e1e62fa04374f69919f18e9507a790e429bfcfa4ed6462649b1869"}
MIB=1024**2

def health(boot):
    if Path("/proc/sys/kernel/random/boot_id").read_text().strip()!=boot or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip()!="0":
        raise ValueError("Host boot or filesystem health changed")

def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def checked_dir(p,dev):
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or p.resolve()!=p:
        raise ValueError("Unexpected directory "+str(p))

def write_exact(p,data,mode=0o644):
    if os.path.lexists(p):
        st=p.lstat()
        if (not stat.S_ISREG(st.st_mode) or p.resolve()!=p or st.st_uid!=os.getuid() or st.st_dev!=p.parent.stat().st_dev
            or st.st_nlink!=1 or stat.S_IMODE(st.st_mode)!=mode or p.read_bytes()!=data):
            raise ValueError("Existing differing scratch file preserved "+str(p))
        return
    with p.open("xb") as f:
        os.fchmod(f.fileno(),mode);f.write(data);f.flush();os.fsync(f.fileno())

def place_noreplace(src,dst):
    fn=ctypes.CDLL(None,use_errno=True).renameat2
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    fn.restype=ctypes.c_int
    if fn(-100,os.fsencode(src),-100,os.fsencode(dst),1):
        err=ctypes.get_errno();raise OSError(err,os.strerror(err),str(dst))

def elf64_x86(p):
    with p.open("rb") as f:h=f.read(20)
    return len(h)==20 and h[:6]==b"\x7fELF\x02\x01" and int.from_bytes(h[18:20],"little")==62

def promote_libs(files,target,boot):
    files=sorted(set(p for p in files if not p.name.startswith("libamd64_std_scratch-")))
    rlibs={p.stem:p for p in files if p.suffix==".rlib"}
    metadata={p.stem:p for p in files if p.suffix==".rmeta"}
    if len(rlibs)!=sum(p.suffix==".rlib" for p in files) or len(metadata)!=sum(p.suffix==".rmeta" for p in files):
        raise ValueError("Ambiguous target Rust artifact names")
    # Cargo 1.101 splits full metadata out of rlibs. The compiler needs each
    # matching .rmeta, rather than the object-only metadata stub in the .rlib.
    if set(rlibs)!=set(metadata) or len(files)!=2*len(rlibs):
        raise ValueError("Each target rlib needs its exact matching full rmeta")
    needed=("std","core","alloc","compiler_builtins","panic_abort","panic_unwind")
    for name in needed:
        if sum(p.name.startswith("lib"+name+"-") for p in rlibs.values())!=1:
            raise ValueError("Missing or ambiguous stdlib crate "+name)
    if not 0<len(files)<=100:
        raise ValueError("Unexpected stdlib file count")
    total=sum(p.stat().st_size for p in files)
    if not 0<total<=768*MIB:raise ValueError("Unexpected stdlib bytes")
    target.mkdir(mode=0o755)
    start=time.monotonic();written=0;hashes={}
    for p in files:
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode) or p.is_symlink() or not re.fullmatch(r"lib[a-zA-Z0-9_]+-[a-f0-9]+\.(?:rlib|rmeta)",p.name):
            raise ValueError("Unexpected dependency file")
        expected=sha(p);out=target/p.name
        with p.open("rb") as i,out.open("xb") as o:
            for block in iter(lambda:i.read(MIB//4),b""):
                written+=len(block)
                if written>total:raise ValueError("Staging byte bound exceeded")
                time.sleep(max(0,written/(3*MIB)-(time.monotonic()-start)))
                o.write(block)
            o.flush();os.fsync(o.fileno())
        if sha(out)!=expected:raise ValueError("Staged rlib differs")
        hashes[p.name]=expected
        health(boot)
    return hashes,total

def local(name):
    path=Path(__file__).resolve().with_name(name+".py")
    spec=importlib.util.spec_from_file_location(name,path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod

def native_seal(src,boot):
    verifier=Path(__file__).resolve().with_name("seal_native_arm64_release.py")
    raw=subprocess.check_output([sys.executable,"-I","-B",str(verifier),str(src),boot],timeout=600)
    actual=json.loads(raw.splitlines()[-1])
    if actual.get("schema")!="fresh-native-seal-v1" or not actual.get("toolchain_receipts",{}).get("metagen"):
        raise ValueError("Complete fresh native seal required")
    return raw

def inputs(src,boot,raw=None):
    root=src.parent;inter=src/"third_party/rust-toolchain-intermediate"
    tc=src/"third_party/rust-toolchain";rustsrc=src/"third_party/rust-src"
    llvm=inter/"llvm-host-install";sysroot=src/"build/linux/debian_bullseye_amd64-sysroot"
    library=tc/"lib/rustlib/src/rust/library";vendor=rustsrc/"library/vendor"
    final=tc/"lib/rustlib"/TRIPLE;native=tc/"lib/rustlib"/NATIVE;dev=src.stat().st_dev
    for p in (root,src,inter,tc,rustsrc,llvm,sysroot,library,vendor,native,final.parent):checked_dir(p,dev)
    health(boot)
    raw=native_seal(src,boot) if raw is None else raw
    seal=json.loads(raw.splitlines()[-1])
    if seal.get("schema")!="fresh-native-seal-v1":raise ValueError("Wrong native seal schema")
    current=local("fresh_native_rust_b").closure(src,rustsrc,inter,dev,boot)
    stable_closure=hashlib.sha256(json.dumps(current,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    root_receipt=local("fresh_amd64_sysroot").verify(sysroot,boot)
    local("fresh_amd64_clang_resources").verify(src,boot,raw)
    for name,expected in SOURCES.items():
        if sha(library/name)!=expected or sha(rustsrc/"library"/name)!=expected:raise ValueError("Installed pinned source identity differs "+name)
    rustc=seal["hashes"]["rust/rustc"];cargo=seal["hashes"]["rust/cargo"]
    for p,h in ((tc/"bin/rustc",rustc),(tc/"bin/cargo",cargo)):
        if sha(p)!=h:raise ValueError("Native executable differs "+str(p))
    owner={"schema":1,"closure_content_sha256":stable_closure,"llvm_receipt_sha256":sha(llvm/".antimony-clang-resource-amd64.json"),
           "sysroot_receipt_sha256":sha(sysroot/".antimony-amd64-sysroot.json"),"sysroot_tree_sha256":root_receipt["tree"]["tree_sha256"],
           "rustc_sha256":rustc,"cargo_sha256":cargo,"target":TRIPLE,"arm64_seal_sha256":hashlib.sha256(raw).hexdigest()}
    health(boot)
    return owner

def verify_artifacts(final,work,owner,dev):
    checked_dir(final,dev);checked_dir(final/"lib",dev);checked_dir(work,dev)
    if {p.name for p in final.iterdir()}!={"lib",".antimony-amd64-std.json"}:
        raise ValueError("Unexpected target Rust directory inventory")
    def regular(p):
        st=p.lstat()
        if not stat.S_ISREG(st.st_mode) or p.resolve()!=p or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink!=1:
            raise ValueError("Unexpected target std file "+str(p))
        return st
    receipt=final/".antimony-amd64-std.json";regular(receipt);r=json.loads(receipt.read_bytes())
    if any(r.get(k)!=v for k,v in owner.items()) or not re.fullmatch("[a-f0-9-]{36}",str(r.get("origin_boot"))):
        raise ValueError("Fresh AMD64 std receipt inputs differ")
    expected=r.get("rlibs",{});actual={p.name:p for p in (final/"lib").iterdir()}
    if set(expected)!=set(actual) or not 0<len(actual)<=100 or set(p.stem for p in actual.values() if p.suffix==".rlib")!=set(p.stem for p in actual.values() if p.suffix==".rmeta") or any(p.suffix not in (".rlib",".rmeta") for p in actual.values()):
        raise ValueError("Target Rust rlib metadata inventory differs")
    for stem in ("std","core","alloc","compiler_builtins","panic_abort","panic_unwind"):
        if sum(n.startswith("lib"+stem+"-") and n.endswith(".rlib") for n in actual)!=1:
            raise ValueError("Missing/ambiguous target Rust crate")
    total=0
    for n,p in actual.items():
        total+=regular(p).st_size
        if not re.fullmatch(r"lib[a-zA-Z0-9_]+-[a-f0-9]+\.(?:rlib|rmeta)",n) or sha(p)!=expected[n]:
            raise ValueError("Target Rust std file differs: "+n)
    if total!=r.get("bytes") or not 0<total<=768*MIB:raise ValueError("Target Rust std receipt byte count differs")
    probe=work/"probe-rust";regular(probe)
    if not elf64_x86(probe) or sha(probe)!=r.get("rust_probe_sha256"):
        raise ValueError("Recorded Rust cross-link probe differs")
    owner_file=work/"owner.json";regular(owner_file)
    if json.loads(owner_file.read_bytes())!=owner:raise ValueError("Target Rust work owner differs")
    return r

def verify(src,boot,raw=None):
    owner=inputs(src,boot,raw)
    final=src/"third_party/rust-toolchain/lib/rustlib"/TRIPLE
    result=verify_artifacts(final,src.parent/"amd64-std-fresh-guarded",owner,src.stat().st_dev)
    health(boot);return result

def main(src,boot):
    root=src.parent;inter=src/"third_party/rust-toolchain-intermediate"
    tc=src/"third_party/rust-toolchain";rustsrc=src/"third_party/rust-src"
    llvm=inter/"llvm-host-install";sysroot=src/"build/linux/debian_bullseye_amd64-sysroot"
    vendor=rustsrc/"library/vendor";final=tc/"lib/rustlib"/TRIPLE;dev=src.stat().st_dev
    raw=native_seal(src,boot);owner=inputs(src,boot,raw)
    before=owner["arm64_seal_sha256"]
    def seal():return hashlib.sha256(native_seal(src,boot)).hexdigest()
    work=root/"amd64-std-fresh-guarded"
    if os.path.lexists(final):
        verify_artifacts(final,work,owner,dev)
        print("stage=fresh-amd64-rust-std-reused",flush=True);return
    if not os.path.lexists(work):work.mkdir(mode=0o755)
    checked_dir(work,dev)
    if not os.path.lexists(work/"owner.json") and any(work.iterdir()):
        raise ValueError("Existing unowned AMD64 std scratch preserved")
    write_exact(work/"owner.json",(json.dumps(owner,sort_keys=True)+"\n").encode())
    for p in (work/"src",work/"cargo-home",work/"target"):
        if not p.exists():p.mkdir()
        checked_dir(p,dev)
    write_exact(work/"Cargo.toml",b'[package]\nname="amd64_std_scratch"\nversion="0.0.0"\nedition="2021"\n[lib]\npath="src/lib.rs"\n')
    write_exact(work/"src/lib.rs",b'pub fn sentinel() -> usize { std::mem::size_of::<usize>() }\n')
    config=('[source.crates-io]\nreplace-with="vendored-sources"\n[source.vendored-sources]\ndirectory='+json.dumps(str(vendor))+'\n[net]\noffline=true\n')
    write_exact(work/"cargo-home/config.toml",config.encode())
    linker=work/"x64-clang-linker.sh"
    write_exact(linker,('#!/bin/sh\nexec "'+str(llvm/"bin/clang")+'" --target='+TRIPLE+' --sysroot="'+str(sysroot)+'" -fuse-ld=lld "$@"\n').encode(),0o755)
    env={"PATH":str(llvm/"bin")+":/usr/bin:/bin","HOME":str(work),"CARGO_HOME":str(work/"cargo-home"),"CARGO_TARGET_DIR":str(work/"target"),
        "CARGO_NET_OFFLINE":"true","RUSTC":str(tc/"bin/rustc"),"RUSTC_BOOTSTRAP":"1",
        "CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER":str(linker),"CC_x86_64_unknown_linux_gnu":str(llvm/"bin/clang"),
        "AR_x86_64_unknown_linux_gnu":str(llvm/"bin/llvm-ar"),"CFLAGS_x86_64_unknown_linux_gnu":"--target="+TRIPLE+" --sysroot="+str(sysroot),
        "CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUSTFLAGS":"-Cembed-bitcode=yes"}
    def run(args):subprocess.run(args,cwd=work,env=env,check=True)
    write_exact(work/"probe.c",b'int main(void){return 0;}\n')
    run([str(linker),str(work/"probe.c"),"-o",str(work/"probe-c")])
    if not elf64_x86(work/"probe-c"):raise ValueError("Cross C linker did not produce AMD64 ELF")
    print("stage=amd64-c-cross-link-verified",flush=True)
    run([str(tc/"bin/cargo"),"generate-lockfile","--offline"])
    # Cargo may move internal build artifacts away from the historical release/deps
    # directory. Its machine-readable compiler-artifact message is the source of truth.
    cargo_args=[str(tc/"bin/cargo"),"build","--release","--offline","--locked","--target",TRIPLE,
                "-Z","build-std=std,panic_abort","-j","2","--message-format=json-render-diagnostics"]
    artifact_paths=set()
    stdout=subprocess.check_output(cargo_args,cwd=work,env=env,text=True)
    target_root=work/"target"/TRIPLE
    checked_dir(target_root,dev)
    for line in stdout.splitlines():
        try: row=json.loads(line)
        except json.JSONDecodeError: continue
        if row.get("reason")!="compiler-artifact":continue
        for name in row.get("filenames",[]):
            f=Path(name)
            if f.suffix not in {".rlib",".rmeta"} or not f.name.startswith("lib") or f.name.startswith("libamd64_std_scratch"):
                continue
            if f.is_absolute() and f.is_relative_to(target_root) and f.resolve()==f:
                artifact_paths.add(f)
    # Some Cargo artifact messages list only the final rlib; require the sibling full metadata file from the same fresh unit output.
    for f in tuple(artifact_paths):
        if f.suffix==".rlib":
            companion=f.with_suffix(".rmeta")
            if companion.is_file() and companion.resolve()==companion:
                artifact_paths.add(companion)
    print("stage=amd64-cargo-artifacts count="+str(len(artifact_paths))+" names="+json.dumps(sorted(p.name for p in artifact_paths)),flush=True)
    if not artifact_paths:raise ValueError("Cargo emitted no target rlib artifact paths")
    health(boot)
    write_exact(work/"probe.rs",b'fn main(){assert_eq!(std::mem::size_of::<usize>(),8);println!("amd64");}\n')
    with tempfile.TemporaryDirectory(dir=final.parent,prefix=".amd64-std-") as temp:
        temp=Path(temp)
        stage=temp/"sysroot";target=stage/"lib/rustlib"/TRIPLE
        target.mkdir(parents=True)
        lib=target/"lib"
        hashes,total=promote_libs(artifact_paths,lib,boot)
        run([str(tc/"bin/rustc"),"--sysroot",str(stage),"--target",TRIPLE,"-Clinker="+str(linker),str(work/"probe.rs"),"-o",str(work/"probe-rust")])
        if not elf64_x86(work/"probe-rust"):raise ValueError("Rust cross link did not produce AMD64 ELF")
        receipt=dict(owner,origin_boot=boot,rlibs=hashes,bytes=total,rust_probe_sha256=sha(work/"probe-rust"))
        write_exact(target/".antimony-amd64-std.json",(json.dumps(receipt,sort_keys=True,separators=(",",":"))+"\n").encode())
        if before!=seal():raise ValueError("ARM64 toolchain seal changed")
        health(boot)
        place_noreplace(target,final)
    verify_artifacts(final,work,owner,dev)
    if before!=seal():raise ValueError("ARM64 toolchain seal changed after promotion")
    health(boot)
    print(f"stage=amd64-rust-std-verified files={len(hashes)} bytes={total} receipt_sha256={sha(final/'.antimony-amd64-std.json')}",flush=True)

if __name__=="__main__":main(Path(sys.argv[1]),sys.argv[2])
