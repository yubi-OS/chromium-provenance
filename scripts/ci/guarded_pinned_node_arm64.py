#!/usr/bin/env python3
"""Stage Chromium's pinned native Node; preserve the prior official runtime and original distro alias."""
import hashlib
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import time

ARCHIVE_SHA="a06d42807fb500f7459e5f3fa6cb431447352826ee6f07e14adfeec58a1b3210"
ARCHIVE_SIZE=29724424
NODE_SHA="1d85dcfd413b46869a6b34072bdb91e429df128bf8c3381d2dbd57b0f29da225"
NODE_SIZE=118346488
HALF=59173244
PREVIOUS_SHA="3e53e5ff5eaa922f1b4308312d50da9091db62d40b87716ad36c60b347e7f984"
RATE=3*1024**2

def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def directory(p,dev,create=False):
    if not os.path.lexists(p):
        if not create:raise ValueError("Missing directory "+str(p))
        p.mkdir(mode=0o755)
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve(strict=True)!=p or s.st_uid!=os.getuid() or s.st_dev!=dev:
        raise ValueError("Unexpected directory "+str(p))

def regular(p,dev,size,expected,mode,nlink=1):
    s=p.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev
            or s.st_nlink!=nlink or s.st_size!=size or stat.S_IMODE(s.st_mode)!=mode
            or p.resolve(strict=True)!=p or sha(p)!=expected):
        raise ValueError("Existing nonmatching file preserved "+str(p))

def sync_dirs(paths):
    for p in paths:
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

def read_archive(archive):
    if archive.stat().st_size!=ARCHIVE_SIZE or sha(archive)!=ARCHIVE_SHA:
        raise ValueError("Official archive mismatch")
    key="node-v24.12.0-linux-arm64/bin/node"
    seen=[]
    with tarfile.open(archive,"r|xz") as tar:
        for m in tar:
            if m.name!=key:continue
            if seen or not m.isfile() or m.size!=NODE_SIZE:raise ValueError("Executable profile differs")
            with tar.extractfile(m) as inp:raw=inp.read(NODE_SIZE+1)
            seen.append(raw)
    if len(seen)!=1:raise ValueError("Official executable absent")
    raw=seen[0]
    if len(raw)!=NODE_SIZE or hashlib.sha256(raw).hexdigest()!=NODE_SHA or raw[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(raw[18:20],"little")!=183:
        raise ValueError("Official executable digest or architecture differs")
    return raw

def validate_prefix(p,raw,dev):
    s=p.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev
            or s.st_nlink!=1 or p.resolve(strict=True)!=p or s.st_size>len(raw)
            or stat.S_IMODE(s.st_mode) not in (0o644,0o755)):
        raise ValueError("Unexpected partial file preserved")
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        pos=0
        for b in iter(lambda:f.read(262144),b""):
            if b!=raw[pos:pos+len(b)]:raise ValueError("Existing partial prefix differs")
            pos+=len(b)
    if pos!=s.st_size:raise ValueError("Partial file changed")
    return pos

def stage(npm,archive,phase):
    raw=read_archive(archive)
    linux=npm/"linux";dev=linux.stat().st_dev
    directory(linux,dev)
    base=linux/"node-linux-arm64-v24.12.0";directory(base,dev,True)
    bin_dir=base/"bin";directory(bin_dir,dev,True)
    partial=bin_dir/".antimony-official-node-v24.12.0.partial"
    final=bin_dir/"node"
    if os.path.lexists(final):
        if os.path.lexists(partial):
            fs=final.lstat();ps=partial.lstat()
            if (fs.st_ino,fs.st_dev)!=(ps.st_ino,ps.st_dev):
                raise ValueError("Unexpected partial beside final executable preserved")
            regular(final,dev,NODE_SIZE,NODE_SHA,0o755,nlink=2)
            partial.unlink();sync_dirs({bin_dir})
        regular(final,dev,NODE_SIZE,NODE_SHA,0o755)
        print(f"stage=official-node-{phase}-verified state=already-complete bytes=0")
        return
    if not os.path.lexists(partial):
        if phase!="first":raise ValueError("Start first chunk before second")
        fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
        os.close(fd);sync_dirs({bin_dir,base,linux})
    start=validate_prefix(partial,raw,dev)
    if phase=="first":
        end=HALF
        if start>end:raise ValueError("First stage already surpassed; dispatch second")
    elif phase=="second":
        end=NODE_SIZE
        if start<HALF:raise ValueError("First chunk incomplete")
    else:raise ValueError("Unexpected stage")
    if end-start>65*1024**2:raise ValueError("Write budget exceeds limit")
    fd=os.open(partial,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW)
    begin=time.monotonic()
    with os.fdopen(fd,"wb") as f:
        if os.fstat(f.fileno()).st_size!=start:raise ValueError("Partial changed before append")
        pos=start
        while pos<end:
            block=raw[pos:min(pos+131072,end)]
            f.write(block);pos+=len(block)
            time.sleep(max(0,(pos-start)/RATE-(time.monotonic()-begin)))
        f.flush();os.fsync(f.fileno())
    if validate_prefix(partial,raw,dev)!=end:raise ValueError("Appended prefix differs")
    if phase=="second":
        if sha(partial)!=NODE_SHA:raise ValueError("Full official binary differs")
        os.chmod(partial,0o755)
        os.link(partial,final,follow_symlinks=False)
        partial.unlink()
        sync_dirs({bin_dir,base,linux})
        regular(final,dev,NODE_SIZE,NODE_SHA,0o755)
    print(f"stage=official-node-{phase}-verified state=staged bytes={end-start} prefix_bytes={end}")

def old_and_new(npm):
    old=npm/"linux/node-linux-x64/bin/node"
    native=npm/"linux/node-linux-arm64-v24.12.0/bin/node"
    dev=npm.stat().st_dev
    directory(old.parent,dev)
    regular(native,dev,NODE_SIZE,NODE_SHA,0o755)
    if not old.is_symlink():raise ValueError("Existing Node executable is not the known alias")
    return old,native

def promote(npm):
    old,native=old_and_new(npm)
    backup=old.with_name("node.antimony-original-official-v24.19.0")
    target=os.path.relpath(native,old.parent)
    if old.resolve(strict=True)==native:
        if not backup.is_symlink() or backup.resolve(strict=True)!=(npm/"linux/node-linux-arm64/bin/node") or sha(backup)!=PREVIOUS_SHA:
            raise ValueError("Prior official alias missing")
        print("stage=official-node-alias-verified state=already-native")
        return
    if old.resolve(strict=True)!=(npm/"linux/node-linux-arm64/bin/node") or sha(old)!=PREVIOUS_SHA:
        raise ValueError("Existing Node alias no longer matches the prior verified official binary")
    original=os.readlink(old)
    if os.path.lexists(backup):
        if not backup.is_symlink() or os.readlink(backup)!=original:raise ValueError("Backup conflict preserved")
    else:os.symlink(original,backup)
    # Atomic replacement of exactly the verified build-only symlink, with
    # its original text retained. Never edit the previous binary.
    with tempfile.TemporaryDirectory(prefix=".antimony-node-alias-",dir=old.parent) as td:
        candidate=Path(td)/"alias"
        # A relative target would be relative to td, not old.parent, while
        # the symlink is in the temporary directory. Verify after rename.
        os.symlink(target,candidate)
        if not old.is_symlink() or os.readlink(old)!=original or sha(old)!=PREVIOUS_SHA:
            raise ValueError("Existing Node alias changed")
        os.replace(candidate,old)
    sync_dirs({old.parent})
    if not old.is_symlink() or old.resolve(strict=True)!=native or sha(old)!=NODE_SHA:
        raise ValueError("Native alias not verified")
    print("stage=official-node-alias-verified state=switched preserved_original="+backup.name)

def rollback(npm):
    old,native=old_and_new(npm)
    backup=old.with_name("node.antimony-original-official-v24.19.0")
    if old.resolve(strict=True)!=native or not backup.is_symlink() or backup.resolve(strict=True)!=(npm/"linux/node-linux-arm64/bin/node") or sha(backup)!=PREVIOUS_SHA:
        raise ValueError("Rollback alias identity differs; preserve paths")
    with tempfile.TemporaryDirectory(prefix=".antimony-node-rollback-",dir=old.parent) as td:
        candidate=Path(td)/"alias"
        os.symlink(os.readlink(backup),candidate)
        if old.resolve(strict=True)!=native:raise ValueError("Alias changed before rollback")
        os.replace(candidate,old)
    sync_dirs({old.parent})
    if old.resolve(strict=True)!=(npm/"linux/node-linux-arm64/bin/node") or sha(old)!=PREVIOUS_SHA:
        raise ValueError("Rollback did not verify")
    print("stage=official-node-alias-rollback-verified")


def main():
    phase,npmarg,*rest=sys.argv[1:]
    npm=Path(npmarg)
    if phase in ("first","second"):
        stage(npm,Path(rest[0]),phase)
    elif phase=="promote":promote(npm)
    elif phase=="rollback":rollback(npm)
    else:raise ValueError("Unexpected stage")

if __name__=="__main__":main()
