#!/usr/bin/env python3
"""Verify and stage the pinned AMD64 sysroot, retaining an exact tree receipt."""
import hashlib, importlib.util, json, os, posixpath, shutil, stat, sys, tarfile, tempfile
from pathlib import Path

spec=importlib.util.spec_from_file_location("sysroot_base",Path(__file__).resolve().with_name("guarded_amd64_sysroot.py"))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
RECEIPT=".antimony-amd64-sysroot.json"
def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":")).encode()
def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def own(path,dev):
    st=path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or path.resolve()!=path:
        raise ValueError("Unexpected sysroot directory "+str(path))
    return st
def tree(root):
    """Bounded complete inventory, no following links. Identity is independent of placement."""
    dev=root.stat().st_dev;own(root,dev);rows={};total=0
    for directory,dirs,files in os.walk(root,followlinks=False):
        parent=Path(directory);own(parent,dev)
        for n in sorted(dirs+files):
            p=parent/n;rel=p.relative_to(root).as_posix()
            if rel==RECEIPT:continue
            st=p.lstat()
            if st.st_uid!=os.getuid() or st.st_dev!=dev or len(rel)>1024:
                raise ValueError("Unexpected sysroot member metadata")
            if stat.S_ISLNK(st.st_mode):
                link=os.readlink(p)
                norm=posixpath.normpath(posixpath.join(posixpath.dirname(rel),link))
                if link.startswith("/") or norm==".." or norm.startswith("../") or not p.resolve(strict=False).is_relative_to(root):
                    raise ValueError("Sysroot link escapes")
                rows[rel]={"link":link}
            elif stat.S_ISDIR(st.st_mode):rows[rel]={"directory":True,"mode":stat.S_IMODE(st.st_mode)}
            elif stat.S_ISREG(st.st_mode):
                total+=st.st_size
                if st.st_size>base.CAP_MEMBER or total>base.CAP_FILES:
                    raise ValueError("Sysroot file bound exceeded")
                rows[rel]={"mode":stat.S_IMODE(st.st_mode),"size":st.st_size,"sha256":digest(p)}
            else:raise ValueError("Unexpected sysroot member type")
            if len(rows)>base.CAP_COUNT:raise ValueError("Sysroot count bound exceeded")
    if not base.has_amd64_libc(root):raise ValueError("AMD64 libc sentinel absent")
    return {"rows":len(rows),"regular_bytes":total,"tree_sha256":hashlib.sha256(canonical(rows)).hexdigest()}

def record(path,generation,size,profile,inventory):
    st=own(path,path.stat().st_dev)
    return {"schema":1,"archive_sha256":base.DIGEST,"generation":generation,"archive_bytes":size,
            "profile":profile,"tree":inventory,"device":st.st_dev,"inode":st.st_ino}

def verify(target,boot):
    base.check_health(boot)
    st=own(target,target.stat().st_dev);p=target/RECEIPT;s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=st.st_dev or s.st_nlink!=1 or s.st_size>4096:
        raise ValueError("Unexpected sysroot receipt")
    r=json.loads(p.read_bytes());profile=r.get("profile",{})
    if (r.get("schema")!=1 or r.get("archive_sha256")!=base.DIGEST or r.get("device")!=st.st_dev or r.get("inode")!=st.st_ino
        or not str(r.get("generation","")).isdigit() or not 0<r.get("archive_bytes",0)<=base.CAP_ARCHIVE
        or set(profile)!={"member_count","file_bytes","largest"} or not 0<profile["member_count"]<=base.CAP_COUNT
        or not 0<profile["file_bytes"]<=base.CAP_FILES or not 0<profile["largest"]<=base.CAP_MEMBER
        or tree(target)!=r.get("tree")):
        raise ValueError("Fresh sysroot tree receipt differs")
    base.check_health(boot);return r

def stage(parent,boot):
    dev=parent.stat().st_dev;own(parent,dev);target=parent/"debian_bullseye_amd64-sysroot"
    generation=os.environ["GENERATION"];size=int(os.environ["ARCHIVE_BYTES"])
    profile={k:int(os.environ[k.upper()]) for k in ("member_count","file_bytes","largest")}
    if (len(generation)!=16 or not generation.isdigit() or not 0<size<=base.CAP_ARCHIVE
        or not 0<profile["member_count"]<=base.CAP_COUNT or not 0<profile["file_bytes"]<=base.CAP_FILES
        or not 0<profile["largest"]<=base.CAP_MEMBER):
        raise ValueError("Hosted archive profile outside bounds")
    if os.path.lexists(target):
        own(target,dev)
        if os.path.lexists(target/RECEIPT):
            r=verify(target,boot)
            if (r["generation"],r["archive_bytes"],r["profile"])!=(generation,size,profile):
                raise ValueError("Existing owned sysroot differs from hosted profile")
            print("stage=fresh-amd64-sysroot-reused",flush=True);return
        # A normal gclient sync may already have materialized this target. Only
        # a complete byte/metadata match against the pinned archive is admissible.
    required=profile["file_bytes"]+size+128*base.MIB
    if any(shutil.disk_usage(p).free<required for p in (parent,Path("/dev/shm"))):
        raise ValueError("Insufficient sysroot stage capacity")
    base.check_health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="fresh-amd64-sysroot-") as scratch:
        ram=Path(scratch);archive=ram/"archive";unpacked=ram/"unpacked";unpacked.mkdir()
        base.download(archive,generation,size)
        with tarfile.open(archive,mode="r:*") as tar:
            members,actual=base.verified_tar_members(tar)
            if actual!=profile:raise ValueError("Hosted archive profile differs")
            tar.extractall(unpacked,members=members,filter="data")
        if os.path.lexists(unpacked/RECEIPT):raise ValueError("Unexpected archive receipt")
        expected=tree(unpacked)
        def seal(p):
            if tree(p)!=expected:raise ValueError("Sysroot content differs from pinned unpacked archive")
            base.check_health(boot)
            r=record(p,generation,size,profile,expected)
            with (p/RECEIPT).open("xb") as f:f.write(canonical(r)+b"\n");f.flush();os.fsync(f.fileno())
        if os.path.lexists(target):
            seal(target)
        else:
            with tempfile.TemporaryDirectory(dir=parent,prefix=".fresh-amd64-sysroot-") as td:
                ready=Path(td)/"ready";base.paced_copy(unpacked,ready,profile["file_bytes"])
                seal(ready);base.place_noreplace(ready,target)
        verify(target,boot)
    print("stage=fresh-amd64-sysroot-verified tree_sha256="+expected["tree_sha256"],flush=True)
if __name__=="__main__":
    action,path,boot=sys.argv[1:]
    if action=="stage":stage(Path(path),boot)
    elif action=="verify":print(json.dumps(verify(Path(path),boot),sort_keys=True))
    else:raise ValueError("Unknown fresh sysroot action")
