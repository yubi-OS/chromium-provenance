#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
test "$(realpath -e -- "$src")" = "$src"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$src")" = "$medium"
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
pin=320e043c27115e490236803d38a3bac84239eff5
dawn=0538bada48babf48af3401c0a34706536fd46a3d
test "$(git -C "$src" rev-parse --verify HEAD)" = "$pin"
test "$(realpath -e -- "$src/third_party/dawn")" = "$src/third_party/dawn"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$src/third_party/dawn")" = "$medium"
test "$(git -C "$src/third_party/dawn" rev-parse --verify HEAD)" = "$dawn"
test "$(git hash-object --no-filters -- "$src/third_party/dawn/DEPS")" = e7c87600bed74a02c153e1fbc0d430fe9386fb92
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git hash-object --no-filters -- "$src/chrome/VERSION")" = 0dba45350f241a0dad2296459a5b116fba3c7cbf
test "$(git hash-object --no-filters -- "$src/build/util/lastchange.py")" = 95b4cf0670f7151f7fc150a14ba004565add4898
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=dawn-metadata-preflight\n' "$(date -u +%FT%TZ)" "$boot"
work=$(mktemp -d /dev/shm/chromium-dawn-meta.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export PYTHONDONTWRITEBYTECODE=1 TMPDIR=/dev/shm
mkdir -p "$work/src/gpu/webgpu"
cd "$work"
timeout -k 3s 25s python3 -I -B "$src/build/util/lastchange.py" -m DAWN_COMMIT_HASH -s "$src/third_party/dawn" --revision src/gpu/webgpu/DAWN_VERSION --header src/gpu/webgpu/dawn_commit_hash.h
files=(gpu/webgpu/DAWN_VERSION gpu/webgpu/dawn_commit_hash.h)
for path in "${files[@]}"; do
  test -f "$work/src/$path" && test ! -L "$work/src/$path"
  test "$(stat -c %s "$work/src/$path")" -le 4096
  grep -qF "$dawn" "$work/src/$path"
  out="$src/$path"
  dir=$(dirname "$out")
  test "$(realpath -e -- "$dir")" = "$dir"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$dir")" = "$medium"
  test ! -L "$out"
  if [ -e "$out" ]; then
    test -f "$out" && cmp -s "$work/src/$path" "$out" || { echo "::error::Preserving existing metadata $path"; exit 1; }
  fi
done
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
for path in "${files[@]}"; do
  out="$src/$path"
  dir=$(dirname "$out")
  test "$(realpath -e -- "$dir")" = "$dir"
  test ! -L "$out"
  if [ ! -e "$out" ]; then
    tmp=$(mktemp "$dir/.chromium-dawn-metadata.XXXXXXXX")
    if ! install -m 0644 "$work/src/$path" "$tmp" || ! ln -- "$tmp" "$out"; then
      rm -f -- "$tmp"; echo "::error::Preserving changed metadata destination $path"; exit 1
    fi
    rm -f -- "$tmp"
  fi
  test -f "$out" && cmp -s "$work/src/$path" "$out"
  printf 'stage=dawn-metadata-verified path=%s\n' "$path"
done
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=dawn-metadata-complete\n' "$(date -u +%FT%TZ)" "$boot"
