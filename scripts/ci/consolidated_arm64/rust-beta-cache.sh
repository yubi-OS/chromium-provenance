#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
rust="$src/third_party/rust-src"
test "$(realpath -e -- "$rust")" = "$rust"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$rust")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
rhead=$(git -C "$rust" rev-parse HEAD)
case "$rhead" in 96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9|41b321963cf979d564d4bb447d9a09347664659f) ;; *) exit 2;; esac
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=rust-beta-cache-preflight\n' "$(date -u +%FT%TZ)" "$boot"
timeout --kill-after=10s 330s nice -n 19 ionice -c3 python3 -I -B - "$rust" "$boot" <<'PY'
import hashlib, os, shutil, stat, sys, tempfile, time, urllib.request
from pathlib import Path

MIB = 1024**2
DATE = "2026-09-29"
STAGE0 = "84cb05d6b379ca6409e82a11e2cf19ffe3a4414a36be85de53ad7ecc78181f2f"
ARCHIVES = (
    ("cargo-beta-aarch64-unknown-linux-gnu.tar.xz", 10562532, "69eae56c755c9d90a1e35d38e22d43b46e204913d237c5c2ea9001906a273db5"),
    ("rust-std-beta-aarch64-unknown-linux-gnu.tar.xz", 31541608, "e991bfc2818af00b53cfac0535d094135712339b8f1289186a6d0f8d209ff351"),
    ("rustc-beta-aarch64-unknown-linux-gnu.tar.xz", 69388928, "ecc23a873a11fcbe2b81e47763204f93a1f91e551c0fa8766262ffa2cc3d0538"),
)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Unexpected redirect from pinned Rust archive")

def health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot
            or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip() != "0"):
        raise ValueError("Host health changed")

def real_dir(p, dev, create=False):
    if create and not os.path.lexists(p):
        p.mkdir(mode=0o755)
    s = p.lstat()
    if p.resolve(strict=True) != p or not stat.S_ISDIR(s.st_mode) or s.st_dev != dev or s.st_uid != os.getuid():
        raise ValueError(f"Not an owned real same-device directory: {p}")

def verified_file(p, dev, size, digest):
    if not os.path.lexists(p):
        return False
    s = p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_dev != dev or s.st_uid != os.getuid() or s.st_size != size:
        raise ValueError(f"Preserving existing unexpected archive: {p.name}")
    with p.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise ValueError(f"Preserving existing different archive: {p.name}")
    return True

def download(opener, name, size, digest, ram):
    url = f"https://static.rust-lang.org/dist/{DATE}/{name}"
    p = ram / name
    h = hashlib.sha256()
    actual = 0
    with opener.open(url, timeout=25) as response, p.open("xb") as out:
        if response.status != 200 or int(response.headers.get("Content-Length", "-1")) != size:
            raise ValueError("Pinned compressed size/status differs")
        for block in iter(lambda: response.read(MIB//4), b""):
            actual += len(block)
            if actual > size:
                raise ValueError("Archive size exceeded")
            h.update(block)
            out.write(block)
    if actual != size or h.hexdigest() != digest:
        raise ValueError("Pinned compressed archive mismatch")
    return p

def install(p, target, dev, size, digest, boot):
    if verified_file(target, dev, size, digest):
        return False
    fd, name = tempfile.mkstemp(prefix=".stage0-", dir=target.parent)
    try:
        sent, start = 0, time.monotonic()
        with os.fdopen(fd, "wb") as out, p.open("rb") as src:
            for block in iter(lambda: src.read(MIB//4), b""):
                sent += len(block)
                if sent > size:
                    raise ValueError("Paced archive size exceeded")
                time.sleep(max(0, sent/(3*MIB) - (time.monotonic()-start)))
                if out.write(block) != len(block):
                    raise IOError("Short cache write")
            out.flush()
            os.fsync(out.fileno())
        os.chmod(name, 0o644)
        if sent != size or not verified_file(Path(name), dev, size, digest):
            raise ValueError("Staged archive mismatch")
        health(boot)
        os.link(name, target, follow_symlinks=False)
        if not verified_file(target, dev, size, digest):
            raise ValueError("Archive absent after placement")
    finally:
        os.unlink(name)
    return True

def main(rust, boot):
    dev = rust.stat().st_dev
    real_dir(rust, dev)
    manifest = rust / "src/stage0"
    if manifest.resolve(strict=True) != manifest or not manifest.is_file() or manifest.stat().st_dev != dev:
        raise ValueError("Pinned stage0 manifest path differs")
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != STAGE0:
        raise ValueError("Pinned stage0 manifest hash differs")
    lines = set(raw.decode("utf-8").splitlines())
    for name, size, digest in ARCHIVES:
        if f"dist/{DATE}/{name}={digest}" not in lines:
            raise ValueError("Archive not pinned in the stage0 manifest")
    if any(shutil.disk_usage(p).free < 512*MIB for p in (rust, Path("/dev/shm"))):
        raise ValueError("Insufficient measured free space")
    health(boot)
    target = rust
    for child in ("build", "cache", DATE):
        target /= child
        real_dir(target, dev, create=True)
    opener = urllib.request.build_opener(NoRedirect)
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="chromium-stage0-cache.") as tmp:
        for name, size, digest in ARCHIVES:
            health(boot)
            dst = target / name
            if verified_file(dst, dev, size, digest):
                status = "existing-identical"
            else:
                p = download(opener, name, size, digest, Path(tmp))
                status = "placed" if install(p, dst, dev, size, digest, boot) else "existing-identical"
            print(f"stage=rust-beta-archive-verified path={name} bytes={size} sha256={digest} status={status}", flush=True)
        health(boot)

if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=rust-beta-cache-postflight\n' "$(date -u +%FT%TZ)" "$boot"
