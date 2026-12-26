#!/usr/bin/env bash
# Validate current-boot vendor evidence before starting a time-limited build phase.
set -euo pipefail
root=$1; boot=$2
test "$root" = /srv/chromium-ci/chromium-build
test "$(realpath -e -- "$root")" = "$root"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$root")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
inter="$root/src/third_party/rust-toolchain-intermediate"
if [[ -e "$inter/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  control="$inter/.native-vendor-control"
  test -f "$control/fresh-origin.json" && test ! -L "$control/fresh-origin.json"
  if [[ ! -e "$control/closure-$boot.json" ]]; then
    timeout --kill-after=15s 1800s nice -n 19 ionice -c3 python3 -I -B scripts/ci/fresh_native_vendor_closure.py "$root" scripts/ci/native-lock-manifest.json scripts/ci/native-vendor-artifacts.json "$boot"
  fi
  test -f "$control/closure-$boot.json" && test ! -L "$control/closure-$boot.json"
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
