#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
test "$(dpkg --print-architecture)" = arm64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
device='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for dir in / /etc /usr /usr/bin /var /var/lib/dpkg /var/cache/apt /var/log "$root"; do
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$dir")" = "$device"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-linker-preflight\n' "$(date -u +%FT%TZ)" "$boot"
export LC_ALL=C
opts=(-o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= -o DPkg::Lock::Timeout=0 -o Acquire::Retries=0 -o Acquire::http::Dl-Limit=3072 -o Acquire::https::Dl-Limit=3072 --no-install-recommends --no-remove --no-upgrade)
pkgs=(lld=1:22.1.6-71ubuntu2 lld-22=1:22.1.8-1ubuntu1)
sim=$(timeout --kill-after=2s 25s apt-get "${opts[@]}" --simulate install "${pkgs[@]}")
python3 -I -B - "$sim" <<'PY'
import re,sys
lines=sys.argv[1].splitlines()
allowed={'lld=1:22.1.6-71ubuntu2','lld-22=1:22.1.8-1ubuntu1'}
totals=[re.fullmatch(r'0 upgraded, (\d+) newly installed, 0 to remove and \d+ not upgraded\.',x) for x in lines]
totals=[x for x in totals if x]
if len(totals)!=1 or any(x.startswith(('Remv ','Purg ')) for x in lines): raise SystemExit('Unexpected package plan')
added=[]
for x in lines:
    if x.startswith('Inst '):
        m=re.fullmatch(r'Inst ([a-z0-9+.-]+) \(([^ ]+) Ubuntu:26\.10/stonking \[arm64\]\)',x)
        if not m or f'{m[1]}={m[2]}' not in allowed: raise SystemExit('Unreviewed install')
        added.append(f'{m[1]}={m[2]}')
if len(added)!=int(totals[0][1]) or len(set(added))!=len(added):raise SystemExit('Unexpected operations')
print('Reviewed exact packages: '+','.join(added))
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=15s 240s nice -n 19 ionice -c3 sudo -n env LC_ALL=C DEBIAN_FRONTEND=noninteractive apt-get "${opts[@]}" --assume-yes -o Dpkg::Options::=--force-confold install "${pkgs[@]}"
test "$(dpkg-query -W -f='${Version}' lld)" = '1:22.1.6-71ubuntu2'
test "$(dpkg-query -W -f='${Version}' lld-22)" = '1:22.1.8-1ubuntu1'
file -L /usr/bin/ld.lld | grep -F 'ARM aarch64'
/usr/bin/ld.lld --version
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
work=$(mktemp -d /dev/shm/chromium-lld.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
printf 'int main(){return 0;}\n' > "$work/test.cc"
src="$root/src"
tools="$src/third_party/llvm-build-tools"
inter="$src/third_party/rust-toolchain-intermediate"
/usr/bin/clang++ --sysroot="$tools/debian_bullseye_arm64_sysroot" -fuse-ld=lld "$work/test.cc" -o "$work/probe"
file -L "$work/probe" | grep -F 'ARM aarch64'
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-linker-prerequisite-verified\n' "$(date -u +%FT%TZ)" "$boot"
