#!/usr/bin/env python3
"""Fresh AMD64 Antimony cross-release with exact current ARM64/target receipts."""
import hashlib,importlib.util,json,os,re,shlex,shutil,stat,subprocess,sys,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
def local(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+".py"));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
boundary=local("guarded_release_package_boundary")
pkg=local("verify_guarded_arm64_packages")
VERSION="159.0.8154.112"
PIN="320e043c27115e490236803d38a3bac84239eff5"
TREE="4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1"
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
def validate_gn(out,src,plan_sha,dev,gclient_sha):
    r=receipt(out/GN,dev)
    if r["plan_sha256"]!=plan_sha:raise ValueError("GN owner mismatch")
    for key,name in (("args_sha256","args.gn"),("build_ninja_sha256","build.ninja"),("toolchain_ninja_sha256","toolchain.ninja")):
        if boundary.digest(out/name,dev)!=r[key]:raise ValueError("GN output differs: "+name)
    if digest(src/"build/config/gclient_args.gni")!=r["gclient_args_sha256"] or r["gclient_args_sha256"]!=gclient_sha:raise ValueError("Shared GN configuration differs")
    return boundary.digest(out/GN,dev)
def check_arm(arm,dev):
    """Validate the actual fresh native release, never a historic package hash."""
    root=arm.parents[2];src=root/"src";owner=receipt(arm/".antimony-arm64-release-owner.json",dev)
    boundary_row=boundary.base(arm,dev)
    proof_path=arm/".antimony-arm64-packages-verified.json";r=receipt(proof_path,dev)
    if owner.get("toolchain",{}).get("schema")!="fresh-native-seal-v1" or r.get("version")!=VERSION or any(r.get(k)!=v for k,v in boundary_row.items()):
        raise ValueError("Fresh ARM package receipt/owner differs")
    package_set,_=local("antimony_release_receipts").records(root,"arm64",verify_hashes=True)
    built_path=arm/".antimony-arm64-release-build-complete.json";built=receipt(built_path,dev)
    if r.get("build_receipt_sha256")!=boundary.digest(built_path,dev) or any(built.get(k)!=v for k,v in boundary_row.items()):
        raise ValueError("ARM package completion evidence differs")
    if built.get("packages")!={n:{"bytes":v["bytes"],"sha256":v["sha256"]} for n,v in package_set.items()}:
        raise ValueError("ARM built package inventory differs")
    gn=receipt(arm/".antimony-arm64-gn-verified.json",dev)
    for key,name in (("args_sha256","args.gn"),("build_ninja_sha256","build.ninja"),("toolchain_ninja_sha256","toolchain.ninja")):
        if boundary.digest(arm/name,dev)!=gn.get(key):raise ValueError("ARM generated GN input differs: "+name)
    gclient=boundary.digest(src/"build/config/gclient_args.gni",dev)
    if gn.get("gclient_args_sha256")!=gclient:raise ValueError("ARM shared GN configuration differs")
    stripped=arm/"chrome.stripped";boundary.regular(stripped,dev)
    if pkg.check_elf(stripped)!=next(iter(package_set.values()))["inner"]:
        raise ValueError("ARM package inner browser differs from sealed stripped output")
    return {"receipt_sha256":boundary.digest(proof_path,dev),"gclient_sha256":gclient,"toolchain":owner["toolchain"]}

def verify_targets(src,boot,arm):
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install"
    rust=src/"third_party/rust-toolchain/lib/rustlib/x86_64-unknown-linux-gnu";dev=src.stat().st_dev
    std=local("fresh_amd64_rust_std")
    raw=std.native_seal(src,boot)
    native=json.loads(raw.splitlines()[-1])
    if native!=arm["toolchain"]:raise ValueError("Fresh native seal differs from completed ARM release")
    target=std.verify(src,boot,raw)
    c=receipt(llvm/".antimony-clang-resource-amd64.json",dev)
    libcdir=src/"build/linux/debian_bullseye_amd64-sysroot";dir_ok(libcdir,dev)
    options=[libcdir/"lib/x86_64-linux-gnu/libc.so.6",libcdir/"usr/lib/x86_64-linux-gnu/libc.so.6"]
    libc=next((p.resolve(strict=True) for p in options if p.is_file()),None)
    if libc is None or not libc.is_relative_to(libcdir):raise ValueError("Target sysroot libc absent or escapes")
    libc_sha=x64(libc);seal_sha=sha(raw)
    if seal_sha!=target.get("arm64_seal_sha256") or seal_sha!=c.get("arm64_toolchain_seal_sha256"):
        raise ValueError("Target compiler receipt chain differs")
    return {"llvm_sha256":boundary.digest(llvm/".antimony-clang-resource-amd64.json",dev),
            "rust_std_sha256":boundary.digest(rust/".antimony-amd64-std.json",dev),"native_toolchain_seal_sha256":seal_sha,
            "sysroot_receipt_sha256":boundary.digest(libcdir/".antimony-amd64-sysroot.json",dev),
            "sysroot_libc_sha256":libc_sha}

def main(phase,root,boot,repo):
    if root!=Path("/srv/chromium-ci/chromium-build") or root.resolve()!=root:raise ValueError("Unexpected root")
    src=root/"src";out=src/"out/amd64-release";arm=src/"out/arm64-release";dev=src.stat().st_dev
    pkg.health(boot);dir_ok(src,dev);dir_ok(src/"out",dev);dir_ok(arm,dev)
    arm_proof=check_arm(arm,dev)
    arm_sha=arm_proof['receipt_sha256'];gclient_sha=arm_proof['gclient_sha256']
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="amd64-release-proof-") as tmp:
        t=Path(tmp);ev=t/"overlay";ev.mkdir()
        patches=sorted((repo/"patches/patches-159").glob("0*.patch"))
        if len(patches)!=43:raise ValueError("Expected 43 patch series")
        call(["bash",str(HERE/"verify_guarded_release_overlay_43.sh"),str(src),PIN,str(ev),"fresh",*map(str,patches)])
        boundary.exact_sources(src)
        target=verify_targets(src,boot,arm_proof)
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
        plan={"schema":"fresh-amd64-release-v1","version":VERSION,"target":"amd64-release","pin":PIN,"overlay":TREE,"arch":"x64","jobs":2,"cpus":cpus,"args_sha256":sha(args.encode()),"target_inputs":target,"arm_packages_receipt_sha256":arm_sha,"gclient_args_sha256":gclient_sha,"output":str(out),"inode":out.stat().st_ino,"device":dev,"ninja_sha256":digest(Path("/usr/bin/ninja").resolve())}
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
                validate_gn(out,src,plan_sha,dev,gclient_sha);print("stage=amd64-gn-already-verified",flush=True);return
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
            if digest(src/"build/config/gclient_args.gni")!=gclient_sha:raise ValueError("Shared GN arg changed")
            r={"plan_sha256":plan_sha,"args_sha256":boundary.digest(out/"args.gn",dev),"build_ninja_sha256":boundary.digest(out/"build.ninja",dev),"toolchain_ninja_sha256":boundary.digest(out/"toolchain.ninja",dev),"gclient_args_sha256":gclient_sha,"effective_args":effective}
            print("stage=amd64-gn-verified receipt_sha256="+boundary.preserve(out/GN,r,dev),flush=True)
        else:
            gn_sha=validate_gn(out,src,plan_sha,dev,gclient_sha)
            record={"plan_sha256":plan_sha,"gn_receipt_sha256":gn_sha,"version":VERSION}
            for name in boundary.SCRATCH:boundary.absent(out/name)
            chrome=out/"chrome"
            if phase=="build":
                if os.path.lexists(out/CHROME):
                    boundary.regular(chrome,dev)
                    if receipt(out/CHROME,dev)!=dict(record,chrome_sha256=x64(chrome)):raise ValueError("Completed Chrome bytes differ")
                    print("stage=fresh-amd64-chrome-reused",flush=True);return
                for n in (*NAMES.values(),CHROME,FINAL,".antimony-amd64-deb-complete.json",".antimony-amd64-rpm-complete.json"):boundary.absent(out/n)
                pkg.health(boot)
                call(affinity+["/usr/bin/ninja","-C",str(out),"-j2","-l8","chrome"],cwd=src)
                boundary.regular(chrome,dev)
                proof=boundary.preserve(out/CHROME,dict(record,chrome_sha256=x64(chrome)),dev)
                print("stage=amd64-chrome-build-verified receipt_sha256="+proof,flush=True)
            else:
                boundary.regular(chrome,dev)
                if receipt(out/CHROME,dev)!=dict(record,chrome_sha256=x64(chrome)):raise ValueError("Chrome completion proof differs")
                if phase in ("deb","rpm"):
                    if os.path.lexists(out/f".antimony-amd64-{phase}-complete.json"):
                        if receipt(out/f".antimony-amd64-{phase}-complete.json",dev)!=dict(record,**package_record(out,phase,dev)):
                            raise ValueError("Completed package bytes differ")
                        if phase=="rpm" and receipt(out/".antimony-amd64-deb-complete.json",dev)!=dict(record,**package_record(out,"deb",dev)):
                            raise ValueError("Earlier DEB differs")
                        print("stage=fresh-amd64-"+phase+"-reused",flush=True);return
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
        if check_arm(arm,dev)!=arm_proof:raise ValueError("Verified ARM64 package evidence changed")
        if verify_targets(src,boot,arm_proof)!=target:raise ValueError("Native or AMD64 target inputs changed")
        pkg.health(boot)

if __name__=="__main__":
    phase,root,boot,repo=sys.argv[1:]
    if phase not in {"configure","build","deb","rpm","verify"}:raise SystemExit("invalid phase")
    main(phase,Path(root),boot,Path(repo))
