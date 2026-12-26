#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
inter="$src/third_party/rust-toolchain-intermediate"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$inter" "$src/third_party/rust-src" "$inter/llvm-host-install"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
done
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git -C "$src/third_party/rust-src" rev-parse HEAD)" = 41b321963cf979d564d4bb447d9a09347664659f
python3 -I -B scripts/ci/verify_native_llvm_receipt.py "$inter/llvm-host-install"
test -x "$inter/llvm-host-install/bin/llvm-config"
"$inter/llvm-host-install/bin/llvm-config" --version | grep -E '^24\.'
boot=$(cat /proc/sys/kernel/random/boot_id)
if [[ -e "$inter/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  timeout --kill-after=10s 1800s nice -n 19 ionice -c3 python3 -I -B scripts/ci/fresh_native_vendor_closure.py "$root" scripts/ci/native-lock-manifest.json scripts/ci/native-vendor-artifacts.json "$boot"
else
  timeout --kill-after=10s 360s nice -n 19 ionice -c3 python3 -I -B scripts/ci/finalize_native_vendor.py "$root" scripts/ci/native-lock-manifest.json scripts/ci/native-vendor-artifacts.json "$boot"
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-vendor-closure-postflight\n' "$(date -u +%FT%TZ)" "$boot"
