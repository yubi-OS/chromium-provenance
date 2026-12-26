#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(realpath -e -- "$src")" = "$src"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$src")" = "$medium"
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
boot=$(cat /proc/sys/kernel/random/boot_id)
bash scripts/ci/ensure_fresh_vendor_closure.sh "$root" "$boot"
printf '%s boot=%s stage=guarded-amd64-release-preflight phase=%s\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
if [[ "${NORMAL_ALL:-false}" = true ]]; then
  test -f "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json"
fi
case "$PHASE" in
  configure|verify) seconds=1800;;
  build) seconds=20700;;
  deb|rpm) seconds=7200;;
  *) exit 2;;
esac
if [[ -e "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  timeout --kill-after=30s "$seconds"s nice -n 19 ionice -c3 python3 -I -B scripts/ci/fresh_amd64_release.py "$PHASE" "$root" "$boot" "$GITHUB_WORKSPACE"
else
  timeout --kill-after=30s "$seconds"s nice -n 19 ionice -c3 python3 -I -B scripts/ci/guarded_amd64_release.py "$PHASE" "$root" "$boot" "$GITHUB_WORKSPACE"
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=guarded-amd64-release-postflight phase=%s\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
