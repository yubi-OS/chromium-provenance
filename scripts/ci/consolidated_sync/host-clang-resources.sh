#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
test "$(realpath -e -- "$src")" = "$src"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$src")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse --verify HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=clang-resource-preflight\n' "$(date -u +%FT%TZ)" "$boot"
limit=180
if [[ -f "$root/.antimony-fresh-checkout.json" ]]; then limit=480; fi
timeout --kill-after=5s "$limit" nice -n 19 ionice -c3 python3 -I -B - "$src" "$boot" <<'PY'
import ctypes
import hashlib
import os
import posixpath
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
sys.path.insert(0,str(Path(os.environ["GITHUB_WORKSPACE"])/"scripts/ci"))
import fresh_staged_tree as seal_tree
ARCHIVE_ID={"sha256":DIGEST,"generation":GENERATION,"archive_bytes":COMPRESSED}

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

def safe_parent(src):
    parent = src
    dev = src.stat().st_dev
    for name in ("third_party", "llvm-build", "Release+Asserts", "lib", "clang"):
        parent /= name
        if not os.path.lexists(parent):
            parent.mkdir(mode=0o755)
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_dev != dev or info.st_uid != os.getuid():
            raise ValueError("Resource parent is not owned, real, same-device")
    return parent

def copy_paced(source, target, limit):
    count = 0
    start = time.monotonic()
    def cp(a, b):
        nonlocal count
        if not stat.S_ISREG(os.stat(a, follow_symlinks=False).st_mode):
            raise ValueError("Unexpected resource file type")
        with open(a, "rb") as i, open(b, "xb") as o:
            for block in iter(lambda: i.read(MIB // 4), b""):
                if count + len(block) > limit or count + len(block) > 24 * MIB:
                    raise ValueError("Resource copy exceeds measured bytes")
                time.sleep(max(0, (count + len(block)) / (3 * MIB) - (time.monotonic() - start)))
                if o.write(block) != len(block):
                    raise IOError("Short SD write")
                count += len(block)
        return b
    shutil.copytree(source, target, symlinks=True, copy_function=cp)
    if count != limit:
        raise ValueError("Resource copy did not match measured bytes")
    return count

def replace_none(source, destination):
    libc = ctypes.CDLL(None, use_errno=True)
    fn = libc.renameat2
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(-100, os.fsencode(source), -100, os.fsencode(destination), 1):
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), str(destination))

def main(src, boot):
    fresh=(src.parent/".antimony-fresh-checkout.json").is_file()
    target=src/"third_party/llvm-build/Release+Asserts/lib/clang/24"
    if fresh and os.path.lexists(target):
        health(boot)
        seal_tree.verify(target,ARCHIVE_ID,200,24*MIB)
        health(boot)
        print("stage=fresh-initial-clang-resources-reused",flush=True);return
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
        parent = safe_parent(src)
        target = parent / "24"
        if os.path.lexists(target):
            raise ValueError("Existing resource directory preserved")
        with tempfile.TemporaryDirectory(dir=parent, prefix=".clang-resource-") as tmp:
            stage = Path(tmp) / "ready"
            copy_paced(unpacked, stage, count)
            health(boot)
            if fresh:seal_tree.seal(stage,unpacked,target,ARCHIVE_ID,200,24*MIB)
            replace_none(stage, target)
        for rel in ("share/cfi_ignorelist.txt", f"lib/{ARM}/libclang_rt.builtins.a", f"lib/{X86}/libclang_rt.builtins.a"):
            if not (target / rel).is_file():
                raise ValueError("Installed resource sentinel missing")
        print(f"stage=clang-resource-placed-and-verified bytes={count}", flush=True)

if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=clang-resource-postflight\n' "$(date -u +%FT%TZ)" "$boot"
