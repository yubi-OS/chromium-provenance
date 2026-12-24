#!/usr/bin/env python3
"""Build only x86_64 Rust std from the installed, sealed native Chromium toolchain."""
import ctypes
import hashlib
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
BOOT="3a943a74-3634-42fc-a7ca-905229882cd4"
CLOSURE="a51664fecfdeeac4b0351c97e5fdf2d48f725e78774ad2de7021d17db65566aa"
LLVM_RECEIPT="3e481fa4290d8281e9704102f89410912a7ca50c79106149ae8f5edae7c928d3"
SOURCES={"Cargo.lock":"e3007071f73ee4fddcf817e4a19c1ecea766b590c9a5469980341aa79473914e",
"Cargo.toml":"b346ae33bd9648949894510a2bcc1d1f8b78c7301c3110e4a98b68bacd3b4584",
"core/src/lib.rs":"a5087705cedf6a24e505c5d3d723e7ceb3185a631576c3dab085c4dc16ab1ea0",
"std/src/lib.rs":"833b80d008e1e62fa04374f69919f18e9507a790e429bfcfa4ed6462649b1869"}
RUSTC="b45f319819d1cadc7bf1a409c60c61e1832b4ee5b4f0340954d58845b3d9c49d"
CARGO="465206077e6a2d47b5d3f2270e89c994a0971e5e31dea58b21c87bf22d3669a3"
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
        if p.is_symlink() or not p.is_file() or p.read_bytes()!=data:
            raise ValueError("Existing differing scratch file preserved "+str(p))
        return
    with p.open("xb") as f:f.write(data)
    os.chmod(p,mode)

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

def main(src,boot):
    if boot!=BOOT:raise ValueError("New boot requires vendor revalidation; preserve prior receipts")
    root=src.parent;inter=src/"third_party/rust-toolchain-intermediate"
    tc=src/"third_party/rust-toolchain";rustsrc=src/"third_party/rust-src"
    llvm=inter/"llvm-host-install";sysroot=src/"build/linux/debian_bullseye_amd64-sysroot"
    library=tc/"lib/rustlib/src/rust/library";vendor=rustsrc/"library/vendor"
    final=tc/"lib/rustlib"/TRIPLE;native=tc/"lib/rustlib"/NATIVE
    dev=src.stat().st_dev
    for p in (root,src,inter,tc,rustsrc,llvm,sysroot,library,vendor,native,final.parent):checked_dir(p,dev)
    if sha(inter/".native-vendor-control"/f"closure-{boot}.json")!=CLOSURE:raise ValueError("Exact same-boot vendor closure missing")
    if sha(llvm/".antimony-clang-resource-amd64.json")!=LLVM_RECEIPT:raise ValueError("Exact x64 Clang receipt missing")
    for name,expected in SOURCES.items():
        if sha(library/name)!=expected or sha(rustsrc/"library"/name)!=expected:raise ValueError("Installed source identity differs "+name)
    for p,h in ((tc/"bin/rustc",RUSTC),(tc/"bin/cargo",CARGO)):
        if sha(p)!=h:raise ValueError("Native executable differs "+str(p))
    health(boot)
    verifier=Path(__file__).resolve().with_name("seal_native_arm64_release.py")
    def seal():return hashlib.sha256(subprocess.check_output([sys.executable,"-I","-B",str(verifier),str(src),boot],timeout=120)).hexdigest()
    before=seal()
    if os.path.lexists(final):raise ValueError("Existing AMD64 target dir preserved; inspect before retry")
    work=root/"amd64-std-guarded"
    if not os.path.lexists(work):work.mkdir(mode=0o755)
    checked_dir(work,dev)
    owner={"boot":boot,"closure_sha256":CLOSURE,"llvm_receipt_sha256":LLVM_RECEIPT,"rustc_sha256":RUSTC,"cargo_sha256":CARGO,"target":TRIPLE}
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
    target_root=(work/"target"/TRIPLE).resolve()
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
        receipt=dict(owner,rlibs=hashes,bytes=total,arm64_seal_sha256=before,rust_probe_sha256=sha(work/"probe-rust"))
        write_exact(target/".antimony-amd64-std.json",(json.dumps(receipt,sort_keys=True,separators=(",",":"))+"\n").encode())
        if before!=seal():raise ValueError("ARM64 toolchain seal changed")
        health(boot)
        place_noreplace(target,final)
    for name,h in hashes.items():
        if sha(final/"lib"/name)!=h:raise ValueError("Promoted rlib differs")
    if before!=seal():raise ValueError("ARM64 toolchain seal changed after promotion")
    health(boot)
    print(f"stage=amd64-rust-std-verified files={len(hashes)} bytes={total} receipt_sha256={sha(final/'.antimony-amd64-std.json')}",flush=True)

if __name__=="__main__":main(Path(sys.argv[1]),sys.argv[2])
