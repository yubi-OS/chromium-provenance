#!/usr/bin/env python3
"""Place pinned Python bindings against a validated fresh native libclang."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tarfile
import tempfile

PIN_ARCHIVE="a111564c0a12e67af48bfb093377671cc453a8d6a4308fc4822a37b44556c51a"
FILES={
    "bindings/python/clang/__init__.py":(595,"961d8ad419dc7aa10d8d7b75e5fcd624cc681403a55ce99ad14ae4fe4a7be749"),
    "bindings/python/clang/cindex.py":(146089,"c54f8c288c6722134e057fb367b2afd20929407a4806d52aea3cc032f7999392"),
}

def sha(f):return hashlib.file_digest(f,"sha256").hexdigest()
def file_sha(p):
    with p.open("rb") as f:return sha(f)

def directory(p,dev,create=False):
    if not os.path.lexists(p):
        if not create:raise ValueError("Missing directory "+str(p))
        p.mkdir(mode=0o755)
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve(strict=True)!=p or s.st_uid!=os.getuid() or s.st_dev!=dev:
        raise ValueError("Unexpected directory "+str(p))

def verify_regular(p,dev,size=None,expected=None):
    s=p.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev
            or s.st_nlink!=1 or p.resolve(strict=True)!=p
            or (size is not None and s.st_size!=size)):
        raise ValueError("Unexpected file "+str(p))
    if expected is not None and file_sha(p)!=expected:raise ValueError("File hash differs "+str(p))

def get_native(src,dev,seal,quiet=False):
    # The release toolchain seal must have validated this same receipt just
    # before invoking this helper. Confirm library byte evidence independently.
    receipt=src/"third_party/rust-toolchain-intermediate/native-cd/bindgen-install-receipt.json"
    verify_regular(receipt,dev)
    if receipt.stat().st_size>65536:raise ValueError("Unexpected receipt size")
    bg=json.loads(receipt.read_text())
    cd=receipt.parent
    plan=cd/"fresh-plan.json"
    verify_regular(plan,dev)
    if (seal.get("schema")!="fresh-native-seal-v1"
        or seal["toolchain_receipts"].get("fresh-plan.json")!=file_sha(plan)
        or seal["toolchain_receipts"].get(receipt.name)!=file_sha(receipt)
        or bg["plan"]!=file_sha(plan)):
        raise ValueError("Fresh sealed Bindgen plan differs")
    prefix=src/"third_party/rust-toolchain/lib"
    directory(prefix,dev)
    libs=bg["libclang"]
    candidate=prefix/"libclang.so"
    if not os.path.lexists(candidate):
        possible=[prefix/n for n,v in libs.items() if isinstance(v,str)]
        if len(possible)!=1:raise ValueError("No unique native libclang receipt")
        candidate=possible[0]
    if candidate.name not in libs:
        raise ValueError("Unrecorded libclang candidate")
    record=libs[candidate.name]
    if isinstance(record,dict):
        if not candidate.is_symlink() or os.readlink(candidate)!=record["symlink"]:
            raise ValueError("Native libclang symlink differs")
    actual=candidate.resolve(strict=True)
    if actual.parent!=prefix or actual.name not in libs or not isinstance(libs[actual.name],str):
        raise ValueError("Native libclang terminal file is not sealed")
    expected=libs[actual.name]
    verify_regular(actual,dev,expected=expected)
    with actual.open("rb") as f:head=f.read(20)
    if head[:6]!=b"\x7fELF\x02\x01" or int.from_bytes(head[18:20],"little")!=183:
        raise ValueError("Native libclang was not ARM64")
    if not quiet:print(f"stage=metagen-native-libclang-verified name={actual.name} sha256={expected} bytes={actual.stat().st_size}")
    return actual

def binding_data(archive):
    if archive.stat().st_size!=23178056 or file_sha(archive)!=PIN_ARCHIVE:
        raise ValueError("Official binding archive differs")
    result={}
    with tarfile.open(archive,"r|xz") as tar:
        for m in tar:
            n=str(Path(m.name))
            if n not in FILES:continue
            size,expected=FILES[n]
            if not m.isfile() or m.size!=size or n in result:raise ValueError("Binding member differs")
            with tar.extractfile(m) as f:raw=f.read(size+1)
            if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=expected:raise ValueError("Binding content differs")
            result[n]=raw
    if set(result)!=set(FILES):raise ValueError("Binding archive incomplete")
    return result

def publish(p,raw,dev):
    if os.path.lexists(p):
        verify_regular(p,dev,len(raw),hashlib.sha256(raw).hexdigest())
        return "already-identical"
    fd,tmp=tempfile.mkstemp(prefix=".antimony-metagen-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchmod(f.fileno(),0o644);f.write(raw);f.flush();os.fsync(f.fileno())
        os.link(tmp,p,follow_symlinks=False)
    finally:os.unlink(tmp)
    verify_regular(p,dev,len(raw),hashlib.sha256(raw).hexdigest())
    return "created"

def expected_receipt(src,seal):
    dev=src.stat().st_dev;root=src/"third_party/llvm-libclang"
    actual=get_native(src,dev,seal,quiet=True)
    alias=root/"lib/libclang.so"
    if not alias.is_symlink() or alias.resolve(strict=True)!=actual or os.readlink(alias)!=os.path.relpath(actual,alias.parent):
        raise ValueError("Native Metagen libclang alias differs")
    for n,(size,h) in FILES.items():verify_regular(root/n,dev,size,h)
    return {"schema":1,"native_libclang_sha256":file_sha(actual),
            "bindgen_receipt_sha256":seal["toolchain_receipts"]["bindgen-install-receipt.json"],
            "bindings":{n:h for n,(_,h) in FILES.items()},
            "cindex_smoke":{"struct_size":4,"field_offset":0}}

def finalize(src,seal,boot):
    if (Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=boot
        or Path('/sys/fs/ext4/mmcblk0p1/errors_count').read_text().strip()!='0'):
        raise ValueError('Host changed before Metagen receipt')
    # The caller reaches this stage only after the actual CPython C-index smoke test.
    raw=json.dumps(expected_receipt(src,seal),sort_keys=True,separators=(",",":")).encode()
    path=src/'third_party/llvm-libclang/.antimony-metagen-fresh.json'
    publish(path,raw,src.stat().st_dev)

def verify(src,seal):
    path=src/'third_party/llvm-libclang/.antimony-metagen-fresh.json'
    expected=json.dumps(expected_receipt(src,seal),sort_keys=True,separators=(",",":")).encode()
    verify_regular(path,src.stat().st_dev,len(expected),hashlib.sha256(expected).hexdigest())
    return hashlib.sha256(expected).hexdigest()

def main():
    if sys.argv[1]=='seal':
        src,seal_path=map(Path,sys.argv[2:4])
        finalize(src,json.loads(seal_path.read_bytes()),sys.argv[4]);return
    src,archive,seal_path=map(Path,sys.argv[1:])
    seal=json.loads(seal_path.read_bytes())
    parent=src/"third_party"
    dev=parent.stat().st_dev
    directory(parent,dev)
    actual=get_native(src,dev,seal)
    raw=binding_data(archive)
    root=parent/"llvm-libclang"
    want_dirs={root,root/"bindings",root/"bindings/python",root/"bindings/python/clang",root/"lib"}
    for path in sorted(want_dirs,key=lambda p:len(p.parts)):directory(path,dev,True)
    alias=root/"lib/libclang.so"
    relative=os.path.relpath(actual,alias.parent)
    if os.path.lexists(alias):
        if not alias.is_symlink() or os.readlink(alias)!=relative or alias.resolve(strict=True)!=actual:
            raise ValueError("Existing differing Metagen library path preserved")
    # Validate every pre-existing file before any publication.
    for n in FILES:
        p=root/n
        if os.path.lexists(p):verify_regular(p,dev,*FILES[n])
    for n,data in raw.items():
        state=publish(root/n,data,dev)
        print(f"stage=metagen-python-binding-verified path={n} state={state} sha256={FILES[n][1]}")
    if not os.path.lexists(alias):os.symlink(relative,alias)
    if not alias.is_symlink() or alias.resolve(strict=True)!=actual or os.readlink(alias)!=relative:
        raise ValueError("Native libclang alias differs")
    for p in want_dirs|{parent}:
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    print("stage=metagen-native-alias-verified path=lib/libclang.so target="+relative)

if __name__=="__main__":main()
