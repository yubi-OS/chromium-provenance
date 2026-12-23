import ctypes
import hashlib
import os
import posixpath
import json
import subprocess
import shutil
import stat
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path, PurePosixPath

MIB = 1024 * 1024
DIGEST = "4312432fd57f94766b62264161ec4afabeaca066fc812cf038efa88c154ef4da"
OBJECT = "Linux_x64/clang-llvmorg-24-init-17044-gc3223914-1.tar.xz"
GENERATION = "1793384402930380"
COMPRESSED = 58862184
EXPECTED_MEMBERS = 462
TREE_BYTES = 346331561
PREFIX = PurePosixPath("lib/clang/24")
ARM = "aarch64-unknown-linux-gnu"
X86 = "x86_64-unknown-linux-gnu"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected object redirect")

def collect_resources(pkg, directory):
    counts = Counter()
    seen = set()
    with tarfile.open(pkg, "r|*") as tar:
        for member in tar:
            counts["members"] += 1
            if counts["members"] > EXPECTED_MEMBERS:
                raise ValueError("Unexpected archive member count")
            name = posixpath.normpath(member.name)
            if (not member.name or member.name.startswith("/") or ".." in member.name.split("/")
                    or len(member.name) > 1024 or name in seen or member.size < 0):
                raise ValueError("Unexpected archive path or duplicate")
            seen.add(name)
            if member.isfile():
                counts["whole_bytes"] += member.size
                if counts["whole_bytes"] > TREE_BYTES:
                    raise ValueError("Unexpected archive expansion")
            path = PurePosixPath(name)
            if not path.is_relative_to(PREFIX):
                continue
            relative = path.relative_to(PREFIX)
            parts = relative.parts
            section = None
            if len(parts) >= 2 and parts[0] == "share":
                section = "share"
            elif len(parts) >= 3 and parts[0] == "lib" and parts[1] in {ARM, X86}:
                section = parts[1]
            if section is None or member.isdir():
                continue
            if not member.isfile() or member.size > 16 * MIB:
                raise ValueError("Only bounded regular resources are allowed")
            counts[f"{section}_count"] += 1
            counts[f"{section}_bytes"] += member.size
            if counts["share_count"] > 100 or counts["share_bytes"] > 4 * MIB:
                raise ValueError("Clang resource share data exceeded budget")
            dest = directory.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as data, dest.open("xb") as output:
                shutil.copyfileobj(data, output, MIB // 4)
            if dest.stat().st_size != member.size:
                raise ValueError("Short resource read")
    if counts["members"] != EXPECTED_MEMBERS or counts["whole_bytes"] != TREE_BYTES:
        raise ValueError("Official archive shape differs from hosted receipt")
    if (counts[f"{ARM}_count"], counts[f"{ARM}_bytes"], counts[f"{X86}_count"], counts[f"{X86}_bytes"]) != (13, 6033077, 21, 12263865):
        raise ValueError("Runtime count or size differs from hosted receipt")
    if not (directory / "share/cfi_ignorelist.txt").is_file():
        raise ValueError("Expected Clang CFI ignorelist missing")
    for arch in (ARM, X86):
        if not (directory / "lib" / arch / "libclang_rt.builtins.a").is_file():
            raise ValueError("Expected target builtins archive missing")
    return sum(counts[f"{s}_bytes"] for s in (ARM, X86, "share"))

def health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot
            or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip() != "0"):
        raise ValueError("Unexpected reboot or filesystem errors")

def replace_none(source, destination):
    libc = ctypes.CDLL(None, use_errno=True)
    fn = libc.renameat2
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(-100, os.fsencode(source), -100, os.fsencode(destination), 1):
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), str(destination))

NATIVE_BUILTINS = f"lib/{ARM}/libclang_rt.builtins.a"
NATIVE_SHA = "b78d411c931fc3e09e41f9b03a3f699bacbbcbed010a077ae07aa7134ba45fcd"


def owned_dir(p, dev, create=False):
    if create and not os.path.lexists(p):
        p.mkdir(mode=0o755)
    st=p.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_dev!=dev or st.st_uid!=os.getuid() or p.resolve()!=p:
        raise ValueError("Unexpected resource parent "+str(p))


def file_hash(p, dev):
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_dev!=dev or st.st_uid!=os.getuid() or st.st_nlink!=1 or p.resolve()!=p or st.st_size>16*MIB:
        raise ValueError("Unexpected resource file "+str(p))
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def ensure_parents(path, root, dev):
    for p in reversed(path.parents):
        if p==root or p.is_relative_to(root):
            owned_dir(p,dev,create=True)


def transfer(source, target, dev, expected, start, written, boot):
    if os.path.lexists(target):
        if file_hash(target,dev)!=expected:
            raise ValueError("Existing differing resource preserved "+str(target))
        return written
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".antimony-resource-") as td:
        tmp=Path(td)/"file"
        with source.open("rb") as inp,tmp.open("xb") as out:
            for block in iter(lambda:inp.read(MIB//4),b""):
                if written+len(block)>12*MIB:
                    raise ValueError("ARM-only transfer bytes exceeded")
                time.sleep(max(0,(written+len(block))/(3*MIB)-(time.monotonic()-start)))
                if out.write(block)!=len(block):
                    raise IOError("Short resource write")
                written+=len(block)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp,0o644)
        if file_hash(tmp,dev)!=expected:
            raise ValueError("Resource staging hash differs")
        health(boot)
        replace_none(tmp,target)
    if file_hash(target,dev)!=expected:
        raise ValueError("Installed resource hash differs")
    return written


def install_arm_resources(unpacked, dest, boot, builtin_sha=NATIVE_SHA):
    dev=dest.stat().st_dev
    owned_dir(dest,dev)
    builtin=dest/NATIVE_BUILTINS
    if file_hash(builtin,dev)!=builtin_sha:
        raise ValueError("Verified native builtins changed")
    selected=[]
    for root in (unpacked/"share",unpacked/"lib"/ARM):
        for source in sorted(root.rglob("*")):
            if source.is_dir() and not source.is_symlink():
                continue
            rel=source.relative_to(unpacked).as_posix()
            if rel==NATIVE_BUILTINS:
                continue
            expected=file_hash(source,unpacked.stat().st_dev)
            target=dest/rel
            # Check every existing parent and file before adding anything.
            for parent in target.parents:
                if parent==dest or parent.is_relative_to(dest):
                    if os.path.lexists(parent):
                        owned_dir(parent,dev)
            if os.path.lexists(target) and file_hash(target,dev)!=expected:
                raise ValueError("Existing differing resource preserved "+str(target))
            selected.append((source,target,rel,expected))
    if not any(rel=="share/cfi_ignorelist.txt" for _,_,rel,_ in selected):
        raise ValueError("CFI ignorelist absent")
    if sum(source.stat().st_size for source,_,_,_ in selected)>10*MIB:
        raise ValueError("Unexpected ARM-only selected size")
    start=time.monotonic()
    written=0
    for source,target,rel,expected in selected:
        health(boot)
        ensure_parents(target,dest,dev)
        written=transfer(source,target,dev,expected,start,written,boot)
    if file_hash(builtin,dev)!=builtin_sha:
        raise ValueError("Verified builtins changed during resource transfer")
    return {rel:expected for _,_,rel,expected in selected},written


def main(src, boot):
    llvm=src/"third_party/rust-toolchain-intermediate/llvm-host-install"
    dest=llvm/"lib/clang/24"
    helper=Path(__file__).resolve().with_name("verify_native_llvm_receipt.py")
    subprocess.run([sys.executable,"-I","-B",str(helper),str(llvm)],check=True)
    if Path(subprocess.check_output([str(llvm/"bin/clang"),"-print-resource-dir"],text=True,timeout=20).strip()).resolve()!=dest:
        raise ValueError("Native clang resource path differs")
    if any(shutil.disk_usage(d).free < 256 * MIB for d in (src, Path("/dev/shm"))):
        raise ValueError("Insufficient scratch for resource archive")
    health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="chromium-clang-data-") as ram:
        ram = Path(ram)
        archive = ram / "official"
        unpacked = ram / "filtered"
        unpacked.mkdir()
        total = 0
        digest = hashlib.sha256()
        url = ("https://storage.googleapis.com/download/storage/v1/b/chromium-browser-clang/o/"
               + urllib.parse.quote(OBJECT, safe="") + "?alt=media&generation=" + GENERATION)
        with urllib.request.build_opener(NoRedirect).open(url, timeout=25) as r, archive.open("xb") as f:
            if r.status != 200 or int(r.headers.get("Content-Length", "-1")) != COMPRESSED:
                raise ValueError("Pinned archive length or HTTP status differs")
            if r.headers.get("x-goog-generation", GENERATION) != GENERATION:
                raise ValueError("Pinned archive generation differs")
            for chunk in iter(lambda: r.read(MIB // 4), b""):
                total += len(chunk)
                if total > COMPRESSED:
                    raise ValueError("Pinned archive exceeds compressed cap")
                digest.update(chunk)
                f.write(chunk)
        if total != COMPRESSED or digest.hexdigest() != DIGEST:
            raise ValueError("Pinned archive length or SHA mismatch")
        count = collect_resources(archive, unpacked)
        print(f"stage=clang-resource-archive-verified generation={GENERATION} selected_bytes={count}", flush=True)
        health(boot)
        resources,written=install_arm_resources(unpacked,dest,boot)
        subprocess.run([sys.executable,"-I","-B",str(helper),str(llvm)],check=True)
        resolved=Path(subprocess.check_output([str(llvm/"bin/clang"),f"--target={ARM}","--rtlib=compiler-rt","-print-libgcc-file-name"],text=True,timeout=20).strip()).resolve()
        if resolved!=dest/NATIVE_BUILTINS:
            raise ValueError("Clang resolves unexpected ARM64 builtins")
        receipt={"archive_sha256":DIGEST,"generation":GENERATION,"target":ARM,"native_builtins_sha256":NATIVE_SHA,"resources":resources}
        evidence=llvm/".antimony-clang-resource-arm64.json"
        cached=ram/"receipt"
        cached.write_text(json.dumps(receipt,sort_keys=True,separators=(",",":")))
        expected=file_hash(cached,ram.stat().st_dev)
        transfer(cached,evidence,llvm.stat().st_dev,expected,time.monotonic(),0,boot)
        health(boot)
        print("stage=native-arm64-clang-resources-verified written_bytes="+str(written)+" files="+str(len(resources))+" receipt_sha256="+expected,flush=True)

if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
