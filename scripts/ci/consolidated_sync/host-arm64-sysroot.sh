#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
p="$root/src/build/linux"
test "$(realpath -e -- "$p")" = "$p"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$root/src" rev-parse --verify HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$root/src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=sysroot-preflight\n' "$(date -u +%FT%TZ)" "$boot"
limit=280
if [[ -f "$root/.antimony-fresh-checkout.json" ]]; then limit=540; fi
timeout --kill-after=10s "$limit" nice -n 19 ionice -c3 python3 -I -B - "$p" "$boot" <<'PY'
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
import urllib.request
from pathlib import Path

MIB = 1024 * 1024
DIGEST = "278c36fe3a785d7f89fbe3f46956899a3bd49fe665f68dc667d6f626a951fcd6"
GENERATION = "1792192630237696"
ARCHIVE_BYTES = 18015920
FILE_BYTES = 189192640
MEMBER_COUNT = 20323
sys.path.insert(0,str(Path(os.environ['GITHUB_WORKSPACE'])/'scripts/ci'))
import fresh_staged_tree as seal_tree
ARCHIVE_ID={'sha256':DIGEST,'generation':GENERATION,'archive_bytes':ARCHIVE_BYTES}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Redirect refused for the reviewed public object")

def verified_tar_members(archive):
    members = archive.getmembers()
    if len(members) != MEMBER_COUNT:
        raise ValueError("Archive member count differs from hosted receipt")
    names = set()
    total = 0
    for m in members:
        raw = m.name
        name = posixpath.normpath(raw)
        if not raw or len(raw) > 1024 or raw.startswith("/") or ".." in raw.split("/") or name in names:
            raise ValueError("Unsafe or duplicate sysroot member")
        names.add(name)
        if m.isfile():
            total += m.size
            if m.size < 0 or m.size > 4425408 or total > FILE_BYTES:
                raise ValueError("Archive file bounds exceeded")
        elif m.issym() or m.islnk():
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name) if m.issym() else "", m.linkname))
            if not m.linkname or m.linkname.startswith("/") or target == ".." or target.startswith("../"):
                raise ValueError("Archive link escapes the sysroot")
        elif not m.isdir():
            raise ValueError("Unexpected archive metadata type")
    if total != FILE_BYTES:
        raise ValueError("Expanded file bytes differ from hosted receipt")
    return members

def has_native_libc(directory):
    for rel in ("usr/lib/aarch64-linux-gnu/libc.so.6", "lib/aarch64-linux-gnu/libc.so.6"):
        path = directory / rel
        if not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(directory) or not resolved.is_file():
            raise ValueError("libc sentinel escapes staged sysroot")
        with resolved.open("rb") as stream:
            head = stream.read(20)
        if (len(head) == 20 and head[:6] == b"\x7fELF\x02\x01"
                and int.from_bytes(head[18:20], "little") == 183):
            return True
    return False

def paced_copy(source, target):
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
                if sent + len(block) > FILE_BYTES:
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
    if sent != FILE_BYTES:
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

def main(parent, boot):
    target = parent / "debian_bullseye_arm64-sysroot"
    fresh=(parent.parents[2]/".antimony-fresh-checkout.json").is_file()
    if os.path.lexists(target):
        if not fresh:raise ValueError("Existing sysroot path preserved; review rather than overwrite")
        check_health(boot)
        seal_tree.verify(target,ARCHIVE_ID,MEMBER_COUNT*2,FILE_BYTES*2)
        check_health(boot)
        print("stage=fresh-arm64-browser-sysroot-reused",flush=True);return
    if any(shutil.disk_usage(path).free < 512 * MIB for path in (parent, Path("/dev/shm"))):
        raise ValueError("Insufficient measured scratch capacity")
    url = ("https://storage.googleapis.com/download/storage/v1/b/chrome-linux-sysroot/o/"
           + DIGEST + "?alt=media&generation=" + GENERATION)
    check_health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="chromium-sysroot-") as ram:
        ram = Path(ram)
        pkg = ram / "archive"
        root = ram / "unpacked"
        root.mkdir(mode=0o700)
        h = hashlib.sha256()
        total = 0
        with urllib.request.build_opener(NoRedirect).open(url, timeout=25) as r, pkg.open("xb") as out:
            if r.status != 200 or int(r.headers.get("Content-Length", "-1")) != ARCHIVE_BYTES:
                raise ValueError("Pinned compressed length differs")
            gen = r.headers.get("x-goog-generation")
            if gen is not None and gen != GENERATION:
                raise ValueError("Unexpected package generation")
            for block in iter(lambda: r.read(MIB // 4), b""):
                total += len(block)
                if total > ARCHIVE_BYTES:
                    raise ValueError("Pinned archive download bound exceeded")
                h.update(block)
                out.write(block)
        if total != ARCHIVE_BYTES or h.hexdigest() != DIGEST:
            raise ValueError("Pinned compressed checksum or size differs")
        print(f"stage=sysroot-archive-verified generation={GENERATION} bytes={total}", flush=True)
        with tarfile.open(pkg, mode="r:*") as archive:
            members = verified_tar_members(archive)
            archive.extractall(root, members=members, filter="data")
        if not has_native_libc(root):
            raise ValueError("Expected AArch64 libc not found in verified archive")
        check_health(boot)
        with tempfile.TemporaryDirectory(dir=parent, prefix=".sysroot-staged-") as scratch:
            staged = Path(scratch) / "ready"
            sent = paced_copy(root, staged)
            if not has_native_libc(staged):
                raise ValueError("Expected native libc absent after paced copy")
            check_health(boot)
            if fresh:seal_tree.seal(staged,root,target,ARCHIVE_ID,MEMBER_COUNT*2,FILE_BYTES*2)
            place_noreplace(staged, target)
            if not has_native_libc(target):
                raise ValueError("Expected native libc absent after atomic placement")
            print(f"stage=sysroot-placed-and-verified path={target.name} bytes={sent}", flush=True)

if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=sysroot-postflight\n' "$(date -u +%FT%TZ)" "$boot"
