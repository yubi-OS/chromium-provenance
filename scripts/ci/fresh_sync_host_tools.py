#!/usr/bin/env python3
"""Verify ordinary CIPD host tools and stage the exact native TypeScript runtime."""
import base64, hashlib, os, shutil, stat, subprocess, sys, tarfile, tempfile
from pathlib import Path

VERSION="7.0.2"
SHA512="Qh4eU4/y3yDjnfjjyPYihMj5/ODIlmt+Bzu17OI+fiSRDW57QmU5SiN63exPRNJPKUzcc1INa1NXdrJ+MqHjUQ=="
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def elf(p):
    with p.open("rb") as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b"\x7fELF\x02\x01":raise ValueError("Not Linux ELF64")
    return int.from_bytes(h[18:20],"little")
def directory(p,dev,create=False):
    if create and not os.path.lexists(p):p.mkdir()
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev or p.resolve()!=p:
        raise ValueError("Unexpected tool directory "+str(p))
def regular(p,dev):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_nlink!=1 or p.resolve()!=p:
        raise ValueError("Unexpected tool file "+str(p))
    return s
def copy_exact(src,dst,dev):
    if os.path.lexists(dst):
        regular(dst,dev)
        if digest(src)!=digest(dst) or stat.S_IMODE(src.stat().st_mode)!=stat.S_IMODE(dst.stat().st_mode):
            raise ValueError("Existing different TypeScript support file preserved "+str(dst))
        return
    with dst.open("xb") as f,src.open("rb") as i:shutil.copyfileobj(i,f,262144);f.flush();os.fsync(f.fileno())
    os.chmod(dst,stat.S_IMODE(src.stat().st_mode))
    if digest(src)!=digest(dst):raise ValueError("Copied TypeScript file differs")
def stage_tsc(root,archive):
    src=root/"src";dev=src.stat().st_dev
    ts=src/"third_party/typescript";base=ts/"linux-amd64/src/lib";old=base/"tsc";backup=base/"tsc.x64"
    for p in (ts,ts/"linux-amd64",ts/"linux-amd64/src",base):directory(p,dev)
    with archive.open("rb") as f:
        if base64.b64encode(hashlib.file_digest(f,"sha512").digest()).decode()!=SHA512:
            raise ValueError("Pinned native TS archive differs")
    with tempfile.TemporaryDirectory(dir=base,prefix=".antimony-tsc-") as td:
        candidate=Path(td)/"tsc"
        with tarfile.open(archive,"r:gz") as tar:
            member=tar.getmember("package/lib/tsc")
            if not member.isfile() or not 0<member.size<=128*1024**2:raise ValueError("Unexpected native TypeScript payload")
            with tar.extractfile(member) as i,candidate.open("xb") as o:
                shutil.copyfileobj(i,o,262144);o.flush();os.fsync(o.fileno())
            if candidate.stat().st_size!=member.size:raise ValueError("Short native TypeScript payload")
        os.chmod(candidate,0o755)
        native=digest(candidate)
        if elf(candidate)!=183:raise ValueError("Pinned native TypeScript ELF differs")
        st=regular(old,dev)
        machine=elf(old)
        if machine==183:
            if digest(old)!=native:raise ValueError("Existing different ARM64 TypeScript preserved")
        elif machine==62:
            # gclient materialized the pinned foreign-arch package in this
            # owned tree. Preserve its original executable; never overwrite
            # an unrelated backup or modify the CIPD package's other files.
            before=digest(old)
            if os.path.lexists(backup):
                regular(backup,dev)
                if digest(backup)!=before:raise ValueError("Existing x64 backup differs")
            else:
                os.link(old,backup)
            now=old.lstat()
            if (now.st_dev,now.st_ino)!=(st.st_dev,st.st_ino) or digest(old)!=before:
                raise ValueError("TypeScript source changed before native placement")
            os.replace(candidate,old)
        else: raise ValueError("Unknown initial TypeScript architecture")
        if elf(old)!=183 or digest(old)!=native:raise ValueError("Native TypeScript differs after staging")
    # Chromium's tools may select either path. Preserve the exact CIPD support
    # files at both locations; no wholesale overwrite of a pre-existing tree.
    target=ts/"linux-arm64/src/lib"
    for p in (ts/"linux-arm64",ts/"linux-arm64/src",target):directory(p,dev,True)
    expected=set()
    for dp,dirs,files in os.walk(base,followlinks=False):
        parent=Path(dp)
        for n in dirs:
            a=parent/n;directory(a,dev)
            rel=a.relative_to(base);directory(target/rel,dev,True);expected.add(rel.as_posix())
        for n in files:
            a=parent/n
            if a==backup:continue
            rel=a.relative_to(base);regular(a,dev);copy_exact(a,target/rel,dev);expected.add(rel.as_posix())
    actual={p.relative_to(target).as_posix() for p in target.rglob("*")}
    if actual!=expected:raise ValueError("Unexpected mirrored TypeScript inventory")
    print("stage=fresh-native-typescript-verified sha256="+native,flush=True)
def main():
    root=Path(sys.argv[1]);archive=Path(sys.argv[2])
    if root!=Path("/srv/chromium-ci/chromium-build") or root.resolve()!=root:raise ValueError("Unexpected root")
    src=root/"src";dev=src.stat().st_dev
    gn=src/"buildtools/linux64/gn";gperf=src/"third_party/gperf/cipd/bin/gperf"
    for p in (gn,gperf):
        regular(p,dev)
        if elf(p)!=183:raise ValueError("Expected native CIPD host executable "+str(p))
        subprocess.run([str(p),"--version"],check=True,timeout=20)
    gnroot=root/"gn-cipd";directory(gnroot,dev,True);alias=gnroot/"gn"
    if os.path.lexists(alias):
        if not alias.is_symlink() or alias.resolve()!=gn:raise ValueError("Existing GN alias differs")
    else:alias.symlink_to(gn)
    stage_tsc(root,archive)
    for p in (src/"third_party/typescript/linux-amd64/src/lib/tsc",src/"third_party/typescript/linux-arm64/src/lib/tsc"):
        version=subprocess.check_output([str(p),"--version"],text=True,timeout=30).strip()
        if VERSION not in version:raise ValueError("Native TypeScript version differs")
if __name__=="__main__":main()
