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
printf '%s boot=%s stage=guarded-arm64-release-preflight phase=%s\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
if [[ "${NORMAL_ALL:-false}" = true ]]; then
  test -f "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json"
fi
release_script=scripts/ci/guarded_arm64_release.sh
fresh=false
if [[ -e "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  release_script=scripts/ci/fresh_guarded_arm64_release.sh
  fresh=true
fi
case "$PHASE" in
  configure) timeout --kill-after=30s 1800s bash "$release_script" configure "$root" "$boot" "$GITHUB_WORKSPACE";;
  build) timeout --kill-after=30s 20700s bash "$release_script" build "$root" "$boot" "$GITHUB_WORKSPACE";;
  deb|rpm) timeout --kill-after=30s 7200s bash "$release_script" "$PHASE" "$root" "$boot" "$GITHUB_WORKSPACE";;
  verify)
    out="$src/out/arm64-release"
    test "$(realpath -e -- "$out")" = "$out"
    test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$out")" = "$medium"
    proofwork=$(mktemp -d /dev/shm/chromium-chip-verify.XXXXXXXX)
    trap 'rm -rf -- "$proofwork"' EXIT
    mapfile -t patches < <(find "$GITHUB_WORKSPACE/patches/patches-159" -maxdepth 1 -type f -name '0*.patch' -print | LC_ALL=C sort)
    if [[ "$fresh" = true ]]; then
      bash scripts/ci/verify_guarded_release_overlay_43.sh "$src" 320e043c27115e490236803d38a3bac84239eff5 "$proofwork" fresh "${patches[@]}"
      python3 -I -B scripts/ci/seal_native_arm64_release.py "$src" "$boot" > "$proofwork/current-seal.json"
      python3 -I -B - "$out" "$proofwork/current-seal.json" <<'PY'
import json,sys
from pathlib import Path
out,seal=map(Path,sys.argv[1:])
owner=json.loads((out/'.antimony-arm64-release-owner.json').read_bytes())
if json.loads(seal.read_bytes())!=owner.get('toolchain'):
    raise ValueError('Fresh package owner toolchain differs')
PY
    else
      bash scripts/ci/verify_guarded_release_overlay_43.sh "$src" 320e043c27115e490236803d38a3bac84239eff5 "$proofwork" verify "${patches[@]}"
      python3 -I -B scripts/ci/guarded_chip_transition.py verify "$src" "$out" "$proofwork/chip-transition-trees.txt"
    fi
    timeout --kill-after=30s 1800s nice -n 19 ionice -c3 python3 -I -B scripts/ci/verify_guarded_arm64_packages.py "$out" "$boot";;
  *) exit 2;;
esac
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=guarded-arm64-release-postflight phase=%s\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
