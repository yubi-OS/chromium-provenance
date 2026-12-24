#!/usr/bin/env python3
"""Install the one immutable GN-required variation seed CIPD package."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tempfile
import time
import zipfile

ARCHIVE_SHA = "2cfdad275750d12c7dc9283c53e069ae0bce0f6c3039fcc633fa9c571a80cb45"
BUILD_SHA = "bdc5f34f273946468123e77b30cf42c25a533516097a54f0cba9025ce71168c6"
FILES = {
    "BUILD.gn": 464, "CONTRIBUTING": 198, "README.md": 1713, "cl_info.txt": 15,
    "single_group_per_study_prefer_existing_behavior/seed.json": 624033,
    "single_group_per_study_prefer_existing_behavior/seed.textproto": 6223443,
    "single_group_per_study_prefer_new_behavior/seed.json": 649529,
    "single_group_per_study_prefer_new_behavior/seed.textproto": 6387713,
}
META = ".cipdpkg/manifest.json"
RATE = 3 * 1024**2


def sha(f):
    return hashlib.file_digest(f, "sha256").hexdigest()


def directory(p, dev, create=False):
    if not os.path.lexists(p):
        if not create:
            raise ValueError("Missing directory " + str(p))
        p.mkdir(mode=0o755)
    s=p.lstat()
    if (not stat.S_ISDIR(s.st_mode) or p.resolve(strict=True)!=p
            or s.st_uid!=os.getuid() or s.st_dev!=dev):
        raise ValueError("Unexpected directory " + str(p))


def verify(p, member, arc, dev):
    s=p.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.getuid()
            or s.st_dev!=dev or s.st_size!=member.file_size
            or p.resolve(strict=True)!=p or stat.S_IMODE(s.st_mode)!=0o644):
        raise ValueError("Existing differing path preserved " + str(p))
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as a,arc.open(member) as b:
        if sha(a)!=sha(b):raise ValueError("Existing differing content preserved " + str(p))


def stage(parent, arc, members):
    dev=parent.stat().st_dev
    directory(parent,dev)
    target=parent/"cipd"
    directory(target,dev,True)
    dirs={str(PurePosixPath(n).parent) for n in members}-{'.'}
    # Limit inspection to this one package directory.
    for dp, dnames, fnames in os.walk(target,followlinks=False):
        here=Path(dp)
        directory(here,dev)
        for d in dnames:
            p=here/d
            if p.relative_to(target).as_posix() not in dirs:raise ValueError("Unexpected package subdir "+str(p))
            directory(p,dev)
        for f in fnames:
            p=here/f
            n=p.relative_to(target).as_posix()
            if n not in members:raise ValueError("Unexpected package file "+str(p))
            verify(p,members[n],arc,dev)
    total=count=0
    start=time.monotonic()
    touched=set()
    # Publish BUILD.gn last, ensuring data exists when GN discovers it.
    for n in sorted(members,key=lambda n:(n=="BUILD.gn",n)):
        p=target/n
        if os.path.lexists(p):
            continue
        directory(p.parent,dev,True)
        fd,tmp=tempfile.mkstemp(prefix=".antimony-variation-",dir=p.parent)
        try:
            with os.fdopen(fd,"wb") as out,arc.open(members[n]) as inp:
                os.fchmod(out.fileno(),0o644)
                for b in iter(lambda:inp.read(131072),b""):
                    out.write(b)
                    total+=len(b)
                    time.sleep(max(0,total/RATE-(time.monotonic()-start)))
                out.flush()
                os.fsync(out.fileno())
            with open(tmp,"rb") as a,arc.open(members[n]) as b:
                if sha(a)!=sha(b):raise ValueError("Staged archive data mismatch")
            os.link(tmp,p,follow_symlinks=False)
        finally:
            os.unlink(tmp)
        touched.add(p.parent)
        count+=1
    for d in touched|{target,parent}:
        fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    for n,member in members.items():
        verify(target/n,member,arc,dev)
    print(f"stage=variation-seed-verified files={len(members)} new_files={count} written={total} build_gn_sha256={BUILD_SHA}")


def main():
    parent,archive=map(Path,sys.argv[1:])
    if archive.stat().st_size!=2263501:raise ValueError("Archive size mismatch")
    with archive.open("rb") as f:
        if sha(f)!=ARCHIVE_SHA:raise ValueError("Archive SHA mismatch")
    with zipfile.ZipFile(archive) as arc:
        entries=arc.infolist()
        if len(entries)!=9 or set(f.filename for f in entries)!=set(FILES)|{META}:
            raise ValueError("Package entry list differs")
        members={}
        for f in entries:
            if not stat.S_ISREG(f.external_attr>>16):raise ValueError("Nonregular member")
            if f.filename==META:
                if f.file_size!=118:raise ValueError("Metadata size mismatch")
                continue
            if f.file_size!=FILES[f.filename]:raise ValueError("Member size mismatch")
            members[f.filename]=f
        if hashlib.sha256(arc.read("BUILD.gn")).hexdigest()!=BUILD_SHA:
            raise ValueError("Unexpected BUILD.gn")
        stage(parent,arc,members)


if __name__=="__main__":
    main()
