#!/usr/bin/env bash
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
tools="$src/third_party/llvm-build-tools"
inter="$src/third_party/rust-toolchain-intermediate"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for d in "$src" "$tools" "$inter"; do
  test "$(realpath -e -- "$d")" = "$d"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$d")" = "$medium"
done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
test "$(git -C "$src/third_party/llvm" rev-parse HEAD)" = c3223914b50811fb3be915840f06456acb83d096
test "$(git hash-object --no-filters -- "$src/tools/clang/scripts/build.py")" = 37f3216ad044ea8e934330229ed86fd719caf596
test "$(sha256sum "$src/third_party/llvm/git-commit-info" | cut -d' ' -f1)" = c61b1ddf54471bb6fd43d273d777614359e3628e4fbb26ff551874064a70b417
test "$(cat "$tools/debian_bullseye_arm64_sysroot/stamp")" = 308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
if [ -e "$inter/llvm-host-install" ] || [ -L "$inter/llvm-host-install" ]; then
  test -f "$inter/llvm-host-install/.antimony-a2-fresh.json"
  test ! -L "$inter/llvm-host-install/.antimony-a2-fresh.json"
  python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/verify_native_llvm_receipt.py" "$inter/llvm-host-install"
  exit 0
fi
python3 -I -B - "$root" <<'PY'
import shutil,sys
if shutil.disk_usage(sys.argv[1]).free < 120*1024**3:
    raise SystemExit('Less than 120 GiB available for host LLVM')
PY
for tool in /usr/bin/clang /usr/bin/clang++ /usr/bin/cmake /usr/bin/ninja /usr/bin/ld.lld; do
  test -x "$tool"
  file -L "$tool" | grep -F 'ARM aarch64'
done
boot=$(cat /proc/sys/kernel/random/boot_id)
python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_source_overlay_receipt.py" "$root" "$GITHUB_WORKSPACE" verify "$boot"
work=$(mktemp -d /dev/shm/chromium-a2.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
cp -- "$src/tools/clang/scripts/build.py" build.py
test "$(sha256sum "$GITHUB_WORKSPACE/scripts/ci/native-a2-build.patch" | cut -d' ' -f1)" = 46c81020575c201f52eec5be92b9857dd99f5b7d5357817cce96ed69a75c1842
git apply --check --whitespace=error "$GITHUB_WORKSPACE/scripts/ci/native-a2-build.patch"
git apply --whitespace=error "$GITHUB_WORKSPACE/scripts/ci/native-a2-build.patch"
test "$(git hash-object --no-filters -- build.py)" = a1549d2841716eb6fcbde165d504fa5131415d38
test "$(sha256sum "$GITHUB_WORKSPACE/scripts/ci/native-a2-fresh.patch" | cut -d' ' -f1)" = 7df523ae2633ab01f88175a06291c62fc15693cdb1198be4d3e810030691b154
git apply --check --whitespace=error "$GITHUB_WORKSPACE/scripts/ci/native-a2-fresh.patch"
git apply --whitespace=error "$GITHUB_WORKSPACE/scripts/ci/native-a2-fresh.patch"
test "$(git hash-object --no-filters -- build.py)" = 6aaf33a51fb9e747c481035a4a70feb16dd3864c

export ANTIMONY_NATIVE_A2_BOOT="$boot"
export ANTIMONY_NATIVE_A2_PLAN
ANTIMONY_NATIVE_A2_PLAN=$(python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_native_llvm.py" plan "$src" "$GITHUB_WORKSPACE" "$boot")
printf '%s boot=%s stage=native-a2-compile-start plan=%s jobs=2\n' "$(date -u +%FT%TZ)" "$boot" "$ANTIMONY_NATIVE_A2_PLAN"
export PYTHONDONTWRITEBYTECODE=1 CMAKE_BUILD_PARALLEL_LEVEL=2 NINJAFLAGS=-j2
timeout --kill-after=30s 19800s nice -n 10 ionice -c3 python3 -I -B -c 'import runpy,sys; source,script,*args=sys.argv[1:];sys.path.insert(0,source);sys.argv=[script]+args;runpy.run_path(script,run_name="__main__")' "$src/tools/clang/scripts" "$work/build.py" \
  --disable-asserts --no-tools --no-runtimes --pic --with-ml-inliner-model= --without-zstd \
  --skip-checkout --without-android --without-fuchsia --use-system-cmake \
  --host-cc=/usr/bin/clang --host-cxx=/usr/bin/clang++ --preserve-gcs-signature \
  --build-dir "$inter/llvm-host-build" --install-dir "$inter/llvm-host-install"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
test -x "$inter/llvm-host-install/bin/llvm-config"
"$inter/llvm-host-install/bin/llvm-config" --version
python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/fresh_native_llvm.py" seal "$src" "$GITHUB_WORKSPACE" "$boot"
python3 -I -B "$GITHUB_WORKSPACE/scripts/ci/verify_native_llvm_receipt.py" "$inter/llvm-host-install"
printf '%s boot=%s stage=native-a2-compile-verified plan=%s\n' "$(date -u +%FT%TZ)" "$boot" "$ANTIMONY_NATIVE_A2_PLAN"
