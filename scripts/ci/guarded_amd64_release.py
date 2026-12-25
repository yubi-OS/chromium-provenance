#!/usr/bin/env python3
"""Guard the cross-built AMD64 Antimony release on the existing ARM64 host."""
import hashlib,importlib.util,json,os,re,shlex,shutil,stat,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
def local(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+".py"));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
boundary=local("guarded_release_package_boundary")
pkg=local("verify_guarded_arm64_packages")
VERSION="159.0.8154.112"
PIN="320e043c27115e490236803d38a3bac84239eff5"
BOOT="55d93687-7fde-453f-8d8b-00b9012cca0c"
TREE="4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1"
STD="cdec7818c312d9a64ddf93f973e7033953c1cba1d0263a90d228cd2d59ea6b2f"
LLVM="3e481fa4290d8281e9704102f89410912a7ca50c79106149ae8f5edae7c928d3"
GCLIENT="3088c66d759f20621ba627265d9ab55dcd235b05ed1e341cd53529715b6cf3aa"
CHIP="2b4ee0294f6651489a059407758dac61dd6d0a164dae12536052690adf3b82ff"
ARM_PACKAGES={"antimony-stable_159.0.8154.112-1_arm64.deb":(119280752,"0330d48bef368f2fe9b09cd7cd2d9f0cc8ca7bd6aa8d2f4c7beab0c766206cdf"),"antimony-stable-159.0.8154.112-1.aarch64.rpm":(120513689,"d75676d0d96139ef1eecf606cf5f02daff30eb758f6158a58ca6816331426400")}
NAMES={"deb":f"antimony-stable_{VERSION}-1_amd64.deb","rpm":f"antimony-stable-{VERSION}-1.x86_64.rpm"}
OWNER=".antimony-amd64-release-owner.json";GN=".antimony-amd64-gn-verified.json";CHROME=".antimony-amd64-chrome-complete.json";FINAL=".antimony-amd64-packages-verified.json"
def call(args,**kw):subprocess.run(args,check=True,**kw)
def output(args,**kw):return subprocess.check_output(args,text=True,**kw).strip()
def canonical(data):return (json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
def sha(data):return hashlib.sha256(data).hexdigest()
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def dir_ok(p,dev):
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or p.resolve()!=p or st.st_dev!=dev or st.st_uid!=os.getuid():raise ValueError("Unexpected directory "+str(p))
def x64(path,stripped=False):
    with path.open("rb") as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(h[18:20],"little")!=62:raise ValueError("Not AMD64 ELF: "+str(path))
    if stripped and re.search(r"\s\.symtab\s",output(["/usr/bin/readelf","-SW",str(path)],timeout=30)):raise ValueError("Chrome still has .symtab")
    return digest(path)
def same_file(path,data,dev,allow_create):
    if os.path.lexists(path):
        boundary.regular(path,dev)
        if path.read_bytes()!=data:raise ValueError("Differing file preserved "+str(path))
    elif allow_create:
        with path.open("xb") as f:f.write(data);f.flush();os.fsync(f.fileno())
    else:raise ValueError("Expected file absent "+str(path))
def receipt(path,dev):
    boundary.regular(path,dev)
    return json.loads(path.read_text())
def package_record(out,kind,dev):
    p=out/NAMES[kind];st=boundary.regular(p,dev)
    if not 0<st.st_size<=1024**3:raise ValueError("Unexpected package size")
    return {"package":p.name,"bytes":st.st_size,"sha256":digest(p)}
def validate_gn(out,src,plan_sha,dev):
    r=receipt(out/GN,dev)
    if r["plan_sha256"]!=plan_sha:raise ValueError("GN owner mismatch")
    for key,name in (("args_sha256","args.gn"),("build_ninja_sha256","build.ninja"),("toolchain_ninja_sha256","toolchain.ninja")):
        if boundary.digest(out/name,dev)!=r[key]:raise ValueError("GN output differs: "+name)
    if digest(src/"build/config/gclient_args.gni")!=r["gclient_args_sha256"] or r["gclient_args_sha256"]!=GCLIENT:raise ValueError("Shared GN configuration differs")
    return boundary.digest(out/GN,dev)
def check_arm(arm,dev):
    r=receipt(arm/".antimony-arm64-packages-verified.json",dev)
    if r["version"]!=VERSION or r["chip_source_transition_sha256"]!=CHIP:raise ValueError("Verified ARM package receipt differs")
    for name,(size,h) in ARM_PACKAGES.items():
        if r["packages"][name]["sha256"]!=h or r["packages"][name]["bytes"]!=size or boundary.regular(arm/name,dev).st_size!=size:raise ValueError("ARM package preservation check failed")
    return boundary.digest(arm/".antimony-arm64-packages-verified.json",dev)
def verify_targets(src,boot,repo):
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install";rust=src/"third_party/rust-toolchain/lib/rustlib/x86_64-unknown-linux-gnu";dev=src.stat().st_dev
    s=receipt(rust/".antimony-amd64-std.json",dev);c=receipt(llvm/".antimony-clang-resource-amd64.json",dev)
    if boundary.digest(rust/".antimony-amd64-std.json",dev)!=STD or boundary.digest(llvm/".antimony-clang-resource-amd64.json",dev)!=LLVM:raise ValueError("Target receipt differs")
    if s["target"]!="x86_64-unknown-linux-gnu" or len(s["rlibs"])!=44 or c["target"]!="x86_64-unknown-linux-gnu" or len(c["resources"])!=21:raise ValueError("Target receipt identity differs")
    for n,h in s["rlibs"].items():
        if not re.fullmatch(r"lib[a-zA-Z0-9_]+-[a-f0-9]+\.(?:rlib|rmeta)",n) or boundary.digest(rust/"lib"/n,dev)!=h:raise ValueError("Rust std file differs "+n)
    for n,h in c["resources"].items():
        if not n.startswith("lib/x86_64-unknown-linux-gnu/") or ".." in n.split("/") or boundary.digest(llvm/"lib/clang/24"/n,dev)!=h:raise ValueError("LLVM target resource differs")
    libcdir=src/"build/linux/debian_bullseye_amd64-sysroot";dir_ok(libcdir,dev)
    options=[libcdir/"lib/x86_64-linux-gnu/libc.so.6",libcdir/"usr/lib/x86_64-linux-gnu/libc.so.6"]
    libc=next((p.resolve(strict=True) for p in options if p.is_file()),None)
    if libc is None or not libc.is_relative_to(libcdir):raise ValueError("Target sysroot libc absent or escapes")
    libc_sha=x64(libc)
    native_raw=subprocess.check_output([sys.executable,"-I","-B",str(HERE/"seal_native_arm64_release.py"),str(src),boot],timeout=360)
    if sha(native_raw)!=s["arm64_seal_sha256"] or sha(native_raw)!=c["arm64_toolchain_seal_sha256"]:raise ValueError("Native compiler seal differs")
    native=json.loads(native_raw.splitlines()[-1])  # final canonical seal; prior lines are verification status
    if native["hashes"]["host/node"]!="1d85dcfd413b46869a6b34072bdb91e429df128bf8c3381d2dbd57b0f29da225":raise ValueError("Pinned Node differs")
    return {"llvm_sha256":LLVM,"rust_std_sha256":STD,"native_toolchain_seal_sha256":sha(native_raw),"sysroot_libc_sha256":libc_sha}

# Only the nine link inputs observed truncated at the pre-reboot boundary in
# run 51842371784. Never remove a non-empty object or change another tree.
ZERO_LINK_INPUTS=(
    "obj/third_party/openscreen/src/cast/common/channel/message_util.o",
    "obj/third_party/openscreen/src/cast/common/channel/namespace_router.o",
    "obj/third_party/openscreen/src/cast/common/channel/virtual_connection_router.o",
    "obj/media/cast/openscreen/remoting_utils/remoting_message_factories.o",
    "obj/media/cast/openscreen/remoting_utils/remoting_proto_enum_utils.o",
    "obj/media/cast/openscreen/remoting_utils/rpc_call_message_handler.o",
    "obj/third_party/openscreen/src/cast/streaming/libinput_proto.a",
    "obj/third_party/openscreen/src/cast/streaming/libremoting_proto.a",
    "obj/third_party/openscreen/src/cast/streaming/librtp_rust_cxx_generated.a",
)
def quarantine_zero_link_inputs(out,dev):
    entries=[]
    for relative in ZERO_LINK_INPUTS:
        p=out/relative
        if not os.path.lexists(p):continue
        st=boundary.regular(p,dev)
        if st.st_size==0:entries.append((relative,p,st))
    if not entries:return False
    if tuple(x[0] for x in entries)!=ZERO_LINK_INPUTS:
        raise ValueError("Unexpected subset of zero link inputs; preserved")
    rsp=out/"chrome.rsp"
    if not 0<boundary.regular(rsp,dev).st_size<=4*1024**2:
        raise ValueError("Unexpected Chrome link response")
    inputs=set(shlex.split(rsp.read_text()))
    if not set(ZERO_LINK_INPUTS)<=inputs:
        raise ValueError("Known zero inputs not all in Chrome link response")
    for relative,p,st in entries:
        if not 1798190743<=st.st_mtime<1798190747:
            raise ValueError("Zero link input outside observed interruption: "+relative)
    q=out/".antimony-amd64-zero-link-inputs-20261225"
    boundary.absent(q)
    q.mkdir(mode=0o700)
    dir_ok(q,dev)
    observed={relative:{"bytes":st.st_size,"mtime_ns":st.st_mtime_ns,
                        "inode":st.st_ino} for relative,_,st in entries}
    for relative,p,old in entries:
        now=boundary.regular(p,dev)
        if (now.st_ino,now.st_size,now.st_mtime_ns)!=(old.st_ino,0,old.st_mtime_ns):
            raise ValueError("Zero input changed; refusing move: "+relative)
        dest=q/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        dir_ok(dest.parent,dev);boundary.absent(dest)
        p.rename(dest)
        moved=boundary.regular(dest,dev)
        if (moved.st_ino,moved.st_size,moved.st_mtime_ns)!=(old.st_ino,0,old.st_mtime_ns):
            raise ValueError("Quarantine identity differs: "+relative)
    proof=boundary.preserve(q/"receipt.json",{
        "failed_run":51842371784,"failed_job":160275877595,
        "chrome_rsp_sha256":boundary.digest(rsp,dev),"inputs":observed},dev)
    print("stage=amd64-zero-link-inputs-quarantined count=9 receipt_sha256="+proof,flush=True)
    return True


# The final native linker arguments carry Rust archives outside chrome.rsp.
# Run 51863197996 rebuilt all nine response-file inputs; the remaining
# OpenScreen rust_rlib and its metadata were both zero at the same boundary.
ZERO_RUST_PAIR=(
    "obj/third_party/openscreen/src/cast/streaming/librtp_rust_f39e2291.rlib",
    "obj/third_party/openscreen/src/cast/streaming/librtp_rust_f39e2291.rmeta",
)
def quarantine_zero_rust_pair(out,dev):
    entries=[]
    for relative in ZERO_RUST_PAIR:
        p=out/relative
        st=boundary.regular(p,dev)
        if st.st_size==0:entries.append((relative,p,st))
    if not entries:return False
    if tuple(x[0] for x in entries)!=ZERO_RUST_PAIR:
        raise ValueError("Unexpected subset of zero Rust pair; preserved")
    first=out/".antimony-amd64-zero-link-inputs-20261225/receipt.json"
    if boundary.digest(first,dev)!="5144a0001de1bb046c531b2bcd8906daa3810ac022f0a7449c9426ef4c5f3809":
        raise ValueError("Prior nine-file recovery receipt differs")
    for relative in ZERO_LINK_INPUTS:
        if boundary.regular(out/relative,dev).st_size<=0:
            raise ValueError("Prior recovery remains empty: "+relative)
    graph=output(["/usr/bin/ninja","-C",str(out),"-t","query","chrome"],timeout=60)
    rust_inputs=set(l.strip().lstrip("|").strip() for l in graph.splitlines()
                    if l.strip().endswith((".rlib",".rmeta")))
    if len(rust_inputs)!=251 or ZERO_RUST_PAIR[0] not in rust_inputs:
        raise ValueError("Exact Rust link dependency set differs")
    if any(not (out/p).is_file() or (out/p).stat().st_size==0 for p in rust_inputs
           if p!=ZERO_RUST_PAIR[0]):
        raise ValueError("Unexpected additional zero Rust link input")
    producer=output(["/usr/bin/ninja","-C",str(out),"-t","query",ZERO_RUST_PAIR[0]],timeout=60)
    if "input: rust_rlib" not in producer or "../../third_party/openscreen/src/cast/streaming/impl/rtp_wire.rs" not in producer:
        raise ValueError("Rust bridge producer differs")
    for relative,p,st in entries:
        if not 1798190743<=st.st_mtime<1798190747:
            raise ValueError("Zero Rust input outside observed interruption: "+relative)
    q=out/".antimony-amd64-zero-rust-pair-20261225"
    boundary.absent(q)
    q.mkdir(mode=0o700);dir_ok(q,dev)
    observed={relative:{"bytes":st.st_size,"mtime_ns":st.st_mtime_ns,
                        "inode":st.st_ino} for relative,_,st in entries}
    for relative,p,old in entries:
        now=boundary.regular(p,dev)
        if (now.st_ino,now.st_size,now.st_mtime_ns)!=(old.st_ino,0,old.st_mtime_ns):
            raise ValueError("Zero Rust input changed: "+relative)
        dest=q/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        dir_ok(dest.parent,dev);boundary.absent(dest);p.rename(dest)
        moved=boundary.regular(dest,dev)
        if (moved.st_ino,moved.st_size,moved.st_mtime_ns)!=(old.st_ino,0,old.st_mtime_ns):
            raise ValueError("Rust quarantine identity differs: "+relative)
    proof=boundary.preserve(q/"receipt.json",{
        "failed_run":51863197996,"failed_job":160342760448,
        "previous_recovery_receipt_sha256":boundary.digest(first,dev),
        "rust_graph_sha256":sha(graph.encode()),"inputs":observed},dev)
    print("stage=amd64-zero-rust-pair-quarantined count=2 receipt_sha256="+proof,flush=True)
    return True

def main(phase,root,boot,repo):
    if boot!=BOOT:raise ValueError("New host boot requires separate closure revalidation")
    if root!=Path("/srv/chromium-ci/chromium-build") or root.resolve()!=root:raise ValueError("Unexpected root")
    src=root/"src";out=src/"out/amd64-release";arm=src/"out/arm64-release";dev=src.stat().st_dev
    pkg.health(boot);dir_ok(src,dev);dir_ok(src/"out",dev);dir_ok(arm,dev)
    arm_sha=check_arm(arm,dev)
    if digest(src/"build/config/gclient_args.gni")!=GCLIENT:raise ValueError("Shared GN input differs")
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="amd64-release-proof-") as tmp:
        t=Path(tmp);ev=t/"overlay";ev.mkdir()
        patches=sorted((repo/"patches/patches-159").glob("0*.patch"))
        if len(patches)!=43:raise ValueError("Expected 43 patch series")
        call(["bash",str(HERE/"verify_guarded_release_overlay_43.sh"),str(src),PIN,str(ev),"verify",*map(str,patches)])
        call([sys.executable,"-I","-B",str(HERE/"guarded_chip_transition.py"),"verify",str(src),str(arm),str(ev/"chip-transition-trees.txt")])
        boundary.exact_sources(src)
        target=verify_targets(src,boot,repo)
        llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install";gn=src/"buildtools/linux64/gn"
        cpus=output([sys.executable,"-I","-B",str(HERE/"verify_llvm_link_affinity.py"),str(llvm)],timeout=60).splitlines()[-1]
        if not re.fullmatch(r"[0-9]+,[0-9]+",cpus):raise ValueError("Unexpected compiler affinity")
        template=repo/"docs/amd64-release-args.gn"
        if output(["git","hash-object","--no-filters","--",str(template)])!="e4d41387ae35adab7f2333f54b1041db18b30306":raise ValueError("AMD64 args template differs")
        args=template.read_text().replace("@LLVM_HOST_INSTALL@",str(llvm))+"\nlinux_debian_pkg_xz_nthreads = 1\n"
        if args.count('target_cpu = "x64"')!=1:raise ValueError("Unexpected AMD64 args")
        for tool in ("fakeroot","dpkg","dpkg-deb","debchange","xz","ar","rpmbuild","rpm","rpm2cpio","readelf"):
            if not shutil.which(tool):raise ValueError("Missing prerequisite "+tool)
        if not Path("/usr/lib/rpm/find-requires").is_file():raise ValueError("Missing RPM dependency tool")
        if shutil.disk_usage(src).free<120*1024**3:raise ValueError("Insufficient free space")
        if phase=="configure" and not os.path.lexists(out):out.mkdir()
        dir_ok(out,dev)
        plan={"version":VERSION,"target":"amd64-release","pin":PIN,"overlay":TREE,"arch":"x64","jobs":2,"cpus":cpus,"args_sha256":sha(args.encode()),"target_inputs":target,"arm_packages_receipt_sha256":arm_sha,"output":str(out),"inode":out.stat().st_ino,"device":dev,"ninja_sha256":digest(Path("/usr/bin/ninja").resolve())}
        owner=out/OWNER
        if not os.path.lexists(owner) and (phase!="configure" or any(out.iterdir())):raise ValueError("Existing unowned output preserved")
        same_file(owner,canonical(plan),dev,phase=="configure")
        same_file(out/"args.gn",args.encode(),dev,phase=="configure")
        plan_sha=boundary.digest(owner,dev)
        print("stage=amd64-release-plan-verified sha256="+plan_sha,flush=True)
        pkg.health(boot)
        affinity=["nice","-n","19","ionice","-c3","taskset","-c",cpus]
        if phase=="configure":
            if os.path.lexists(out/GN):
                validate_gn(out,src,plan_sha,dev);print("stage=amd64-gn-already-verified",flush=True);return
            call(affinity+[str(gn),"gen",str(out)],cwd=src)
            wanted={"target_cpu":'target_cpu = "x64"',"is_official_build":"is_official_build = true","use_siso":"use_siso = false","use_thin_lto":"use_thin_lto = true","linux_debian_pkg_xz_nthreads":"linux_debian_pkg_xz_nthreads = 1"}
            effective={}
            for key,value in wanted.items():
                got=output([str(gn),"args",str(out),"--list="+key,"--short"],cwd=src,timeout=60)
                if got!=value:raise ValueError("Unexpected GN effective arg "+got)
                effective[key]=got
            got=output([str(gn),"args",str(out),"--list=is_cfi","--short"],cwd=src,timeout=60)
            if got not in {"is_cfi = true","is_cfi = false"}:raise ValueError("CFI arg not resolved")
            effective["is_cfi"]=got
            # Observe the actual GN Rust local/prebuilt route and native proc-macro
            # toolchain; do not alter the default Chromium Rust mode.
            for label in ("//build/rust/std/rules:std","//third_party/rust/serde_derive/v1:lib"):
                for what in ("outputs","rustflags"):
                    result=subprocess.run([str(gn),"desc",str(out),label,what,"--all-toolchains"],cwd=src,text=True,capture_output=True,timeout=60)
                    relevant=[line.strip() for line in result.stdout.splitlines() if "sysroot" in line or "--target" in line or "clang_" in line or ".rlib" in line or ".so" in line]
                    print("stage=amd64-gn-rust-graph "+json.dumps({"label":label,"field":what,"status":result.returncode,"evidence":relevant[:24]}),flush=True)
            if digest(src/"build/config/gclient_args.gni")!=GCLIENT:raise ValueError("Shared GN arg changed")
            r={"plan_sha256":plan_sha,"args_sha256":boundary.digest(out/"args.gn",dev),"build_ninja_sha256":boundary.digest(out/"build.ninja",dev),"toolchain_ninja_sha256":boundary.digest(out/"toolchain.ninja",dev),"gclient_args_sha256":GCLIENT,"effective_args":effective}
            print("stage=amd64-gn-verified receipt_sha256="+boundary.preserve(out/GN,r,dev),flush=True)
        else:
            gn_sha=validate_gn(out,src,plan_sha,dev)
            record={"plan_sha256":plan_sha,"gn_receipt_sha256":gn_sha,"version":VERSION}
            for name in boundary.SCRATCH:boundary.absent(out/name)
            chrome=out/"chrome"
            if phase=="build":
                for n in (*NAMES.values(),CHROME,FINAL,".antimony-amd64-deb-complete.json",".antimony-amd64-rpm-complete.json"):boundary.absent(out/n)
                recovered=quarantine_zero_link_inputs(out,dev)
                rust_recovered=quarantine_zero_rust_pair(out,dev)
                pkg.health(boot)
                call(affinity+["/usr/bin/ninja","-C",str(out),"-j2","-l8","chrome"],cwd=src)
                if recovered:
                    for relative in ZERO_LINK_INPUTS:
                        if boundary.regular(out/relative,dev).st_size<=0:raise ValueError("Recovered input remains empty: "+relative)
                    print("stage=amd64-zero-link-inputs-rebuilt count=9",flush=True)
                if rust_recovered:
                    for relative in ZERO_RUST_PAIR:
                        if boundary.regular(out/relative,dev).st_size<=0:
                            raise ValueError("Recovered Rust input remains empty: "+relative)
                    print("stage=amd64-zero-rust-pair-rebuilt count=2",flush=True)
                boundary.regular(chrome,dev)
                proof=boundary.preserve(out/CHROME,dict(record,chrome_sha256=x64(chrome)),dev)
                print("stage=amd64-chrome-build-verified receipt_sha256="+proof,flush=True)
            else:
                if receipt(out/CHROME,dev)!=dict(record,chrome_sha256=x64(chrome)):raise ValueError("Chrome completion proof differs")
                if phase in ("deb","rpm"):
                    for name in (out/NAMES[phase],out/f".antimony-amd64-{phase}-complete.json",out/FINAL):boundary.absent(name)
                    if phase=="rpm":
                        if receipt(out/".antimony-amd64-deb-complete.json",dev)!=dict(record,**package_record(out,"deb",dev)):raise ValueError("Earlier DEB differs")
                    else:boundary.absent(out/NAMES["rpm"])
                    env=os.environ.copy()
                    if phase=="deb":env.update(XZ_DEFAULTS="--memlimit-compress=4GiB",XZ_OPT="")
                    call(affinity+["/usr/bin/ninja","-C",str(out),"-j1","-l8","chrome/installer/linux:stable_"+phase],cwd=src,env=env)
                    for name in boundary.SCRATCH:boundary.absent(out/name)
                    proof=boundary.preserve(out/f".antimony-amd64-{phase}-complete.json",dict(record,**package_record(out,phase,dev)),dev)
                    print(f"stage=amd64-{phase}-build-verified receipt_sha256="+proof,flush=True)
                elif phase=="verify":
                    stripped=out/"chrome.stripped";boundary.regular(stripped,dev);inner_sha=x64(stripped,True)
                    result=dict(record,chrome_stripped_sha256=inner_sha,packages={})
                    for kind,fn in (("deb",pkg.inner_deb),("rpm",pkg.inner_rpm)):
                        r=package_record(out,kind,dev);path=out/r["package"]
                        if receipt(out/f".antimony-amd64-{kind}-complete.json",dev)!=dict(record,**r):raise ValueError("Package completion receipt differs")
                        if kind=="deb":
                            meta={k:output(["/usr/bin/dpkg-deb","-f",str(path),k],timeout=30) for k in ("Package","Version","Architecture")}
                            if meta!={"Package":"antimony-stable","Version":VERSION+"-1","Architecture":"amd64"}:raise ValueError("DEB metadata differs")
                        else:
                            raw=output(["/usr/bin/rpm","-qp","--qf","%{NAME}\t%{VERSION}\t%{RELEASE}\t%{ARCH}",str(path)],timeout=30).split("\t")
                            if raw!=["antimony-stable",VERSION,"1","x86_64"]:raise ValueError("RPM metadata differs")
                            meta=dict(zip(("name","version","release","arch"),raw))
                        inner=t/("chrome-"+kind);fn(path,inner)
                        if x64(inner,True)!=inner_sha or package_record(out,kind,dev)!=r:raise ValueError("Package inner binary or archive differs")
                        result["packages"][path.name]=dict(r,metadata=meta,inner_chrome_sha256=inner_sha)
                        inner.unlink()
                    print("stage=amd64-release-packages-verified "+json.dumps(result,sort_keys=True)+" receipt_sha256="+boundary.preserve(out/FINAL,result,dev),flush=True)
                else:raise ValueError("Invalid phase")
        if check_arm(arm,dev)!=arm_sha:raise ValueError("Verified ARM64 package evidence changed")
        pkg.health(boot)

if __name__=="__main__":
    phase,root,boot,repo=sys.argv[1:]
    if phase not in {"configure","build","deb","rpm","verify"}:raise SystemExit("invalid phase")
    main(phase,Path(root),boot,Path(repo))
