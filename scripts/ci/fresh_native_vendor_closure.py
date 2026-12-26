#!/usr/bin/env python3
"""Fresh native vendor closure: verify content on a new boot, never fabricate placement receipts."""
import hashlib,importlib.util,json,os,re,stat,sys,tomllib,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("vendor_base",HERE/"finalize_native_vendor.py")
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
ORIGIN="fresh-origin.json"
SCHEMA="fresh-vendor-reclosure-v1"
def canonical(x):return (json.dumps(x,sort_keys=True,separators=(",",":"))+"\n").encode()
def content_index(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def boot_id(value):
    if not isinstance(value,str) or not re.fullmatch("[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}",value):
        raise ValueError("Invalid origin boot")
    return value
def context(root,boot):
    base.health(boot)
    src=root/"src";rust=src/"third_party/rust-src";inter=src/"third_party/rust-toolchain-intermediate";dev=inter.stat().st_dev
    control=inter/".native-vendor-control";vendor=inter/"native-vendor"
    for p in (src,rust,rust/"library",inter,control,vendor):base.realdir(p,dev)
    expected={"map_sha256":base.MAP,"lock_sha256":base.LOCK,"device":dev,
              "vendor_inode":vendor.stat().st_ino,"control_inode":control.stat().st_ino}
    if base.jsonfile(control/"owner.json",dev)!=expected:raise ValueError("Existing native vendor owner differs")
    return src,rust,inter,control,vendor,dev

def origin(control,vendor,dev):
    ptr=base.jsonfile(control/ORIGIN,dev);ob=boot_id(ptr.get("origin_boot"))
    if ptr.get("schema")!=1 or ptr.get("owner_sha256")!=base.digest(control/"owner.json"):
        raise ValueError("Fresh vendor origin owner differs")
    source=control/f"closure-{ob}.json";raw=base.file(source,dev)
    if hashlib.sha256(raw).hexdigest()!=ptr.get("closure_sha256"):
        raise ValueError("Original verified vendor closure differs")
    old=json.loads(raw)
    if (old.get("boot")!=ob or old.get("map_sha256")!=base.MAP or old.get("lock_sha256")!=base.LOCK
        or old.get("vendor")!=str(vendor) or old.get("packages")!=1623 or old.get("library_packages")!=31
        or set(old.get("completion_receipts",{}))!={str(i) for i in range(26)}|{"git"}):
        raise ValueError("Original vendor closure identity differs")
    return ptr,old

def compare_revalidation(current,ptr,old,boot):
    if boot==ptr["origin_boot"]:
        if current!=old:raise ValueError("Original boot vendor closure differs")
    else:
        immutable=("map_sha256","lock_sha256","vendor","packages","library_packages","completion_receipts",
                   "package_checksum_index_sha256","library_checksum_index_sha256")
        if (current.get("schema")!=SCHEMA or current.get("boot")!=boot
            or current.get("completion_origin_boot")!=ptr["origin_boot"]
            or current.get("origin_closure_sha256")!=ptr["closure_sha256"]
            or any(current.get(k)!=old.get(k) for k in immutable)
            or current.get("verified_registry_files",0)<1 or current.get("verified_library_files",0)<1):
            raise ValueError("Fresh reboot closure evidence differs")
        if set(current.get("config_hashes",{}))!=set(old["config_hashes"]):
            raise ValueError("Revalidated config inventory differs")
    return ptr["origin_boot"]

def verify_groups(control,assets,old,origin_boot,dev,boot):
    profiles={str(w["batch"]):w for w in assets["registry"]};profiles["git"]=assets["git"]
    if set(profiles)!=set(old["completion_receipts"]):raise ValueError("Native placement profile set differs")
    for profile,w in sorted(profiles.items()):
        batch=control/("batch-"+profile);base.realdir(batch,dev)
        payload=batch/"payload";p=base.realdir(payload,dev)
        if any(payload.iterdir()):raise ValueError("Unplaced vendor payload remains")
        if base.jsonfile(batch/"plan.json",dev)!={"map":base.MAP,"tar":w["tar_sha256"],"inode":p.st_ino,"device":dev,"profile":profile}:
            raise ValueError("Native placement owner differs")
        path=batch/f"complete-{origin_boot}.json";r=base.jsonfile(path,dev)
        expected={"profile":profile,"tar":w["tar_sha256"],"packages":w["packages"],"files":w["files"],"bytes":w["bytes"],"boot":origin_boot,"groups":r.get("groups")}
        if r!=expected or not isinstance(r["groups"],int) or not 0<r["groups"]<=10000 or base.digest(path)!=old["completion_receipts"][profile]:
            raise ValueError("Original completion receipt differs")
        total=count=0
        for i in range(r["groups"]):
            g=base.jsonfile(batch/f"group-{i:03d}-{origin_boot}.json",dev)
            if (g["profile"],g["tar"],g["index"],g["boot"])!=(profile,w["tar_sha256"],i,origin_boot) or not re.fullmatch("[a-f0-9]{64}",g["group_sha256"]):
                raise ValueError("Original group receipt differs")
            total+=g["bytes"];count+=g["files"]
        if (total,count)!=(r["bytes"],r["files"]):raise ValueError("Original group totals differ")
        base.health(boot)

def revalidate(root,lockpath,mappath,boot):
    src,rust,inter,control,vendor,dev=context(root,boot)
    ptr,old=origin(control,vendor,dev)
    path=control/f"closure-{boot}.json"
    if os.path.lexists(path):
        compare_revalidation(base.jsonfile(path,dev),ptr,old,boot)
        return
    # Check the real original receipts, not newly minted copies with a changed boot ID.
    l=lockpath.read_bytes();a=mappath.read_bytes()
    if hashlib.sha256(l).hexdigest()!=base.LOCK or hashlib.sha256(a).hexdigest()!=base.MAP:raise ValueError("Locked vendor manifests differ")
    lock=json.loads(l);assets=json.loads(a);verify_groups(control,assets,old,ptr["origin_boot"],dev,boot)
    packages={f"{p['name']}-{p['version']}":p['checksum'] for p in lock['registry']}
    if len(packages)!=1622:raise ValueError("Registry set differs")
    packages["rust_team_data-1.0.0"]=None
    lib=rust/"library";stdlib=lib/"vendor";base.realdir(stdlib,dev)
    liblock=base.stdlib_lockfile(lib/"Cargo.lock",dev)
    if base.blob(liblock)!=base.STDLIB_LOCK_BLOB:raise ValueError("Stdlib Cargo lock differs")
    library={f"{p['name']}-{p['version']}":p['checksum'] for p in tomllib.loads(liblock.decode())['package'] if p.get('source')=='registry+https://github.com/rust-lang/crates.io-index'}
    if len(library)!=31 or {p.name for p in vendor.iterdir()}!=set(packages) or {p.name for p in stdlib.iterdir()}!=set(library):
        raise ValueError("Vendor package inventory differs")
    # Read every locked file (not only checksum JSON) on the new boot. The
    # immutable reader accepts only known files in the verified tree and
    # never edits bootstrap-created hardlinks. Pace one file at a time.
    start=time.monotonic();read_bytes=0;original=base.immutable_stdlib_read
    def paced(p,dev,root,metrics,limit=16*1024**2):
        nonlocal read_bytes
        raw=original(p,dev,root,metrics,limit)
        read_bytes+=len(raw)
        time.sleep(max(0,read_bytes/(3*1024**2)-(time.monotonic()-start)))
        return raw
    base.immutable_stdlib_read=paced
    try:
        def validate(packages,root):
            metrics={"files":0,"hardlinked":0};hashes={}
            for n,h in sorted(packages.items()):
                hashes[n]=base.package_check(root/n,h,dev,True,root,metrics)
                base.health(boot)
            return hashes,metrics
        registry_hashes,rm=validate(packages,vendor)
        library_hashes,lm=validate(library,stdlib)
    finally:base.immutable_stdlib_read=original
    if (content_index(registry_hashes)!=old["package_checksum_index_sha256"]
        or content_index(library_hashes)!=old["library_checksum_index_sha256"]):
        raise ValueError("Actual vendor checksum index differs from origin")
    # Use the already reviewed canonical offline config semantics, including
    # only the known bootstrap leaf variant. No configuration is rewritten.
    link=rust/"vendor"
    if not link.is_symlink() or os.readlink(link)!=str(vendor) or link.resolve()!=vendor:
        raise ValueError("Native vendor link differs")
    helper_path=HERE/"fresh_native_rust_b.py"
    helper_spec=importlib.util.spec_from_file_location("fresh_rust_config",helper_path)
    helper=importlib.util.module_from_spec(helper_spec);helper_spec.loader.exec_module(helper)
    canonical_configs=helper.offline_configs(rust,dev,old["config_hashes"])
    if canonical_configs!=old["config_hashes"]:raise ValueError("Original canonical offline config differs")
    metrics={"files":0,"hardlinked":0}
    actual_configs={name:hashlib.sha256(original(Path(name),dev,rust,metrics)).hexdigest() for name in canonical_configs}
    fresh=dict(old,boot=boot,schema=SCHEMA,completion_origin_boot=ptr["origin_boot"],
               origin_closure_sha256=ptr["closure_sha256"],config_hashes=actual_configs,
               verified_registry_files=rm["files"],verified_library_files=lm["files"])
    base.health(boot);base.put(path,canonical(fresh),dev)
    print("stage=fresh-vendor-reclosure-verified "+json.dumps({"boot":boot,"origin":ptr["origin_boot"],"files":rm["files"]+lm["files"],"read_bytes":read_bytes},sort_keys=True),flush=True)

def ensure(root,lockpath,mappath,boot):
    src,rust,inter,control,vendor,dev=context(root,boot)
    if not os.path.lexists(control/ORIGIN):
        if os.path.lexists(inter/".antimony-rust-b-owner.json") or os.path.lexists(inter/".antimony-rust-b-native-cargo-owner.json"):
            raise ValueError("Missing fresh original closure; existing toolchain preserved")
        base.main(root,lockpath,mappath,boot)
        p=control/f"closure-{boot}.json"
        ptr={"schema":1,"origin_boot":boot_id(boot),"closure_sha256":base.digest(p),"owner_sha256":base.digest(control/"owner.json")}
        base.put(control/ORIGIN,canonical(ptr),dev)
    else:revalidate(root,lockpath,mappath,boot)
if __name__=="__main__":
    ensure(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
