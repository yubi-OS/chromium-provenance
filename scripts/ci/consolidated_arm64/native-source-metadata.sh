#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
for d in "$src/third_party/rust-src" "$src/third_party/llvm"; do
  test "$(realpath -e -- "$d")" = "$d"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$d")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
done
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-source-metadata-preflight\n' "$(date -u +%FT%TZ)" "$boot"
timeout --kill-after=5s 90s python3 -I -B - "$src" "$boot" <<'PY'
import datetime, hashlib, os, stat, subprocess, sys, tempfile
from pathlib import Path

BASE = "96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9"
PREPARED = "41b321963cf979d564d4bb447d9a09347664659f"
PREPARED_TREE = "d4617340246e3c71b77684125731f2152f4d9185"
LLVM = "c3223914b50811fb3be915840f06456acb83d096"
CARGO_BEFORE = "fa744c895477fc6b9a129fa6a40ada8bab98fa1c"
CARGO_AFTER = "105832fcffa3652ea9c90c406fc9dd501c50a856"

def health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip()!=boot
            or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip()!="0"):
        raise ValueError("Host health changed")

def git(p,*args):
    return subprocess.check_output(["git","-C",str(p),"-c","core.preloadIndex=false","-c","index.threads=1",*args],timeout=12).decode().strip()

def real(p,dev,kind):
    s=p.lstat()
    if p.resolve(strict=True)!=p or s.st_dev!=dev or s.st_uid!=os.getuid():
        raise ValueError("Unexpected path owner, device or symlink")
    if kind=="dir" and not stat.S_ISDIR(s.st_mode):
        raise ValueError("Expected real directory")
    if kind=="file" and not stat.S_ISREG(s.st_mode):
        raise ValueError("Expected regular file")
    return s

def blob(raw):
    return hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()

def info(repo,pin,utc):
    result=git(repo,"log","-1","--format=%H %cI",pin).split()
    if len(result)!=2 or result[0]!=pin:
        raise ValueError("Pinned commit metadata differs")
    date=datetime.datetime.fromisoformat(result[1])
    if utc:
        date=date.astimezone(datetime.timezone.utc)
    return f"{pin}\n{pin[:9]}\n{date:%Y-%m-%d}\n".encode()

def existing(p,dev):
    if not os.path.lexists(p):
        return None
    s=real(p,dev,"file")
    if s.st_size>16384:
        raise ValueError("Existing metadata exceeds reviewed bound")
    return p.read_bytes()

def put(p,dev,expected,boot,old=None):
    real(p.parent,dev,"dir")
    previous=existing(p,dev)
    if previous==expected:
        return "existing-identical"
    if previous!=old:
        raise ValueError(f"Existing unexpected metadata preserved: {p.name}")
    fd,tmp=tempfile.mkstemp(prefix=".metadata-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(expected);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,0o644)
        health(boot)
        if existing(p,dev)!=old:
            raise ValueError("Destination changed; preserving")
        if old is None:
            os.link(tmp,p,follow_symlinks=False)
        else:
            # Only exact reviewed generated Rust checkout preimage.
            os.replace(tmp,p)
        if existing(p,dev)!=expected:
            raise ValueError("Placed metadata readback differs")
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)
    return "placed"

def main(src,boot):
    dev=src.stat().st_dev
    rust,llvm=src/"third_party/rust-src",src/"third_party/llvm"
    for p in (rust,llvm):
        real(p,dev,"dir")
    if git(rust,"rev-parse","HEAD")!=PREPARED or git(rust,"rev-parse","HEAD^{tree}")!=PREPARED_TREE:
        raise ValueError("Rust prepared revision/tree differs")
    if git(llvm,"rev-parse","HEAD")!=LLVM:
        raise ValueError("LLVM exact base revision differs")
    build=src/"tools/clang/scripts/build.py"
    real(build,dev,"file")
    if git(src,"hash-object","--no-filters","--","tools/clang/scripts/build.py") not in ("5f89b36301a9fa7bc689acea9a73a6d1fcc3b945", "37f3216ad044ea8e934330229ed86fd719caf596"):
        raise ValueError("Upstream commit metadata writer source differs")
    rustinfo,llvminfo=info(rust,BASE,False),info(llvm,LLVM,True)
    cargo=rust/"src/bootstrap/Cargo.toml"
    real(cargo,dev,"file")
    if git(rust,"ls-tree",PREPARED,"--","src/bootstrap/Cargo.toml").split()[2]!=CARGO_BEFORE:
        raise ValueError("Cargo manifest prepared tree differs")
    raw=existing(cargo,dev)
    if blob(raw)==CARGO_BEFORE:
        fixed=b"".join(l for l in raw.splitlines(keepends=True) if l.rstrip(b"\n")!=b"debug = 0")
        if blob(fixed)!=CARGO_AFTER:
            raise ValueError("Exact bootstrap Cargo postimage differs")
    elif blob(raw)==CARGO_AFTER:
        fixed=raw
    else:
        raise ValueError("Unexpected Cargo manifest preserved")
    for p,data in ((rust/"git-commit-info",rustinfo),(llvm/"git-commit-info",llvminfo)):
        value=existing(p,dev)
        if value not in (None,data):
            raise ValueError("Existing commit-info differs, preserving")
    health(boot)
    for p,data in ((rust/"git-commit-info",rustinfo),(llvm/"git-commit-info",llvminfo)):
        status=put(p,dev,data,boot)
        print(f"stage=native-commit-info-verified path={p} status={status} sha256={hashlib.sha256(data).hexdigest()}",flush=True)
    status=put(cargo,dev,fixed,boot,old=raw)
    print(f"stage=native-rust-bootstrap-workaround-verified blob={CARGO_AFTER} status={status}",flush=True)
    health(boot)

if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-source-metadata-postflight\n' "$(date -u +%FT%TZ)" "$boot"
