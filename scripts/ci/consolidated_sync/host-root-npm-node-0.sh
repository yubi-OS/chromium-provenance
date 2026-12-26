#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
npm="$src/third_party/node"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$npm"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
  test "$(stat -c %u -- "$p")" = "$(id -u)"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s phase=%s stage=root-node-preflight\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
work=$(mktemp -d /dev/shm/chromium-root-node.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/home"
export HOME="$work/home" TMPDIR="$work"
bounded() {
  timeout --kill-after=4s 90s python3 -I -B -c 'import os,resource,sys; n=int(sys.argv[1]); resource.setrlimit(resource.RLIMIT_FSIZE,(n,n)); os.execvp(sys.argv[2],sys.argv[2:])' "$@"
}
case "$PHASE" in node-0|node-1|node-2|node-3|verify) ;; *) exit 2;; esac
archive="$work/node_modules.tar.gz"
bounded 11436046 curl --fail --silent --show-error --location --max-redirs 2 --proto '=https' --proto-redir '=https' --max-filesize 11436046 -o "$archive" 'https://storage.googleapis.com/chromium-nodejs/8b170cc9b6a9725b4082b7b2255ca797bc80ea5f?generation=1792004641957491'
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=20s 840s nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/guarded_root_node_modules.py" "$PHASE" "$npm" "$archive"
if test "$PHASE" = verify; then
  node="$npm/linux/node-linux-x64/bin/node"
  test -x "$node"
  file -L "$node" | grep -F 'ARM aarch64'
  printf '%s  %s\n' c1aa9c3dd9157a5872773ad77a25059b8876ec17f0348622e3cc2d823605afb1 "$npm/node_modules/@bufbuild/protobuf/dist/cjs/create.js" | sha256sum -c -
  cd "$npm"
  "$node" -e 'const p=require("@bufbuild/protobuf"); if(typeof p.create!=="function")throw Error("protobuf create missing"); console.log("stage=chromium-root-protobuf-smoke version="+process.version)'
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s phase=%s stage=root-node-postflight\n' "$(date -u +%FT%TZ)" "$boot" "$PHASE"
