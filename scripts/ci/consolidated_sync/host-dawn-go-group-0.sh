#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$src/third_party/dawn" "$src/third_party/dawn/tools" "$src/out/arm64-release" "$root/depot_tools"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
  test "$(stat -c %u -- "$p")" = "$(id -u)"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
dawn="$src/third_party/dawn"
test "$(git -C "$dawn" rev-parse HEAD)" = 0538bada48babf48af3401c0a34706536fd46a3d
test "$(git -C "$dawn" hash-object --no-filters DEPS)" = e7c87600bed74a02c153e1fbc0d430fe9386fb92
test "$(git -C "$dawn" hash-object --no-filters tools/generate-sources-gn.py)" = 85d11bbd8416350f6dbe14c15a4846744797b437
test "$(git -C "$dawn" hash-object --no-filters go.mod)" = 09bc355a99ebe9445389a21c3dfcb8a3eb93a31e
test "$(git -C "$dawn" hash-object --no-filters go.sum)" = e3665503c4584f8c6001eddd829c1a734bd03df0
printf '%s  %s\n' 3cc62be35e2ccd314a643c147c1dd4dfecd88afe1e7c6e9b1e019a7d190c7a28 "$src/out/arm64-release/.antimony-arm64-gn-verified.json" | sha256sum -c -
printf '%s  %s\n' dc3da8790f5c4dde07632a292c67d5cc808e976eb92080e351c1b07d5723ab3c "$src/out/arm64-release/.antimony-arm64-release-pinned-node-transition.json" | sha256sum -c -
boot=$(cat /proc/sys/kernel/random/boot_id)
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s phase=%s stage=dawn-go-arm64-preflight\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
depot=f16280dcfa3b87960a46ddd57f019f0f6a66c683
test "$(git -C "$root/depot_tools" rev-parse HEAD)" = "$depot"
bootver=$(git -C "$root/depot_tools" show "$depot:cipd_client_version")
[[ "$bootver" =~ ^git_revision:[0-9a-f]{40}$ ]]
bootsha=$(git -C "$root/depot_tools" show "$depot:cipd_client_version.digests" | awk '$1=="linux-arm64" && $2=="sha256" {print $3}')
[[ "$bootsha" =~ ^[0-9a-f]{64}$ ]]
work=$(mktemp -d /dev/shm/chromium-dawn-go.XXXXXXXX)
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
package=infra/3pp/tools/go/linux-arm64
instance=nDhF1jsIvmuBvWAtRLVtzhs_lQQ8Q1bHmrvLhldyvDMC
bounded 69996161 "$client" pkg-fetch "$package" -version "$instance" -out "$work/package.zip" -json-output "$work/pin.json"
test "$(stat -c %s "$work/package.zip")" = 69996161
printf '%s  %s\n' 9c3845d63b08be6b81bd602d44b56dce1b3f95043c4356c79abbcb865772bc33 "$work/package.zip" | sha256sum -c -
python3 -I -B - "$work/pin.json" "$package" "$instance" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))["result"]
if (r["package"],r["instance_id"])!=tuple(sys.argv[2:]):raise ValueError("CIPD instance receipt differs")
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=10s 300s nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/guarded_dawn_go_arm64.py" "$root" "$work/package.zip" "$PHASE"
if test "$PHASE" = verify; then
  go="$dawn/tools/golang/linux-arm64/bin/go"
  test "$("$go" version)" = 'go version go1.26.6 linux/arm64'
  test "$("$go" env GOROOT)" = "$dawn/tools/golang/linux-arm64"
  test "$("$go" env GOHOSTARCH)" = arm64
  # Exact generator invocation will be exercised by existing Ninja edge.
  echo 'stage=dawn-go-arm64-native-version-verified'
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s phase=%s stage=dawn-go-arm64-postflight\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
