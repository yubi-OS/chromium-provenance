#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
parent="$root/src/third_party/llvm-build-tools"
test "$(realpath -e -- "$parent")" = "$parent"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$parent")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$root/src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$root/src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git hash-object --no-filters -- "$root/src/tools/clang/scripts/build.py")" = 37f3216ad044ea8e934330229ed86fd719caf596
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-aux-preflight\n' "$(date -u +%FT%TZ)" "$boot"
timeout --kill-after=10s 210s nice -n 19 ionice -c3 python3 -I -B scripts/ci/stage_native_aux_archive.py "$root" "$boot" "$PROFILE"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-aux-postflight\n' "$(date -u +%FT%TZ)" "$boot"
