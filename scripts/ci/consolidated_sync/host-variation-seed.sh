#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
parent="$src/components/variations/test_data"
for p in "$src" "$parent" "$root/depot_tools"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
  test "$(stat -c %u -- "$p")" = "$(id -u)"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
boot=$(cat /proc/sys/kernel/random/boot_id)
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=variation-seed-preflight\n' "$(date -u +%FT%TZ)" "$boot"
depot=f16280dcfa3b87960a46ddd57f019f0f6a66c683
test "$(git -C "$root/depot_tools" rev-parse HEAD)" = "$depot"
bootver=$(git -C "$root/depot_tools" show "$depot:cipd_client_version")
[[ "$bootver" =~ ^git_revision:[0-9a-f]{40}$ ]]
bootsha=$(git -C "$root/depot_tools" show "$depot:cipd_client_version.digests" | awk '$1=="linux-arm64" && $2=="sha256" {print $3}')
[[ "$bootsha" =~ ^[0-9a-f]{64}$ ]]
work=$(mktemp -d /dev/shm/chromium-variation-seed.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/home"
export HOME="$work/home" TMPDIR="$work"
bounded() {
  timeout --kill-after=4s 90s python3 -I -B -c 'import os,resource,sys; n=int(sys.argv[1]); resource.setrlimit(resource.RLIMIT_FSIZE,(n,n)); os.execvp(sys.argv[2],sys.argv[2:])' "$@"
}
# The tmpfs is noexec on some boots. Execute the already verified
# depot_tools cached client only when it matches the pinned bytes.
client="$root/depot_tools/.cipd_client"
test -f "$client" && test ! -L "$client" && test -x "$client"
test "$(realpath -e -- "$client")" = "$client"
printf '%s  %s\n' "$bootsha" "$client" | sha256sum -c -
package=chromium/chrome/test/data/variations/cipd
instance=LP2tJ1dQ0Sx9ySg8U-BprgvOD2wwOfzGM_qcVxqAy0UC
bounded 2263501 "$client" pkg-fetch "$package" -version "$instance" -out "$work/package.zip" -json-output "$work/pin.json"
test "$(stat -c %s "$work/package.zip")" = 2263501
printf '%s  %s\n' 2cfdad275750d12c7dc9283c53e069ae0bce0f6c3039fcc633fa9c571a80cb45 "$work/package.zip" | sha256sum -c -
python3 -I -B - "$work/pin.json" "$package" "$instance" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))["result"]
if (r["package"],r["instance_id"])!=tuple(sys.argv[2:]):raise ValueError("CIPD instance receipt differs")
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=10s 120s nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/guarded_variation_seed_stage.py" "$parent" "$work/package.zip"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=variation-seed-postflight\n' "$(date -u +%FT%TZ)" "$boot"
