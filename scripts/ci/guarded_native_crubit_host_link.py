#!/usr/bin/env python3
"""Resume only Crubit host-tool linking against the native libc, preserving C/D receipts."""
import collections
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile

BASE_BLOB = "df5fb060a4962ee3a4cc7702b5a8d6fe75d78c92"
EXPECTED_PLAN = "d3e5b022b9fb874570ec4e246bbe2c72762f8e4496a2d067da7f3584a74a2a46"
DRIVER = "librustc_driver-21c582bb2e59ef83.so"
XML2_SHA = "e26f5309bb55380cb70d53f1c2a6d5982f81cd1b1904ff17146ca2edd47a9c0d"

def load_base():
    path = Path(__file__).resolve().with_name("guarded_native_rust_cd.py")
    data = path.read_bytes()
    if hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest() != BASE_BLOB:
        raise ValueError("Pinned guarded C/D wrapper differs")
    spec = importlib.util.spec_from_file_location("guarded_cd_base", path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    return base

def native_link_flags(flags, sysroot, llvm):
    old = "-Clink-arg=--sysroot=" + str(sysroot)
    tokens = flags.split()
    if tokens.count(old) != 1 or sum("sysroot=" in t for t in tokens) != 1:
        raise ValueError("Expected precisely one pinned host link sysroot")
    tokens[tokens.index(old)] = "-Clink-arg=--sysroot=/"
    # The prior LLVM repair produced the exact native static libxml2.
    # Make it available to this host-only link without changing browser flags.
    tokens.append("-Clink-arg=-L"+str(llvm/"lib"))
    return " ".join(tokens)

def main(root, boot):
    base = load_base()
    src,inter,dest,llvm,ncurses,sysroot,cdir,dev,cr,bg,host,build,env,safe_env,plan=base.setup(root,boot)
    if plan != EXPECTED_PLAN:
        raise ValueError("Existing C/D plan differs")
    if os.path.lexists(cdir/"crubit-build-receipt.json") or any(os.path.lexists(dest/"bin"/n) for n in base.BINS):
        raise ValueError("Existing completed or installed Crubit output preserved")
    driver = dest/"lib"/"rustlib"/base.TRIPLE/"lib"/DRIVER
    base.regular(driver,dev)
    driver_sha=base.elf(driver,dest)
    xml2=llvm/"lib"/"libxml2.a"
    if base.digest(xml2)!=XML2_SHA or base.archive_objects(xml2)!=44:
        raise ValueError("Verified native libxml2 repair differs")
    target=base.owned_output(cdir/"crubit-target",dev,plan,"crubit-target")
    install=base.abseil_ready(cdir,dev,plan)
    cargo_env=collections.defaultdict(str,env)
    cr.SetUpCargoEnv(cargo_env,str(install))
    cargo_env["RUSTFLAGS"]+=" "+" ".join(cr.GetCrubitRustFlags())
    original=cargo_env["RUSTFLAGS"]
    if cargo_env.get("CARGO_ENCODED_RUSTFLAGS") or cargo_env.get("CARGO_NET_OFFLINE")!="true":
        raise ValueError("Unexpected Cargo flag or network environment")
    cargo_env["RUSTFLAGS"]=native_link_flags(original,sysroot,llvm)
    libc=base.output(["/usr/bin/getconf","GNU_LIBC_VERSION"],safe_env)
    # Probe the actual native Rust driver and check versioned undefined symbols
    # via the same Clang/lld, not by disabling the linker's checks.
    with tempfile.TemporaryDirectory(prefix=".antimony-crubit-link-probe-",dir=cdir) as tmp:
        p=Path(tmp); c=p/"link.c"; exe=p/"link"
        c.write_text("int main(void){return 0;}\n")
        base.run([str(llvm/"bin/clang"),"--sysroot=/","-fuse-ld=lld",
                  str(c),"-Wl,--no-as-needed",str(driver),
                  "-Wl,--no-allow-shlib-undefined","-L"+str(llvm/"lib"),
                  "-lxml2","-lz","-ldl","-lm","-pthread","-l:libstdc++.a",
                  "-Wl,-rpath,"+str(driver.parent),"-o",str(exe)],boot,safe_env)
        base.run([str(exe)],boot,safe_env)
    args=[host.CARGO_BIN,"build","--release","--verbose","--locked","--offline","-j","2"]
    for n in base.BINS: args+=["-p",n,"--bin",n]
    args+=["--target-dir",str(target),"--manifest-path",str(Path(cr.CRUBIT_SRC_DIR)/"Cargo.toml")]
    profile=dict(plan=plan,boot=boot,base_blob=BASE_BLOB,wrapper_sha256=base.digest(Path(__file__).resolve()),
                 libc=libc,driver_sha256=driver_sha,original_rustflags=original,
                 rustflags=cargo_env["RUSTFLAGS"],xml2_sha256=XML2_SHA,args=args)
    profile_path=cdir/f"crubit-native-link-profile-{boot}.json"
    base.put(profile_path,base.canonical(profile),dev)
    print("stage=native-crubit-host-link-probe-verified libc="+libc+" plan="+plan,flush=True)
    base.run(args,boot,cargo_env,cwd=cr.CRUBIT_SRC_DIR)
    binaries={n:base.elf(target/"release"/n,target,True) for n in base.BINS}
    # Confirm both host binaries actually execute before recording compatibility.
    for n in base.BINS: base.run([str(target/"release"/n),cr.SMOKE_TEST_ARGS[n]],boot,dict(safe_env,LD_LIBRARY_PATH=str(driver.parent)))
    base.health(boot)
    base.put(cdir/f"crubit-native-link-complete-{boot}.json",base.canonical(dict(plan=plan,profile_sha256=base.digest(profile_path),binaries=binaries)),dev)
    base.put(cdir/"crubit-build-receipt.json",base.canonical(dict(plan=plan,binaries=binaries)),dev)
    print("stage=native-crubit-binaries-verified plan="+plan,flush=True)

if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
