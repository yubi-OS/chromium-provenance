#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
test "$(realpath -e -- "$src/third_party")" = "$src/third_party"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$src/third_party")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse --verify HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-host-sysroot-preflight\n' "$(date -u +%FT%TZ)" "$boot"
target="$src/third_party/llvm-build-tools/debian_bullseye_arm64_sysroot"
receipt="$root/.antimony-fresh-llvm-sysroot.json"
receipt_check() {
  python3 -I -B - "$target" "$receipt" "$1" "$GITHUB_WORKSPACE/scripts/ci/stage_native_host_sysroot.py" <<'PY'
import importlib.util,json,os,stat,sys
from pathlib import Path
target,receipt,mode,helper=map(str,sys.argv[1:])
target=Path(target);receipt=Path(receipt)
spec=importlib.util.spec_from_file_location('sysroot_stage',helper)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
s=target.lstat()
if not stat.S_ISDIR(s.st_mode) or target.resolve()!=target or s.st_uid!=os.getuid():
    raise ValueError('Unexpected sysroot')
if (target/'stamp').is_symlink() or (target/'stamp').read_text()!='308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f\n' or not m.native_libc(target):
    raise ValueError('Native sysroot identity differs')
d={'archive':'308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f','path':str(target),'device':s.st_dev,'inode':s.st_ino}
raw=(json.dumps(d,sort_keys=True,separators=(',',':'))+'\n').encode()
if os.path.lexists(receipt):
    r=receipt.lstat()
    if not stat.S_ISREG(r.st_mode) or receipt.resolve()!=receipt or r.st_uid!=os.getuid() or r.st_nlink!=1 or r.st_dev!=s.st_dev or receipt.read_bytes()!=raw:
        raise ValueError('Existing sysroot receipt differs')
elif mode=='create':
    with receipt.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
else:raise ValueError('Existing unreceipted sysroot preserved')
PY
}
if [ -e "$target" ] || [ -L "$target" ] || [ -e "$receipt" ] || [ -L "$receipt" ]; then
  receipt_check verify
  test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
  test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
  exit 0
fi
completed=0
for attempt in $(seq 1 16); do
  test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
  test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
  if ! output=$(timeout --kill-after=10s 460s nice -n 19 ionice -c3 python3 -I -B scripts/ci/stage_native_host_sysroot.py "$root" "$boot"); then
    printf '%s\n' "$output"
    exit 1
  fi
  printf '%s\n' "$output"
  if grep -Fq "stage=native-host-sysroot-placed-and-verified path=$src/third_party/llvm-build-tools/debian_bullseye_arm64_sysroot " <<< "$output"; then
    completed=1
    break
  fi
  grep -Fq 'stage=native-host-sysroot-deferred remaining=' <<< "$output"
  sleep 5
done
test "$completed" = 1
receipt_check create
test "$(cat "$src/third_party/llvm-build-tools/debian_bullseye_arm64_sysroot/stamp")" = 308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-host-sysroot-postflight\n' "$(date -u +%FT%TZ)" "$boot"
