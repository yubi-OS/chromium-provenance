#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
inter="$src/third_party/rust-toolchain-intermediate"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$inter" "$inter/llvm-host-install" "$inter/llvm-host-install/lib/clang/24"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git -C "$src/third_party/llvm" rev-parse HEAD)" = c3223914b50811fb3be915840f06456acb83d096
python3 -I -B scripts/ci/verify_native_llvm_receipt.py "$inter/llvm-host-install"
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-arm64-clang-resources-preflight\n' "$(date -u +%FT%TZ)" "$boot"
if [[ -e "$inter/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  timeout --kill-after=15s 360s nice -n 19 ionice -c3 python3 -I -B scripts/ci/fresh_native_arm64_clang_resources.py "$src" "$boot"
else
  # Historical resources are not repaired during an ordinary auxiliary resume.
  python3 -I -B - "$inter/llvm-host-install" <<'PY'
import hashlib,json,sys
from pathlib import Path
root=Path(sys.argv[1]);receipt=root/'.antimony-clang-resource-arm64.json'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
if sha(receipt)!='93c46f9a368135e58b55b6be8ac3974696720924765bb30c768d1054981fb976':
    raise ValueError('Legacy resource receipt differs; use explicit repair workflow if needed')
r=json.loads(receipt.read_bytes())
for name,h in r['resources'].items():
    p=root/'lib/clang/24'/name
    if p.resolve()!=p or sha(p)!=h:raise ValueError('Legacy ARM resource differs')
PY
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=native-arm64-clang-resources-postflight\n' "$(date -u +%FT%TZ)" "$boot"
