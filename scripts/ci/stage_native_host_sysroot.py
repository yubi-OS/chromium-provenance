#!/usr/bin/env python3
"""Stage the exact native LLVM ARM64 sysroot, at most three measured groups per run."""
import ctypes
import hashlib
import json
import os
import posixpath
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

MIB = 1024**2
DIGEST = "308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f"
GENERATION = "1714589974958986"
ARCHIVE_BYTES = 108470444
FILE_BYTES = 575515234
MEMBER_COUNT = 14725
FILE_COUNT = 12552
SYMLINK_COUNT = 729
DIR_COUNT = 1444
MAX_FILE = 28403328
GROUP_BYTES = 64*MIB
GROUP_ENTRIES = 12000
GROUPS_PER_JOB = 3
TARGET_NAME = "debian_bullseye_arm64_sysroot"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected redirect for pinned sysroot")

def health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot
            or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip() != "0"):
        raise ValueError("Host health changed")

def real_dir(p, dev, create=False, mode=0o755):
    if create and not os.path.lexists(p):
        p.mkdir(mode=mode)
    s = p.lstat()
    if (p.resolve(strict=True) != p or not stat.S_ISDIR(s.st_mode)
            or s.st_uid != os.getuid() or s.st_dev != dev):
        raise ValueError(f"Not an owned real same-device directory: {p}")
    return s

def link_safe(name, link):
    target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
    return bool(link) and not link.startswith("/") and target != ".." and not target.startswith("../")

def validate_members(archive):
    members = archive.getmembers()
    if len(members) != MEMBER_COUNT:
        raise ValueError("Unexpected pinned tar member count")
    names = set()
    total = files = symlinks = dirs = 0
    for m in members:
        raw = m.name
        name = posixpath.normpath(raw)
        if not raw or len(raw)>1024 or raw.startswith("/") or ".." in raw.split("/") or name in names:
            raise ValueError("Unsafe or duplicate member")
        names.add(name)
        if m.isfile():
            files += 1
            total += m.size
            if not 0 <= m.size <= MAX_FILE or total > FILE_BYTES or name == "." or name == "stamp":
                raise ValueError("Pinned file bound/name differs")
        elif m.isdir():
            dirs += 1
        elif m.issym():
            symlinks += 1
            if not link_safe(name, m.linkname) or name in (".","stamp"):
                raise ValueError("Unsafe archive symlink")
        else:
            raise ValueError("Unexpected archive metadata type")
    if (total,files,symlinks,dirs) != (FILE_BYTES,FILE_COUNT,SYMLINK_COUNT,DIR_COUNT):
        raise ValueError("Pinned archive inventory differs")
    return members

def download(pkg):
    url = ("https://storage.googleapis.com/download/storage/v1/b/chrome-linux-sysroot/o/"
           + DIGEST + "?alt=media&generation=" + GENERATION)
    h, total = hashlib.sha256(), 0
    with urllib.request.build_opener(NoRedirect).open(url, timeout=25) as response, pkg.open("xb") as out:
        if response.status != 200 or int(response.headers.get("Content-Length", "-1")) != ARCHIVE_BYTES:
            raise ValueError("Pinned compressed size/status differs")
        if response.headers.get("x-goog-generation",GENERATION) != GENERATION:
            raise ValueError("Pinned object generation differs")
        for block in iter(lambda: response.read(MIB//4), b""):
            total += len(block)
            if total > ARCHIVE_BYTES:
                raise ValueError("Pinned compressed byte budget exceeded")
            h.update(block)
            out.write(block)
    if total != ARCHIVE_BYTES or h.hexdigest() != DIGEST:
        raise ValueError("Pinned compressed checksum mismatch")

def hashfile(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def plan(tree):
    """Walk only validated extracted tmpfs tree; never follow symlink parents."""
    out = []
    files = total = links = 0
    for parent, dirs, names in os.walk(tree, topdown=True, followlinks=False):
        dirs.sort()
        names.sort()
        for n in sorted(dirs + names):
            p = Path(parent)/n
            rel = p.relative_to(tree).as_posix()
            s = p.lstat()
            mode = stat.S_IMODE(s.st_mode)
            if stat.S_ISLNK(s.st_mode):
                target = os.readlink(p)
                if not link_safe(rel,target):
                    raise ValueError("Extracted symlink escapes tree")
                out.append((rel,"link",0,mode,target))
                links += 1
            elif stat.S_ISDIR(s.st_mode):
                out.append((rel,"dir",0,mode,""))
            elif stat.S_ISREG(s.st_mode):
                out.append((rel,"file",s.st_size,mode,hashfile(p)))
                files += 1
                total += s.st_size
            else:
                raise ValueError("Unexpected extracted member")
    if (files,total,links)!=(FILE_COUNT,FILE_BYTES,SYMLINK_COUNT):
        raise ValueError("Extracted file/link inventory differs from exact tar")
    return sorted(out)

def groups(entries):
    group, size = [],0
    for e in entries:
        if e[2] > GROUP_BYTES:
            raise ValueError("Largest member exceeds chunk cap")
        if group and (size+e[2]>GROUP_BYTES or len(group)>=GROUP_ENTRIES):
            yield group
            group,size=[],0
        group.append(e);size+=e[2]
    if group:
        yield group

def place_noreplace(a,b):
    lib=ctypes.CDLL(None,use_errno=True)
    rename=lib.renameat2
    rename.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    rename.restype=ctypes.c_int
    if rename(-100,os.fsencode(a),-100,os.fsencode(b),1)!=0:
        err=ctypes.get_errno()
        raise OSError(err,os.strerror(err),str(b))

def receipt(p, content, dev):
    if not os.path.lexists(p):
        return False
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_size!=len(content.encode()) or p.read_text()!=content:
        raise ValueError("Existing receipt differs; preserve scratch")
    return True

def record(p, content, dev):
    if receipt(p,content,dev):
        return
    fd,name=tempfile.mkstemp(prefix=".receipt-",dir=p.parent)
    try:
        with os.fdopen(fd,"w") as f:
            f.write(content);f.flush();os.fsync(f.fileno())
        os.link(name,p,follow_symlinks=False)
    finally:
        os.unlink(name)

def safe_parent(root, name, dev):
    p=root
    for part in Path(name).parts[:-1]:
        p/=part
        real_dir(p,dev,create=True)
    return p/Path(name).name

class Pace:
    def __init__(self):
        self.started=time.monotonic()
        self.bytes=self.entries=0
    def data(self,n):
        self.bytes+=n
        time.sleep(max(0,self.bytes/(3*MIB)-(time.monotonic()-self.started)))
    def entry(self):
        self.entries+=1
        time.sleep(max(0,self.entries/500-(time.monotonic()-self.started)))

def put(tree,ready,e,dev,pace,tmp):
    name,kind,size,mode,identity=e
    target=safe_parent(ready,name,dev)
    pace.entry()
    if kind=="dir":
        real_dir(target,dev,create=True)
        # Set exact filtered directory mode after all children exist.
        return
    if os.path.lexists(target):
        st=target.lstat()
        if st.st_dev!=dev or st.st_uid!=os.getuid():
            raise ValueError("Unexpected staged entry ownership/device")
        if kind=="link" and stat.S_ISLNK(st.st_mode) and os.readlink(target)==identity:
            return
        if kind=="file" and stat.S_ISREG(st.st_mode) and st.st_size==size and stat.S_IMODE(st.st_mode)==mode and hashfile(target)==identity:
            return
        raise ValueError(f"Staged entry differs, preserved: {name}")
    if kind=="link":
        target.symlink_to(identity)
        return
    fd,temp=tempfile.mkstemp(prefix=".file-",dir=tmp)
    try:
        with os.fdopen(fd,"wb") as out,(tree/name).open("rb") as src:
            sent=0
            for block in iter(lambda:src.read(MIB//4),b""):
                sent+=len(block)
                if sent>size:
                    raise ValueError("Unexpected file length")
                pace.data(len(block))
                if out.write(block)!=len(block):
                    raise IOError("Short paced write")
        os.chmod(temp,mode)
        if sent!=size or hashfile(Path(temp))!=identity:
            raise ValueError("Paced file digest mismatch")
        os.link(temp,target,follow_symlinks=False)
    finally:
        os.unlink(temp)

def native_libc(directory):
    for rel in ("usr/lib/aarch64-linux-gnu/libc.so.6","lib/aarch64-linux-gnu/libc.so.6"):
        p=directory/rel
        if not p.is_file():
            continue
        resolved=p.resolve(strict=True)
        if not resolved.is_relative_to(directory):
            raise ValueError("libc sentinel escapes staged sysroot")
        with resolved.open("rb") as f:
            head=f.read(20)
        if len(head)==20 and head[:6]==b"\x7fELF\x02\x01" and int.from_bytes(head[18:20],"little")==183:
            return True
    return False

def run(root,boot):
    src=root/"src"
    dev=src.stat().st_dev
    real_dir(src,dev)
    script=src/"tools/clang/scripts/build.py"
    if script.resolve(strict=True)!=script or not script.is_file() or script.stat().st_dev!=dev:
        raise ValueError("Pinned build script path differs")
    sha=subprocess.check_output(["git","-C",str(src),"hash-object","--no-filters","--","tools/clang/scripts/build.py"]).decode().strip()
    if sha!="5f89b36301a9fa7bc689acea9a73a6d1fcc3b945":
        raise ValueError("Pinned LLVM build script differs")
    real_dir(src/"third_party",dev)
    parent=src/"third_party/llvm-build-tools"
    real_dir(parent,dev,create=True)
    target=parent/TARGET_NAME
    if os.path.lexists(target):
        raise ValueError("Existing native host sysroot preserved")
    if any(shutil.disk_usage(p).free<2*1024*MIB for p in (parent,Path("/dev/shm"))):
        raise ValueError("Insufficient measured scratch capacity")
    scratch=root/(".chromium-native-sysroot-stage-"+DIGEST)
    real_dir(scratch,dev,create=True,mode=0o700)
    if stat.S_IMODE(scratch.lstat().st_mode)!=0o700:
        raise ValueError("Scratch mode differs")
    ready=scratch/"ready"
    real_dir(ready,dev,create=True)
    health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="chromium-host-sysroot.") as temp:
        ram=Path(temp);pkg=ram/"archive";tree=ram/"tree";tree.mkdir()
        download(pkg)
        with tarfile.open(pkg,mode="r:*") as a:
            a.extractall(tree,members=validate_members(a),filter="data")
        if not native_libc(tree):
            raise ValueError("Expected AArch64 libc missing from verified archive")
        entries=plan(tree)
        batches=list(groups(entries))
        listing=hashlib.sha256(json.dumps(entries,separators=(",",":")).encode()).hexdigest()
        stamp=json.dumps({"archive":DIGEST,"generation":GENERATION,"listing":listing,"boot":boot,"parent_inode":parent.lstat().st_ino,"ready_inode":ready.lstat().st_ino},sort_keys=True)
        if not receipt(scratch/"plan.json",stamp,dev):
            if next(ready.iterdir(),None) is not None:
                raise ValueError("Unknown previous scratch data preserved")
            record(scratch/"plan.json",stamp,dev)
        todo=[]
        for i,batch in enumerate(batches):
            data=json.dumps({"plan":stamp,"group":i,"entries":len(batch),"bytes":sum(x[2] for x in batch)},sort_keys=True)
            if not receipt(scratch/f"done-{i:03}.json",data,dev):
                todo.append((i,batch,data))
        print(f"stage=native-host-sysroot-resume groups={len(batches)} remaining={len(todo)}",flush=True)
        pace=Pace()
        with tempfile.TemporaryDirectory(dir=scratch,prefix=".attempt-") as tmp:
            for i,batch,data in todo[:GROUPS_PER_JOB]:
                health(boot)
                for j,e in enumerate(batch):
                    if j%256==0:
                        health(boot)
                    put(tree,ready,e,dev,pace,Path(tmp))
                record(scratch/f"done-{i:03}.json",data,dev)
                print(f"stage=native-host-sysroot-group-verified group={i} entries={len(batch)} bytes={sum(x[2] for x in batch)}",flush=True)
        if todo:
            print(f"stage=native-host-sysroot-deferred remaining={max(0,len(todo)-GROUPS_PER_JOB)} paced_bytes={pace.bytes}",flush=True)
            return
        # Receipts are tied to the same boot and staging inode; do not recopy
        # or broadly rescan the SD. Final metadata only in a separate dispatch.
        for name,kind,size,mode,identity in reversed(entries):
            if kind=="dir":
                p=ready/name
                real_dir(p,dev)
                os.chmod(p,mode)
        record(ready/"stamp",DIGEST+"\n",dev)
        if not native_libc(ready):
            raise ValueError("Expected AArch64 libc absent from staged directory")
        health(boot)
        place_noreplace(ready,target)
        if not native_libc(target) or (target/"stamp").read_text()!=DIGEST+"\n":
            raise ValueError("Native sysroot placement sentinel differs")
        health(boot)
        print(f"stage=native-host-sysroot-placed-and-verified path={target} bytes={FILE_BYTES} generation={GENERATION} digest={DIGEST}",flush=True)

if __name__=="__main__":
    run(Path(sys.argv[1]),sys.argv[2])
