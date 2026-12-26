#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$root")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
boot=$(cat /proc/sys/kernel/random/boot_id)
python3 -I -B scripts/ci/fresh_sync_checkout.py verify-sync "$root" "$boot"
work=$(mktemp -d /dev/shm/antimony-native-tsc.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
timeout --kill-after=5s 120s curl --fail --silent --show-error --location --max-redirs 2 --proto '=https' --proto-redir '=https' --max-filesize 128000000 \
  -o "$work/tsc.tgz" 'https://registry.npmjs.org/@typescript/typescript-linux-arm64/-/typescript-linux-arm64-7.0.2.tgz'
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=10s 300s nice -n 19 ionice -c3 python3 -I -B scripts/ci/fresh_sync_host_tools.py "$root" "$work/tsc.tgz"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
