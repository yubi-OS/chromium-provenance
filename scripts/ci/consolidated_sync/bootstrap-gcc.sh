#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
test "$(dpkg --print-architecture)" = arm64
device='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for dir in / /etc /usr /usr/bin /var /var/lib/dpkg /var/lib/apt /var/cache/apt /var/log /srv/chromium-ci/chromium-build; do
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$dir")" = "$device"
done
test "$(findmnt -n -o FSTYPE -T /tmp)" = tmpfs
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-tools-preflight\n' "$(date -u +%FT%TZ)" "$boot"
export LC_ALL=C
apt_opts=(
  -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=
  -o DPkg::Lock::Timeout=0 -o Acquire::Retries=0
  -o Acquire::http::Dl-Limit=3072 -o Acquire::https::Dl-Limit=3072
  --no-install-recommends --no-remove --no-upgrade
)
case "$BOOTSTRAP_BATCH" in
  gcc) top=(build-essential=12.12ubuntu5); bins=(/usr/bin/cc /usr/bin/c++ /usr/bin/gcc /usr/bin/g++ /usr/bin/make);;
  cmake) top=(cmake=4.3.4-1ubuntu1 pkg-config=2.5.1-4 zlib1g-dev=1:1.3.dfsg+really1.3.2-3ubuntu1.1 libssl-dev=4.0.3-1ubuntu1); bins=(/usr/bin/cmake /usr/bin/pkg-config);;
  clang) top=(clang=1:22.1.6-71ubuntu2); bins=(/usr/bin/clang);;
  llvm) top=(llvm=1:22.1.6-71ubuntu2); bins=(/usr/bin/llvm-ar);;
  *) exit 2;;
esac
allowed=(
    libcc1-0=16.2.0-3ubuntu1
    libitm1=16.2.0-3ubuntu1
    libasan8=16.2.0-3ubuntu1
    liblsan0=16.2.0-3ubuntu1
    libtsan2=16.2.0-3ubuntu1
    libubsan1=16.2.0-3ubuntu1
    libhwasan0=16.2.0-3ubuntu1
    libgcc-15-dev=15.3.0-4ubuntu1
    gcc-15-aarch64-linux-gnu=15.3.0-4ubuntu1
    gcc-15=15.3.0-4ubuntu1
    gcc-aarch64-linux-gnu=4:15.2.0-5ubuntu1
    gcc=4:15.2.0-5ubuntu1
    libstdc++-15-dev=15.3.0-4ubuntu1
    g++-15-aarch64-linux-gnu=15.3.0-4ubuntu1
    g++-15=15.3.0-4ubuntu1
    g++-aarch64-linux-gnu=4:15.2.0-5ubuntu1
    g++=4:15.2.0-5ubuntu1
    make=4.4.1-3
    libdpkg-perl=1.23.7ubuntu2.1
    bzip2=1.0.8-6ubuntu0.26.10.1
    lto-disabled-list=84
    dpkg-dev=1.23.7ubuntu2.1
    build-essential=12.12ubuntu5
    libgc1=1:8.2.12-1
    libobjc4=16.2.0-3ubuntu1
    libobjc-15-dev=15.3.0-4ubuntu1
    libclang-common-22-dev=1:22.1.8-1ubuntu1
    llvm-22-linker-tools=1:22.1.8-1ubuntu1
    clang-22=1:22.1.8-1ubuntu1
    clang=1:22.1.6-71ubuntu2
    libjsoncpp26=1.9.8-2
    librhash1=1.4.6-1.1
    cmake=4.3.4-1ubuntu1
    libpkgconf7=2.5.1-4
    llvm-22-runtime=1:22.1.8-1ubuntu1
    llvm-runtime=1:22.1.6-71ubuntu2
    libpfm4=4.13.0+git106-g3e4031b-1ubuntu1
    llvm-22=1:22.1.8-1ubuntu1
    llvm=1:22.1.6-71ubuntu2
    pkgconf-bin=2.5.1-4
    pkgconf=2.5.1-4
    pkg-config=2.5.1-4
    zlib1g-dev=1:1.3.dfsg+really1.3.2-3ubuntu1.1
    libssl-dev=4.0.3-1ubuntu1
)
plan=$(timeout --kill-after=2s 25s apt-get "${apt_opts[@]}" --simulate install "${top[@]}")
pending=$(printf '%s\n' "${allowed[@]}" | timeout 10s python3 -I -B -c '
import re
import sys
allowed = set(line.strip() for line in sys.stdin if line.strip())
p = sys.argv[1].splitlines()
totals = [re.fullmatch(r"0 upgraded, (\d+) newly installed, 0 to remove and \d+ not upgraded\.", x) for x in p]
totals = [x for x in totals if x]
if len(totals) != 1 or any(x.startswith(("Remv ", "Purg ")) for x in p):
    raise SystemExit("Unexpected APT upgrade/removal plan")
pending = set()
for x in p:
    if not x.startswith("Inst "):
        continue
    m = re.match(r"^Inst ([a-z0-9+.-]+) \(([^ ]+) Ubuntu:26\.10/stonking(?:-updates(?:, Ubuntu:26\.10/stonking-security)?)? \[(arm64|all)\]\)", x)
    if m is None or (f"{m[1]}={m[2]}") not in allowed:
        raise SystemExit("APT plan differs from reviewed package, version or source")
    pending.add(f"{m[1]}={m[2]}")
if len(pending) != int(totals[0][1]):
    raise SystemExit("APT plan has duplicate or unreviewed operations")
for item in sorted(pending):
    print(item)
' "$plan")
# Bound the actual selected plan before APT writes. No package cache writes in apt-cache.
timeout --kill-after=2s 45s python3 -I -B - "$pending" <<'SIZE_PLAN'
import subprocess, sys
pending = [p for p in sys.argv[1].splitlines() if p]
assert len(pending) <= 24, "bootstrap package count exceeds cap"
total = installed = 0
for entry in pending:
    output = subprocess.check_output(["apt-cache", "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=", "show", entry], text=True, timeout=8)
    sizes = set()
    for stanza in output.strip().split("\n\n"):
        d = dict(line.split(": ", 1) for line in stanza.splitlines() if ": " in line and not line.startswith(" "))
        if d.get("Package") == entry.split("=", 1)[0] and d.get("Version") == entry.split("=", 1)[1] and d.get("Architecture") in ("arm64", "all"):
            if "Size" in d and "Installed-Size" in d:
                sizes.add((int(d["Size"]), int(d["Installed-Size"])*1024))
    assert len(sizes) == 1, f"ambiguous APT metadata for {entry}"
    size, expanded = sizes.pop()
    assert size > 0 and expanded > 0
    total += size; installed += expanded
    print(f"stage=bootstrap-reviewed-package {entry} bytes={size} installed_bytes={expanded}", flush=True)
print(f"stage=bootstrap-budget count={len(pending)} compressed_bytes={total} installed_bytes={installed}", flush=True)
assert total <= 96*1024**2 and installed <= 400*1024**2, "bootstrap package group exceeds byte cap"
SIZE_PLAN
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
nice -n 19 ionice -c3 sudo -n env LC_ALL=C DEBIAN_FRONTEND=noninteractive \
  apt-get "${apt_opts[@]}" --assume-yes -o Dpkg::Options::=--force-confold install "${top[@]}"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
readback=$(dpkg-query -W -f='${Package}=${Version}\t${db:Status-Abbrev}\n' "${top[@]%%=*}")
printf '%s\n' "$readback"
for item in "${top[@]}"; do
  printf '%s\n' "$readback" | awk -v want="$item" 'BEGIN {ok=0} $1==want && $2=="ii" {ok=1} END {exit !ok}'
done
for bin in "${bins[@]}"; do
  test -x "$bin"
  file -L "$bin" | grep -F 'ARM aarch64'
done
printf '%s boot=%s stage=native-tools-verified\n' "$(date -u +%FT%TZ)" "$boot"
