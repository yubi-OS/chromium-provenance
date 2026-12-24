import ctypes
import hashlib
import os
import json
import posixpath
import shutil
import stat
import sys
import tarfile
import tempfile
import time
import urllib.request
import urllib.parse
from pathlib import Path

MIB = 1024 * 1024
DIGEST = "f851add76bdae472fb6c94b4f920bc4a132d85ac607951391297f636af7e934e"
CAP_ARCHIVE = 64 * MIB
CAP_FILES = 768 * MIB
CAP_MEMBER = 64 * MIB
CAP_COUNT = 60000
BUCKET = "chrome-linux-sysroot"
METADATA_URL = f"https://storage.googleapis.com/storage/v1/b/{BUCKET}/o/{DIGEST}"
MEDIA_URL = f"https://storage.googleapis.com/download/storage/v1/b/{BUCKET}/o/{DIGEST}"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Redirect refused for the reviewed public object")

def verified_tar_members(archive):
    members = archive.getmembers()
    if not 0 < len(members) <= CAP_COUNT:
        raise ValueError("Archive member count outside bound")
    names = set()
    total = 0
    largest = 0
    for m in members:
        raw = m.name
        name = posixpath.normpath(raw)
        if not raw or len(raw) > 1024 or raw.startswith("/") or ".." in raw.split("/") or name in names:
            raise ValueError("Unsafe or duplicate sysroot member")
        names.add(name)
        if m.isfile():
            total += m.size
            largest = max(largest, m.size)
            if m.size < 0 or m.size > CAP_MEMBER or total > CAP_FILES:
                raise ValueError("Archive file bounds exceeded")
        elif m.issym() or m.islnk():
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name) if m.issym() else "", m.linkname))
            if not m.linkname or m.linkname.startswith("/") or target == ".." or target.startswith("../"):
                raise ValueError("Archive link escapes sysroot")
        elif not m.isdir():
            raise ValueError("Unexpected archive metadata type")
    return members, {"member_count": len(members), "file_bytes": total, "largest": largest}

def has_amd64_libc(directory):
    for rel in ("usr/lib/x86_64-linux-gnu/libc.so.6", "lib/x86_64-linux-gnu/libc.so.6"):
        path = directory / rel
        if not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(directory) or not resolved.is_file():
            raise ValueError("libc sentinel escapes staged sysroot")
        with resolved.open("rb") as stream:
            head = stream.read(20)
        if (len(head) == 20 and head[:6] == b"\x7fELF\x02\x01"
                and int.from_bytes(head[18:20], "little") == 62):
            return True
    return False

def paced_copy(source, target, file_bytes):
    seen = {}
    sent = 0
    start = time.monotonic()
    def copy_file(path, destination):
        nonlocal sent
        info = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Nonregular payload in bounded copy")
        key = (info.st_dev, info.st_ino)
        if info.st_nlink > 1 and key in seen:
            os.link(seen[key], destination, follow_symlinks=False)
            return destination
        with open(path, "rb") as reader, open(destination, "xb") as writer:
            for block in iter(lambda: reader.read(MIB // 4), b""):
                if sent + len(block) > file_bytes:
                    raise ValueError("SD payload exceeded verified bound")
                time.sleep(max(0, (sent + len(block)) / (3 * MIB) - (time.monotonic() - start)))
                if writer.write(block) != len(block):
                    raise IOError("Short staged SD write")
                sent += len(block)
        shutil.copystat(path, destination, follow_symlinks=False)
        if info.st_nlink > 1:
            seen[key] = destination
        return destination
    shutil.copytree(source, target, symlinks=True, copy_function=copy_file)
    if sent != file_bytes:
        raise ValueError("Paced sysroot payload length disagrees with archive")
    return sent

def check_health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot
            or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip() != "0"):
        raise ValueError("Host health changed during sysroot staging")

def place_noreplace(source, destination):
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))

def metadata():
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(METADATA_URL, timeout=25) as r:
        data = json.loads(r.read(16384))
    generation = str(data["generation"])
    size = int(data["size"])
    if data.get("name") != DIGEST or data.get("bucket") != BUCKET:
        raise ValueError("Unexpected object scope")
    if not generation.isdigit() or len(generation) != 16 or not 0 < size <= CAP_ARCHIVE:
        raise ValueError("Object metadata bounds exceeded")
    return generation, size

def download(pkg, generation, size):
    url = MEDIA_URL + "?" + urllib.parse.urlencode({"alt":"media","generation":generation})
    h = hashlib.sha256()
    total = 0
    with urllib.request.build_opener(NoRedirect).open(url, timeout=25) as r, pkg.open("xb") as out:
        if r.status != 200 or int(r.headers.get("Content-Length", "-1")) != size:
            raise ValueError("Pinned compressed length differs")
        reported = r.headers.get("x-goog-generation")
        if reported is not None and reported != generation:
            raise ValueError("Unexpected generation")
        for block in iter(lambda: r.read(MIB // 4), b""):
            total += len(block)
            if total > size:
                raise ValueError("Compressed bounds exceeded")
            h.update(block)
            out.write(block)
    if total != size or h.hexdigest() != DIGEST:
        raise ValueError("Pinned SHA256 or size differs")

def inspect():
    generation, size = metadata()
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as scratch:
        pkg = Path(scratch) / "archive"
        download(pkg, generation, size)
        with tarfile.open(pkg, mode="r:*") as archive:
            _, profile = verified_tar_members(archive)
        profile.update(generation=generation, archive_bytes=size)
        print("stage=amd64-sysroot-hosted-verified", json.dumps(profile, sort_keys=True))
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            for k,v in profile.items():
                f.write(f"{k}={v}\n")

def stage(parent, boot):
    target = parent / "debian_bullseye_amd64-sysroot"
    if os.path.lexists(target):
        raise ValueError("Existing sysroot path preserved; inspect instead of overwrite")
    generation = os.environ["GENERATION"]
    size = int(os.environ["ARCHIVE_BYTES"])
    expected = {k: int(os.environ[k.upper()]) for k in ("member_count","file_bytes","largest")}
    if (len(generation)!=16 or not generation.isdigit() or not 0<size<=CAP_ARCHIVE
        or not 0<expected["member_count"]<=CAP_COUNT or not 0<expected["file_bytes"]<=CAP_FILES
        or not 0<expected["largest"]<=CAP_MEMBER):
        raise ValueError("Hosted receipt outside compiled-in bounds")
    required = expected["file_bytes"] + size + 128 * MIB
    if any(shutil.disk_usage(path).free < required for path in (parent, Path("/dev/shm"))):
        raise ValueError("Insufficient stage capacity")
    check_health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="chromium-amd64-sysroot-") as ram:
        ram = Path(ram)
        pkg = ram / "archive"
        root = ram / "unpacked"
        root.mkdir(mode=0o700)
        download(pkg, generation, size)
        with tarfile.open(pkg, mode="r:*") as archive:
            members, actual = verified_tar_members(archive)
            if actual != expected:
                raise ValueError("Archive profile differs from hosted receipt")
            archive.extractall(root, members=members, filter="data")
        if not has_amd64_libc(root):
            raise ValueError("Expected AMD64 libc not found")
        check_health(boot)
        with tempfile.TemporaryDirectory(dir=parent, prefix=".amd64-sysroot-staged-") as scratch:
            staged = Path(scratch) / "ready"
            sent = paced_copy(root, staged, expected["file_bytes"])
            if not has_amd64_libc(staged):
                raise ValueError("Expected AMD64 libc absent after paced copy")
            check_health(boot)
            place_noreplace(staged, target)
            if not has_amd64_libc(target):
                raise ValueError("Expected AMD64 libc absent after placement")
            print(f"stage=amd64-sysroot-placed-and-verified path={target.name} bytes={sent} sha256={DIGEST}", flush=True)

if __name__ == "__main__":
    if sys.argv[1:] == ["inspect"]:
        inspect()
    elif len(sys.argv)==4 and sys.argv[1]=="stage":
        stage(Path(sys.argv[2]),sys.argv[3])
    else:
        raise SystemExit("usage: guarded_amd64_sysroot.py inspect | stage <parent> <boot>")
