#!/usr/bin/env python3
"""Place exact DevTools esbuild and npm closure without replacing existing files."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import stat
import sys
import tarfile
import tempfile
import time
import zipfile

NODE_SHA = "c67f72622077f8d20a0d641e63f95772120577b846ace3e3d434db9f13188350"
NODE_SIZE = 25471299
ES_SHA = "458a932e89229d9f48dea5ccf117fde862fa8e4e6a59a4a5891bf856f6c445cf"
ES_BIN_SHA = "6e8da153ce19bf41634fadbb1184ab52fc5f7fb65699852c41bf1006960d41432"
RATE = 3 * 1024**2
QUARTERS = (44968063,15670538,20542250,53209687)


def digest(f):
    return hashlib.file_digest(f,"sha256").hexdigest()


def check_archive(p,size,sha):
    if p.stat().st_size!=size:raise ValueError("Archive size differs")
    with p.open("rb") as f:
        if digest(f)!=sha:raise ValueError("Archive hash differs")


def directory(p,dev,create=False):
    if not os.path.lexists(p):
        if not create:raise ValueError("Missing directory "+str(p))
        p.mkdir(mode=0o755)
    s=p.lstat()
    if (not stat.S_ISDIR(s.st_mode) or p.resolve(strict=True)!=p
            or s.st_uid!=os.getuid() or s.st_dev!=dev):
        raise ValueError("Directory boundary differs "+str(p))


def parents(base,p,dev,create):
    for d in reversed(p.parents):
        if d==base or base in d.parents:
            directory(d,dev,create)


def verify_file(p,size,mode,sha,dev):
    s=p.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid()
            or s.st_nlink!=1 or s.st_dev!=dev or s.st_size!=size
            or stat.S_IMODE(s.st_mode)!=mode or p.resolve(strict=True)!=p):
        raise ValueError("Existing differing file preserved "+str(p))
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        if digest(f)!=sha:raise ValueError("Existing differing content preserved "+str(p))


def put(p,inp,size,mode,dev,rate_state):
    # Expect exclusive no-replacement publication, even on concurrent arrival.
    fd,tmp=tempfile.mkstemp(prefix=".antimony-devtools-",dir=p.parent)
    try:
        h=hashlib.sha256()
        n=0
        with os.fdopen(fd,"wb") as out:
            os.fchmod(out.fileno(),mode)
            for b in iter(lambda:inp.read(131072),b""):
                h.update(b);out.write(b);n+=len(b)
                rate_state[0]+=len(b)
                time.sleep(max(0,rate_state[0]/RATE-(time.monotonic()-rate_state[1])))
            out.flush();os.fsync(out.fileno())
        if n!=size:raise ValueError("Input length differs")
        with open(tmp,"rb") as f:
            if digest(f)!=h.hexdigest():raise ValueError("Temporary file differs")
        os.link(tmp,p,follow_symlinks=False)
    finally:
        os.unlink(tmp)
    verify_file(p,size,mode,h.hexdigest(),dev)
    return h.hexdigest()


def sync_dirs(dirs):
    for d in dirs:
        fd=os.open(d,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)


def esbuild(root,archive):
    check_archive(archive,8305230,ES_SHA)
    src=root/"third_party"
    dev=src.stat().st_dev
    directory(src,dev)
    dst=src/"esbuild"
    directory(dst,dev,True)
    p=dst/"esbuild"
    with zipfile.ZipFile(archive) as z:
        entries=z.infolist()
        if {f.filename:f.file_size for f in entries}!={"esbuild":14768153,".cipdpkg/manifest.json":112} or len(entries)!=2:
            raise ValueError("CIPD entry profile differs")
        with z.open("esbuild") as f:
            head=f.read(20)
            if head[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(head[18:20],"little")!=183:
                raise ValueError("Not ARM64 ELF")
        with z.open("esbuild") as f:
            if digest(f)!=ES_BIN_SHA:raise ValueError("Pinned binary mismatch")
        for q in dst.iterdir():
            if q!=p:raise ValueError("Unexpected existing esbuild path "+str(q))
        state="existing"
        if not os.path.lexists(p):
            with z.open("esbuild") as f:
                if put(p,f,14768153,0o755,dev,[0,time.monotonic()])!=ES_BIN_SHA:
                    raise ValueError("Published esbuild SHA differs")
            sync_dirs({dst,src})
            state="created"
        verify_file(p,14768153,0o755,ES_BIN_SHA,dev)
    print(f"stage=devtools-esbuild-verified state={state} sha256={ES_BIN_SHA}",flush=True)


def member_name(m):
    p=PurePosixPath(m.name)
    n=str(p)
    if not n or n=="." or p.is_absolute() or ".." in p.parts or "\\" in n:
        raise ValueError("Unsafe archive path "+m.name)
    return n


def node_profile(archive):
    check_archive(archive,NODE_SIZE,NODE_SHA)
    dirs=set();files={};links={};total=0
    with tarfile.open(archive,"r|gz") as tar:
        for m in tar:
            n=member_name(m)
            if n in dirs or n in files or n in links:raise ValueError("Duplicate member "+n)
            if m.isdir():dirs.add(n)
            elif m.isfile():
                files[n]=(m.size,0o755 if m.mode&0o111 else 0o644)
                total+=m.size
            elif m.issym():
                # Only exact relative links from this immutable package.
                if ".bin" not in PurePosixPath(n).parts[:-1]:
                    raise ValueError("Unexpected symlink "+n)
                dest=posixpath.normpath(posixpath.join(posixpath.dirname(n),m.linkname))
                if not m.linkname or m.linkname.startswith("/") or dest==".." or dest.startswith("../"):
                    raise ValueError("Archive link escapes target")
                links[n]=(m.linkname,dest)
            else:raise ValueError("Unexpected archive type "+n)
            if len(dirs)+len(files)+len(links)>19307 or total>134390538:
                raise ValueError("Archive exceeds measured bounds")
    if (len(dirs),len(files),len(links),total)!=(2255,17020,32,134390538):
        raise ValueError("Archive profile differs")
    for n in files:
        if not {str(p) for p in PurePosixPath(n).parents if str(p)!="."}<=dirs:
            raise ValueError("Unexpected file parent "+n)
    for n,(_,d) in links.items():
        if d not in files or not {str(p) for p in PurePosixPath(n).parents if str(p)!="."}<=dirs:
            raise ValueError("Archive link target or parent differs")
    regs=sorted(files)
    if tuple(sum(files[n][0] for n in regs[i*4255:(i+1)*4255]) for i in range(4))!=QUARTERS:
        raise ValueError("Quarter sizes differ")
    return dirs,files,links,regs


def inspect_tree(base,dirs,files,links,dev):
    # Exact package path only; inspect names/types, not unrelated checkout.
    for dp,dnames,fnames in os.walk(base,followlinks=False):
        d=Path(dp);directory(d,dev)
        for x in dnames:
            p=d/x;n=p.relative_to(base).as_posix()
            if n not in dirs:raise ValueError("Unexpected directory "+n)
            directory(p,dev)
        for x in fnames:
            p=d/x;n=p.relative_to(base).as_posix()
            s=p.lstat()
            if n in links:
                if not stat.S_ISLNK(s.st_mode) or os.readlink(p)!=links[n][0]:
                    raise ValueError("Existing link differs "+n)
            elif n in files:
                if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_nlink!=1:
                    raise ValueError("Existing file type differs "+n)
            else:raise ValueError("Unexpected package member "+n)


def stream_hashes(archive,selected):
    # One streaming pass; never random-seek through the gzip per member.
    with tarfile.open(archive,"r|gz") as tar:
        for m in tar:
            n=member_name(m)
            if n in selected:
                with tar.extractfile(m) as f:
                    yield n,digest(f)


def node(root,archive,phase):
    dirs,files,links,regs=node_profile(archive)
    dev=root.stat().st_dev
    directory(root,dev)
    base=root/"node_modules"
    directory(base,dev,phase.startswith("node-"))
    inspect_tree(base,dirs,files,links,dev)
    if phase=="verify":
        verified=0
        for n,h in stream_hashes(archive,set(files)):
            size,mode=files[n]
            parents(base,base/n,dev,False)
            verify_file(base/n,size,mode,h,dev)
            verified+=1
        if verified!=17020:raise ValueError("Incomplete file verification")
        for n,(value,dest) in links.items():
            p=base/n
            if not p.is_symlink() or os.readlink(p)!=value or p.resolve(strict=True)!=base/dest:
                raise ValueError("Link verification failed "+n)
        print("stage=devtools-node-modules-verified files=17020 symlinks=32 new_files=0 written=0",flush=True)
        return
    if phase=="links":
        # No file generation. All expected regular paths must exist before links.
        for n,(size,mode) in files.items():
            p=base/n;s=p.lstat()
            if not stat.S_ISREG(s.st_mode) or s.st_size!=size or stat.S_IMODE(s.st_mode)!=mode:
                raise ValueError("Missing or differing regular member "+n)
        new=0
        touched=set()
        for n,(value,dest) in sorted(links.items()):
            p=base/n;parents(base,p,dev,True)
            if not os.path.lexists(p):os.symlink(value,p);new+=1;touched.add(p.parent)
            if not p.is_symlink() or os.readlink(p)!=value or p.resolve(strict=True)!=base/dest:
                raise ValueError("Link verification failed "+n)
        sync_dirs(touched|{base})
        print(f"stage=devtools-node-links-verified links=32 new_links={new}",flush=True)
        return
    if phase not in {f"node-{i}" for i in range(4)}:raise ValueError("Unexpected phase")
    i=int(phase[-1]);selected=set(regs[i*4255:(i+1)*4255])
    existing={n for n in selected if os.path.lexists(base/n)}
    for n,h in stream_hashes(archive,existing):
        size,mode=files[n];parents(base,base/n,dev,False);verify_file(base/n,size,mode,h,dev)
    count=0;state=[0,time.monotonic()];touched=set()
    wanted=selected-existing
    # Actual archive order for sequential gzip IO, no per-file seeking.
    with tarfile.open(archive,"r|gz") as tar:
        for m in tar:
            n=member_name(m)
            if n not in wanted:continue
            p=base/n;parents(base,p,dev,True);size,mode=files[n]
            with tar.extractfile(m) as f:put(p,f,size,mode,dev,state)
            count+=1;touched.add(p.parent)
            time.sleep(max(0,count/500-(time.monotonic()-state[1])))
    if count!=len(wanted) or state[0]!=sum(files[n][0] for n in wanted):
        raise ValueError("Incomplete quarter")
    sync_dirs(touched|{base,root})
    print(f"stage=devtools-{phase}-verified files=4255 new_files={count} written={state[0]} selected_bytes={QUARTERS[i]}",flush=True)


def main():
    phase,r,a=sys.argv[1:]
    root=Path(r);archive=Path(a)
    if phase=="esbuild":esbuild(root,archive)
    else:node(root,archive,phase)


if __name__=="__main__":
    main()
