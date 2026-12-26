#!/usr/bin/env python3
"""Bounded content seal for an owned atomically placed dependency tree."""
import hashlib,json,os,posixpath,re,stat
from pathlib import Path
RECEIPT=".antimony-fresh-stage.json"
def canonical(x):return (json.dumps(x,sort_keys=True,separators=(",",":"))+"\n").encode()
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def directory(p,dev):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=dev:
        raise ValueError("Unexpected staged dependency directory "+str(p))
    return s
def tree(root,max_files,max_bytes):
    dev=root.stat().st_dev;directory(root,dev);rows={};count=0;total=0
    for dp,dirs,files in os.walk(root,followlinks=False):
        parent=Path(dp);directory(parent,dev)
        for n in sorted(dirs+files):
            p=parent/n;rel=p.relative_to(root).as_posix()
            if rel==RECEIPT:continue
            s=p.lstat()
            if s.st_uid!=os.getuid() or s.st_dev!=dev or len(rel)>1024:
                raise ValueError("Unexpected staged dependency file metadata")
            if stat.S_ISLNK(s.st_mode):
                dest=os.readlink(p);norm=posixpath.normpath(posixpath.join(posixpath.dirname(rel),dest))
                if dest.startswith("/") or norm==".." or norm.startswith("../") or not p.resolve(strict=False).is_relative_to(root):
                    raise ValueError("Dependency tree link escapes root")
                rows[rel]={"link":dest}
            elif stat.S_ISDIR(s.st_mode):rows[rel]={"dir":True,"mode":stat.S_IMODE(s.st_mode)}
            elif stat.S_ISREG(s.st_mode):
                total+=s.st_size
                if total>max_bytes:raise ValueError("Dependency tree byte bound exceeded")
                rows[rel]={"size":s.st_size,"mode":stat.S_IMODE(s.st_mode),"sha256":digest(p)}
            else:raise ValueError("Unexpected dependency file type")
            count+=1
            if count>max_files:raise ValueError("Dependency tree count bound exceeded")
    if not rows:raise ValueError("Dependency tree empty")
    return {"files":count,"bytes":total,"tree_sha256":hashlib.sha256(canonical(rows)).hexdigest()}
def seal(staged,unpacked,target,archive,max_files,max_bytes):
    if os.path.lexists(unpacked/RECEIPT) or os.path.lexists(staged/RECEIPT):
        raise ValueError("Unexpected receipt in archive or stage")
    expected=tree(unpacked,max_files,max_bytes)
    if tree(staged,max_files,max_bytes)!=expected:raise ValueError("Staged dependency differs from pinned archive")
    st=directory(staged,staged.stat().st_dev)
    r={"schema":1,"path":str(target),"device":st.st_dev,"inode":st.st_ino,"archive":archive,"tree":expected}
    with (staged/RECEIPT).open("xb") as f:f.write(canonical(r));f.flush();os.fsync(f.fileno())
    return r
def receipt(target,archive,max_files,max_bytes):
    st=directory(target,target.stat().st_dev);p=target/RECEIPT;s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=st.st_dev or s.st_nlink!=1 or s.st_size>8192:
        raise ValueError("Unexpected staged tree receipt")
    r=json.loads(p.read_bytes());t=r.get("tree",{})
    if (r.get("schema")!=1 or r.get("path")!=str(target) or r.get("device")!=st.st_dev or r.get("inode")!=st.st_ino
        or r.get("archive")!=archive or not 0<t.get("files",0)<=max_files or not 0<=t.get("bytes",-1)<=max_bytes
        or not re.fullmatch("[a-f0-9]{64}",str(t.get("tree_sha256","")))):
        raise ValueError("Staged dependency receipt identity differs")
    return r
def verify(target,archive,max_files,max_bytes):
    r=receipt(target,archive,max_files,max_bytes)
    if tree(target,max_files,max_bytes)!=r["tree"]:raise ValueError("Staged dependency contents differ")
    return r
