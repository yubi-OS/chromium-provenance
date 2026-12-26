#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for p in "$src" "$src/third_party" "$src/v8"; do
  test "$(realpath -e -- "$p")" = "$p"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$p")" = "$medium"
  test "$(stat -c %u -- "$p")" = "$(id -u)"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git -C "$src/v8" rev-parse HEAD)" = ac27cdef9f6b34eb0df0842974001cc4fcca4dbc
boot=$(cat /proc/sys/kernel/random/boot_id)
bash scripts/ci/ensure_fresh_vendor_closure.sh "$root" "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=metagen-native-preflight\n' "$(date -u +%FT%TZ)" "$boot"
work=$(mktemp -d /dev/shm/chromium-metagen-bindings.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
seal_limit=120
if [[ -e "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json" ]]; then seal_limit=600; fi
timeout --kill-after=5s "$seal_limit" nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/seal_native_arm64_release.py" "$src" "$boot" > "$work/toolchain-receipt.txt"
printf 'stage=metagen-existing-toolchain-seal-verified\n'
archive="$work/libclang.tar.xz"
timeout --kill-after=3s 90s curl --fail --silent --show-error --location --max-redirs 2 --proto '=https' --proto-redir '=https' --max-filesize 23178056 -o "$archive" 'https://storage.googleapis.com/chromium-browser-clang/Linux_x64/rust-libclang-96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9-4-llvmorg-24-init-17044-gc3223914.tar.xz?generation=1793896096203442'
test "$(stat -c %s "$archive")" = 23178056
printf '%s  %s\n' a111564c0a12e67af48bfb093377671cc453a8d6a4308fc4822a37b44556c51a "$archive" | sha256sum -c -
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
if [[ -e "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  timeout --kill-after=3s 60s nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_metagen_native_libclang.py" "$src" "$archive" "$work/toolchain-receipt.txt"
else
  timeout --kill-after=3s 60s nice -n 19 ionice -c3 python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/guarded_metagen_native_libclang.py" "$src" "$archive"
fi
file -L "$src/third_party/llvm-libclang/lib/libclang.so" | grep -F 'ARM aarch64'
"$src/third_party/cpython3/host/bin/python3" -I -B - "$src/third_party/llvm-libclang" <<'PY'
import sys
from pathlib import Path
root=Path(sys.argv[1])
sys.path.insert(0,str(root/"bindings/python"))
from clang import cindex
cindex.Config.set_library_file(str(root/"lib/libclang.so"))
idx=cindex.Index.create()
tu=idx.parse("guarded.cc",args=["-x","c++","-std=c++17"],unsaved_files=[("guarded.cc","struct Guarded { int value; };")])
if any(d.severity>=cindex.Diagnostic.Error for d in tu.diagnostics):raise ValueError("libclang parse diagnostics")
decl=next(c for c in tu.cursor.get_children() if c.spelling=="Guarded")
field=next(c for c in decl.get_children() if c.spelling=="value")
if decl.type.get_size()!=4 or field.get_field_offsetof()!=0:raise ValueError("Unexpected C++ layout")
print("stage=metagen-native-cindex-smoke size=4 field_offset=0")
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
if [[ -e "$src/third_party/rust-toolchain-intermediate/llvm-host-install/.antimony-a2-fresh.json" ]]; then
  python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_metagen_native_libclang.py" seal "$src" "$work/toolchain-receipt.txt" "$boot"
fi
printf '%s boot=%s stage=metagen-native-postflight\n' "$(date -u +%FT%TZ)" "$boot"
