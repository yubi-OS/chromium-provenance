#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
inter="$src/third_party/rust-toolchain-intermediate"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$inter" "$src/third_party/rust-src" "$inter/llvm-host-install" "$inter/native-vendor" "$src/third_party/rust-toolchain"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
done
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git -C "$src/third_party/rust-src" rev-parse HEAD)" = 41b321963cf979d564d4bb447d9a09347664659f
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
python3 -I -B scripts/ci/verify_native_llvm_receipt.py "$inter/llvm-host-install"
python3 -I -B - "$root" <<'PY'
import shutil,sys
if shutil.disk_usage(sys.argv[1]).free<80*1024**3:
    raise SystemExit('Insufficient free space for native C/D stage')
PY
case "$PHASE" in
  abseil|crubit-build|bindgen-build) limit=19800;;
  crubit-install|bindgen-install) limit=600;;
  *) exit 2;;
esac
boot=$(cat /proc/sys/kernel/random/boot_id)
bash scripts/ci/ensure_fresh_vendor_closure.sh "$root" "$boot"
printf '%s boot=%s stage=native-cd-preflight phase=%s\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
if [[ -e "$inter/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  timeout --kill-after=30s "$limit" nice -n 10 ionice -c3 python3 -I -B scripts/ci/fresh_native_rust_cd.py "$root" "$boot" "$PHASE"
else
  timeout --kill-after=30s "$limit" nice -n 10 ionice -c3 python3 -I -B scripts/ci/guarded_native_rust_cd.py "$root" "$boot" "$PHASE"
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-cd-postflight phase=%s\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
