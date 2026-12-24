#!/usr/bin/env python3
"""Promote only the sealed Crubit binaries into independent, verified copies."""
import hashlib
import importlib.util
import os
from pathlib import Path
import stat
import sys
import tempfile

BASE_BLOB = "df5fb060a4962ee3a4cc7702b5a8d6fe75d78c92"
EXPECTED_PLAN = "d3e5b022b9fb874570ec4e246bbe2c72762f8e4496a2d067da7f3584a74a2a46"
BOOT = "11e10278-b2e8-454b-ad75-331d7b319ac4"

def load_base():
    p=Path(__file__).resolve().with_name("guarded_native_rust_cd.py")
    raw=p.read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=BASE_BLOB:
        raise ValueError("Pinned guarded C/D wrapper differs")
    spec=importlib.util.spec_from_file_location("guarded_cd_base",p)
    base=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    return base

def identity(s):
    return (s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_nlink,s.st_mtime_ns,s.st_ctime_ns)

def source_stat(src,dev):
    s=src.lstat()
    if src.resolve()!=src or not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_nlink<1 or not s.st_mode&0o111:
        raise ValueError("Unexpected Crubit source metadata; preserve "+str(src))
    return s

def copy_verified(base,src,dst,dev,boot,expected):
    # Source eligibility is scoped by main to the two receipt-bound binaries.
    base.realdir(src.parent,dev);base.realdir(dst.parent,dev)
    before=source_stat(src,dev);mode=stat.S_IMODE(before.st_mode)&0o777
    print("stage=native-crubit-promotion-source name="+src.name+" nlink="+str(before.st_nlink)+" bytes="+str(before.st_size),flush=True)
    exists=os.path.lexists(dst)
    if exists:
        d=base.regular(dst,dev)
        if d.st_size!=before.st_size or stat.S_IMODE(d.st_mode)!=mode or base.digest(dst)!=expected:
            raise ValueError("Different existing binary preserved "+str(dst))
    temp=None
    try:
        h=hashlib.sha256()
        with os.fdopen(os.open(src,os.O_RDONLY|os.O_NOFOLLOW),'rb') as inp:
            if identity(os.fstat(inp.fileno()))!=identity(before):
                raise ValueError("Crubit source changed before read")
            if exists:
                h=hashlib.file_digest(inp,'sha256')
            else:
                fd,name=tempfile.mkstemp(prefix=".antimony-crubit-copy-",dir=dst.parent)
                temp=Path(name)
                with os.fdopen(fd,'wb') as out:
                    while chunk:=inp.read(262144):
                        h.update(chunk);out.write(chunk)
                    out.flush();os.fchmod(out.fileno(),mode);os.fsync(out.fileno())
            if identity(os.fstat(inp.fileno()))!=identity(before) or identity(src.lstat())!=identity(before):
                raise ValueError("Crubit source changed during read")
        if h.hexdigest()!=expected:raise ValueError("Crubit source bytes differ from build receipt")
        base.health(boot)
        if not exists:
            if base.regular(temp,dev).st_size!=before.st_size or base.digest(temp)!=expected:
                raise ValueError("Staged binary copy differs")
            base.rename(temp,dst);temp=None
        d=base.regular(dst,dev)
        if d.st_size!=before.st_size or stat.S_IMODE(d.st_mode)!=mode or base.digest(dst)!=expected or d.st_ino==before.st_ino:
            raise ValueError("Promoted binary is not the independent sealed copy")
        return expected
    finally:
        # Only an isolated scratch file created by this invocation.
        if temp is not None and temp.exists():temp.unlink()

def main(root,boot):
    if boot!=BOOT:raise ValueError("Unexpected boot; revalidate before promotion")
    base=load_base()
    src,inter,dest,llvm,ncurses,sysroot,cdir,dev,cr,bg,host,build,env,safe_env,plan=base.setup(root,boot)
    if plan!=EXPECTED_PLAN:raise ValueError("Exact C/D plan differs")
    target=base.owned_output(cdir/"crubit-target",dev,plan,"crubit-target")
    receipt=base.jread(cdir/"crubit-build-receipt.json",dev)
    if receipt.get("plan")!=plan or set(receipt.get("binaries",{}))!=set(base.BINS):
        raise ValueError("Crubit build receipt differs")
    allowed={target/"release"/n:(dest/"bin"/n,receipt["binaries"][n]) for n in base.BINS}
    for p,(q,sha) in allowed.items():
        source_stat(p,dev)
        if base.elf(p,target,True)!=sha:raise ValueError("Crubit source differs from receipt")
        if os.path.lexists(q):
            base.regular(q,dev)
            if base.digest(q)!=sha:raise ValueError("Different existing binary preserved")
    def scoped_publish(p,q,d,b):
        if p not in allowed or q!=allowed[p][0] or d!=dev or b!=boot:
            raise ValueError("Unexpected promotion outside exact Crubit paths")
        return copy_verified(base,p,q,d,b,allowed[p][1])
    base.publish_file=scoped_publish
    # Original install performs the exact support closure and real smoke tests.
    base.crubit_install(cdir,dev,cr,dest,safe_env,plan,boot)
    base.health(boot)
    base.put(cdir/f"crubit-independent-promotion-{boot}.json",
             base.canonical(dict(plan=plan,binaries=receipt["binaries"],wrapper_sha256=base.digest(Path(__file__).resolve()),install_receipt_sha256=base.digest(cdir/"crubit-install-receipt.json"))),dev)

if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
