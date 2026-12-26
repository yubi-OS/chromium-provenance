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
skia=9512aca3e71f1f5b9d8148e3936b43e7213d3c91
test "$(git -C "$src" rev-parse --verify HEAD)" = "$pin"
test "$(git -C "$src/third_party/skia" rev-parse --verify HEAD)" = "$skia"
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git hash-object --no-filters -- "$src/chrome/VERSION")" = 0dba45350f241a0dad2296459a5b116fba3c7cbf
test "$(git hash-object --no-filters -- "$src/build/util/lastchange.py")" = 95b4cf0670f7151f7fc150a14ba004565add4898
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=guarded-source-preflight\n' "$(date -u +%FT%TZ)" "$boot"
work=$(mktemp -d /dev/shm/chromium-source-prep.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export PYTHONDONTWRITEBYTECODE=1 TMPDIR=/dev/shm
mkdir -p "$work/src/build/util" "$work/src/gpu/config" "$work/src/skia/ext" "$work/evidence"
cd "$work"
helper="$src/build/util/lastchange.py"
timeout -k 3s 25s python3 -I -B "$helper" -o src/build/util/LASTCHANGE
timeout -k 3s 25s python3 -I -B "$helper" -m GPU_LISTS_VERSION --revision-id-only --header src/gpu/config/gpu_lists_version.h
timeout -k 3s 25s python3 -I -B "$helper" -m SKIA_COMMIT_HASH -s "$src/third_party/skia" --header src/skia/ext/skia_commit_hash.h
grep -qF "$pin" src/build/util/LASTCHANGE
grep -Eq '^[0-9]{9,12}$' src/build/util/LASTCHANGE.committime
grep -qF "$pin" src/gpu/config/gpu_lists_version.h
grep -qF "$skia" src/skia/ext/skia_commit_hash.h
files=(build/util/LASTCHANGE build/util/LASTCHANGE.committime gpu/config/gpu_lists_version.h skia/ext/skia_commit_hash.h)
for path in "${files[@]}"; do
  out="$src/$path"
  dir=$(dirname "$out")
  test "$(realpath -e -- "$dir")" = "$dir"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$dir")" = "$medium"
  test ! -L "$out"
  if [ -e "$out" ]; then
    test -f "$out" && cmp -s "$work/src/$path" "$out" || { echo "::error::Preserving existing metadata $path"; exit 1; }
  fi
done
patches="$GITHUB_WORKSPACE/patches/patches-159"
mapfile -t series < <(find "$patches" -maxdepth 1 -type f -name '0*.patch' -print | LC_ALL=C sort)
test "${#series[@]}" = 43
if [[ -e "$root/.antimony-source-overlay-43.json" || -L "$root/.antimony-source-overlay-43.json" ]]; then
  python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_source_overlay_receipt.py" "$root" "$GITHUB_WORKSPACE" verify "$boot"
else
  bash "$GITHUB_WORKSPACE/scripts/ci/apply_series.sh" "$src" "$pin" "$work/evidence" "${series[@]}"
  grep -Fxq "expected tree after 43 patches: 4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1" "$work/evidence/patch-state.txt"
fi
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
for path in "${files[@]}"; do
  out="$src/$path"
  dir=$(dirname "$out")
  test "$(realpath -e -- "$dir")" = "$dir"
  test ! -L "$out"
  if [ ! -e "$out" ]; then
    tmp=$(mktemp "$dir/.chromium-metadata.XXXXXXXX")
    if ! install -m 0644 "$work/src/$path" "$tmp" || ! ln -- "$tmp" "$out"; then
      rm -f -- "$tmp"; echo "::error::Preserving changed metadata destination $path"; exit 1
    fi
    rm -f -- "$tmp"
  fi
  test -f "$out" && cmp -s "$work/src/$path" "$out"
  printf 'stage=source-metadata-verified path=%s\n' "$path"
done
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_source_overlay_receipt.py" "$root" "$GITHUB_WORKSPACE" create "$boot"
printf '%s boot=%s stage=guarded-source-prep-complete\n' "$(date -u +%FT%TZ)" "$boot"
