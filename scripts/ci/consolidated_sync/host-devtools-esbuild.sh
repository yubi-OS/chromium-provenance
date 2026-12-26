#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
dt="$src/third_party/devtools-frontend/src"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$dt" "$dt/third_party" "$root/depot_tools"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
  test "$(stat -c %u -- "$p")" = "$(id -u)"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git -C "$dt" rev-parse HEAD)" = 40da9a2f224cd64c35cc55d804891e70885339ba
test "$(git hash-object --no-filters -- "$dt/DEPS")" = bf0100b16ec729bcbfb4697dbaf2def6462a99fd
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s phase=%s stage=devtools-bundle-preflight\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
work=$(mktemp -d /dev/shm/chromium-devtools-bundle.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/home"
export HOME="$work/home" TMPDIR="$work"
bounded() {
  timeout --kill-after=4s 90s python3 -I -B -c 'import os,resource,sys; n=int(sys.argv[1]); resource.setrlimit(resource.RLIMIT_FSIZE,(n,n)); os.execvp(sys.argv[2],sys.argv[2:])' "$@"
}
case "$PHASE" in
  esbuild)
    depot=f16280dcfa3b87960a46ddd57f019f0f6a66c683
    test "$(git -C "$root/depot_tools" rev-parse HEAD)" = "$depot"
    bootsha=$(git -C "$root/depot_tools" show "$depot:cipd_client_version.digests" | awk '$1=="linux-arm64" && $2=="sha256" {print $3}')
    [[ "$bootsha" =~ ^[0-9a-f]{64}$ ]]
    client="$root/depot_tools/.cipd_client"
    test -f "$client" && test ! -L "$client" && test -x "$client"
    printf '%s  %s\n' "$bootsha" "$client" | sha256sum -c -
    package=infra/3pp/tools/esbuild/linux-arm64
    instance=RYqTLokinZ9I3qXM8Rf96GL6jk5qWaSliRv4VvbERc8C
    archive="$work/esbuild.zip"
    bounded 8305230 "$client" pkg-fetch "$package" -version "$instance" -out "$archive" -json-output "$work/pin.json"
    python3 -I -B - "$work/pin.json" "$package" "$instance" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))["result"]
if (r["package"],r["instance_id"])!=tuple(sys.argv[2:]):raise ValueError("CIPD pin differs")
PY
    ;;
  node-0|node-1|node-2|node-3|links|verify)
    archive="$work/node_modules.tar.gz"
    sha=c67f72622077f8d20a0d641e63f95772120577b846ace3e3d434db9f13188350
    bounded 25471299 curl --fail --silent --show-error --location --max-redirs 2 --proto '=https' --proto-redir '=https' --max-filesize 25471299 -o "$archive" "https://storage.googleapis.com/chromium-nodejs/devtools-frontend/$sha?generation=1792758257766269"
    ;;
  *) exit 2;;
esac
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=20s 840s nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/guarded_devtools_bundle_inputs.py" "$PHASE" "$dt" "$archive"
if test "$PHASE" = esbuild || test "$PHASE" = verify; then
  test "$("$dt/third_party/esbuild/esbuild" --version)" = 0.28.2
  printf 'stage=devtools-esbuild-native-smoke version=0.28.2\n'
  node="$src/third_party/node/linux/node-linux-x64/bin/node"
  if test -x "$node"; then
    file -L "$node"
    "$node" --version
  else
    printf 'stage=chromium-node-input-missing path=%s\n' "$node"
  fi
fi
if test "$PHASE" = verify; then
  test -x "$node"
  file -L "$node" | grep -F 'ARM aarch64'
  cd "$dt"
  ESBUILD_BINARY_PATH="$dt/third_party/esbuild/esbuild" "$node" --input-type=module -e 'import {registerHooks} from "node:module"; import esbuild from "esbuild"; if (typeof registerHooks!=="function" || esbuild.version!=="0.28.2") throw Error("runtime mismatch"); const r=await esbuild.transform("let x: number = 1", {loader:"ts"}); if(!r.code.includes("let x = 1"))throw Error("transform mismatch"); console.log("stage=devtools-esbuild-npm-smoke version="+esbuild.version)'
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s phase=%s stage=devtools-bundle-postflight\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
