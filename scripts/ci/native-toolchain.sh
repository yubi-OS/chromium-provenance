#!/usr/bin/env bash
# Build, cache, restore and verify the native aarch64 Chromium toolchain for the
# pinned tree: host LLVM (llvm-host-install), Rust (rust-toolchain), bindgen,
# Crubit (cc_bindings_from_rs, rs_bindings_from_cc), rustfmt, clang-format, the
# bindgen libclang.so, and the clang resource-dir runtimes + CFI ignorelists.
#
# Resume-safe: every stage has a done-stamp keyed by the toolchain revisions in
# tools/clang/scripts/update.py and tools/rust/update_rust.py. When the cache
# for the key is complete and the tree copy matches, the script only verifies
# (a few seconds).
#
# Why a cache outside src/: build_rust.py deletes third_party/rust-toolchain
# before `x.py install`, which also deletes gclient's GCS hash marker. The next
# `gclient sync` then re-extracts the Linux_x64 package over the native
# toolchain. Restoring from the cache after a sync takes seconds instead of
# hours.
#
# Required env: SRC (chromium src), BUILD_ROOT, JOBS, EVIDENCE.
# Optional env: NEED_X64=1 (amd64 cross build: x86_64 runtimes + Rust std).
set -euo pipefail

: "${SRC:?}" "${BUILD_ROOT:?}" "${JOBS:?}" "${EVIDENCE:?}"
NEED_X64="${NEED_X64:-0}"
mkdir -p "$EVIDENCE"
LOG="$EVIDENCE/toolchain.txt"
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG"; }
die() { printf '::error::%s\n' "$*" | tee -a "$LOG" >&2; exit 1; }

cd "$SRC"
TP="$SRC/third_party"
INTER="$TP/rust-toolchain-intermediate"
LLVM_INSTALL="$INTER/llvm-host-install"
LLVM_BUILD="$INTER/llvm-host-build"
RUST_TC="$TP/rust-toolchain"
RELEASE_ASSERTS="$TP/llvm-build/Release+Asserts"
FORMAT_DIR="$SRC/buildtools/linux64-format"

# ---- toolchain key from the pinned scripts ------------------------------------
read -r CLANG_PKG CLANG_MAJOR RUST_REV RUST_SUB CRUBIT_REV < <(python3 - <<'PY'
import re
u = open('tools/clang/scripts/update.py').read()
r = open('tools/rust/update_rust.py').read()
g = lambda pat, s: re.search(pat, s, re.M).group(1)
rev, sub = g(r"^CLANG_REVISION = '([^']+)'", u), g(r"^CLANG_SUB_REVISION = (\d+)", u)
print(f"{rev}-{sub}", g(r"^RELEASE_VERSION = '(\d+)'", u),
      g(r"^RUST_REVISION = '([0-9a-f]+)'", r), g(r"^RUST_SUB_REVISION = (\d+)", r),
      g(r"^CRUBIT_REVISION = '([0-9a-f]+)'", r))
PY
)
KEY="clang-${CLANG_PKG}_rust-${RUST_REV:0:12}-${RUST_SUB}_crubit-${CRUBIT_REV:0:12}"
CACHE="$BUILD_ROOT/toolchain-cache/$KEY"
STAMPS="$INTER/.antimony-stamps/$KEY"
mkdir -p "$STAMPS"
log "toolchain key: $KEY (clang resource dir lib/clang/$CLANG_MAJOR)"
echo "LLVM_HOST_INSTALL=$LLVM_INSTALL" >> "${GITHUB_ENV:-/dev/null}"

# Throttle every child (ninja, cmake, cargo, x.py honor the CPU affinity mask).
THROTTLE=(nice -n 19 ionice -c3 taskset -c "0-$((JOBS - 1))")

is_aarch64() { [ -e "$1" ] && file -L "$1" | grep -q 'ARM aarch64'; }

sync_dir() {  # sync_dir <from> <to>
  mkdir -p "$2"
  if command -v rsync >/dev/null 2>&1; then
    rsync -a --delete "$1/" "$2/"
  else
    rm -rf "$2" && mkdir -p "$2" && cp -a "$1/." "$2/"
  fi
}

# ---- verification -------------------------------------------------------------
verify() {
  local bad=0 f
  for f in clang clang++ ld.lld llvm-ar llvm-nm llvm-objcopy llvm-strip llvm-config; do
    is_aarch64 "$LLVM_INSTALL/bin/$f" || { echo "missing/non-aarch64: llvm-host-install/bin/$f"; bad=1; }
  done
  is_aarch64 "$LLVM_INSTALL/lib/libclang.so" || { echo "missing: llvm-host-install/lib/libclang.so"; bad=1; }
  local res="$LLVM_INSTALL/lib/clang/$CLANG_MAJOR"
  [ -f "$res/share/cfi_ignorelist.txt" ] || { echo "missing: resource dir share/cfi_ignorelist.txt"; bad=1; }
  [ -f "$res/lib/aarch64-unknown-linux-gnu/libclang_rt.builtins.a" ] || { echo "missing: aarch64 libclang_rt.builtins.a"; bad=1; }
  if [ "$NEED_X64" = 1 ]; then
    [ -f "$res/lib/x86_64-unknown-linux-gnu/libclang_rt.builtins.a" ] || { echo "missing: x86_64 libclang_rt.builtins.a"; bad=1; }
  fi
  for f in rustc cargo rustfmt bindgen cc_bindings_from_rs; do
    is_aarch64 "$RUST_TC/bin/$f" || { echo "missing/non-aarch64: rust-toolchain/bin/$f"; bad=1; }
  done
  ls "$RUST_TC"/lib/libclang.so* >/dev/null 2>&1 || { echo "missing: rust-toolchain/lib/libclang.so (bindgen)"; bad=1; }
  [ -f "$RUST_TC/VERSION" ] || { echo "missing: rust-toolchain/VERSION"; bad=1; }
  [ -d "$RUST_TC/lib/third_party/crubit" ] || { echo "missing: rust-toolchain/lib/third_party/crubit"; bad=1; }
  ls "$RUST_TC"/lib/rustlib/aarch64-unknown-linux-gnu/lib/libstd-*.rlib >/dev/null 2>&1 \
    || { echo "missing: aarch64 Rust std rlibs"; bad=1; }
  is_aarch64 "$FORMAT_DIR/clang-format" || { echo "missing/non-aarch64: buildtools/linux64-format/clang-format"; bad=1; }
  if [ "$NEED_X64" = 1 ]; then
    ls "$RUST_TC"/lib/rustlib/x86_64-unknown-linux-gnu/lib/libstd-*.rlib >/dev/null 2>&1 \
      || { echo "missing: x86_64 Rust std rlibs"; bad=1; }
  fi
  [ "$(cat "$RUST_TC/.antimony-toolchain-key" 2>/dev/null)" = "$KEY" ] || { echo "rust-toolchain key mismatch"; bad=1; }
  return $bad
}

record() {
  {
    echo "key: $KEY"
    "$LLVM_INSTALL/bin/clang" --version | sed -n 1p
    echo "resource dir: $("$LLVM_INSTALL/bin/clang" -print-resource-dir)"
    "$RUST_TC/bin/rustc" -vV
    "$RUST_TC/bin/bindgen" --version || true
    "$FORMAT_DIR/clang-format" --version || true
    cat "$RUST_TC/VERSION"
    file -L "$LLVM_INSTALL/bin/clang" "$RUST_TC/bin/rustc" "$RUST_TC/bin/cc_bindings_from_rs" "$FORMAT_DIR/clang-format"
  } > "$EVIDENCE/toolchain-versions.txt" 2>&1
}

# ---- fast path: restore from a complete cache ---------------------------------
restore_from_cache() {
  [ -f "$CACHE/.complete" ] || return 1
  log "restoring toolchain from cache $CACHE"
  sync_dir "$CACHE/llvm-host-install" "$LLVM_INSTALL"
  sync_dir "$CACHE/rust-toolchain" "$RUST_TC"
  stage_clang_format "$CACHE/clang-format"
}

stage_clang_format() {  # stage_clang_format <aarch64 clang-format>
  is_aarch64 "$1" || die "no aarch64 clang-format at $1"
  if [ -e "$FORMAT_DIR/clang-format" ] && ! is_aarch64 "$FORMAT_DIR/clang-format"; then
    mv -f "$FORMAT_DIR/clang-format" "$FORMAT_DIR/clang-format.x64"
  fi
  install -m 0755 "$1" "$FORMAT_DIR/clang-format"
}

if verify > "$EVIDENCE/toolchain-verify-pre.txt" 2>&1; then
  log "toolchain present and verified (fast path)"
  record
  exit 0
fi
if restore_from_cache && verify > "$EVIDENCE/toolchain-verify-restore.txt" 2>&1; then
  log "toolchain restored from cache and verified"
  record
  exit 0
fi

# ---- slow path preconditions: the aarch64 host-tool fixes from patches-159 -----
# Only checked when a stage that runs the upstream build scripts still has to run.
check_aarch64_fixes() {
missing_fix=()
python3 - <<'PY' || missing_fix+=("tools/rust/build_rust.py: RustTargetTriple() must return aarch64-unknown-linux-gnu on aarch64")
import re, sys
s = open('tools/rust/build_rust.py').read()
body = s[s.index('def RustTargetTriple'):][:800]
sys.exit(0 if 'aarch64-unknown-linux-gnu' in body else 1)
PY
grep -q "platform.machine() != 'aarch64'" tools/rust/build_rust.py \
  || missing_fix+=("tools/rust/build_rust.py: skip the amd64 Debian sysroot + linux-amd64 OpenSSL on aarch64")
python3 - <<'PY' || missing_fix+=("tools/rust/host_tools.py (new in 159): GetHostDebianSysroot() hardcodes the amd64 sysroot")
import sys
s = open('tools/rust/host_tools.py').read()
body = s[s.index('def GetHostDebianSysroot'):][:700]
sys.exit(0 if 'aarch64' in body or 'arm64' in body else 1)
PY
grep -q "ncursesw/linux-arm64\|aarch64" tools/rust/build_bindgen.py \
  || missing_fix+=("tools/rust/build_bindgen.py: FetchNcurseswLibrary() hardcodes linux-amd64 (linux-arm64 exists in CIPD)")
python3 - <<'PY' || missing_fix+=("tools/rust/config.toml.template: ARM64 Linux must use pinned external LLVM")
import string, tomllib
from pathlib import Path
t = string.Template(Path('tools/rust/config.toml.template').read_text())
c = tomllib.loads(t.substitute(LLVM_BIN='/reviewed/llvm/bin', INSTALL_DIR='/reviewed/rust', PACKAGE_VERSION='test', CHANGELOG_SEEN=''))
expected = c['target']['x86_64-unknown-linux-gnu']
assert c['target']['aarch64-unknown-linux-gnu'] == expected
assert expected['llvm-config'] == '/reviewed/llvm/bin/llvm-config'
PY
if [ "${#missing_fix[@]}" -gt 0 ]; then
  printf '::error::patched tree lacks aarch64 host-tool fix: %s\n' "${missing_fix[@]}" | tee -a "$LOG" >&2
  die "the native toolchain cannot build on aarch64 without these fixes; see patches/README.md"
fi
}

core_needed=0
[ -f "$STAMPS/A1-checkout" ] && [ -f "$STAMPS/A2-llvm" ] && [ -f "$STAMPS/B-rust" ] \
  && [ -f "$STAMPS/C-bindgen" ] && [ -f "$STAMPS/D-crubit" ] \
  && is_aarch64 "$LLVM_INSTALL/bin/clang" && is_aarch64 "$RUST_TC/bin/rustc" \
  && is_aarch64 "$RUST_TC/bin/bindgen" && is_aarch64 "$RUST_TC/bin/cc_bindings_from_rs" \
  || core_needed=1
[ "$core_needed" = 1 ] && check_aarch64_fixes

export PATH="$BUILD_ROOT/depot_tools:$PATH"
export DEPOT_TOOLS_UPDATE=0

# ---- stage A1: rust source checkout + cherry-picks + stdlib vendoring ---------
# Separate from A2: CheckoutGitRepo() re-clones rust-src when it has local
# changes (the cherry-picks), so a resumed run must not repeat the checkout.
if [ ! -f "$STAMPS/A1-checkout" ]; then
  log "stage A1: build_rust.py --prepare-run-xpy --skip-llvm-build (rust checkout, configure)"
  "${THROTTLE[@]}" python3 tools/rust/build_rust.py --prepare-run-xpy --skip-llvm-build \
    2>&1 | tee -a "$EVIDENCE/toolchain-A1.log" | tail -20
  rm -f "$STAMPS"/A2-* "$STAMPS"/B-* "$STAMPS"/C-* "$STAMPS"/D-*
  touch "$STAMPS/A1-checkout"
fi

# ---- stage A2: host LLVM (build.py, incremental) + x.py configure --------------
if [ ! -f "$STAMPS/A2-llvm" ] || ! is_aarch64 "$LLVM_INSTALL/bin/clang"; then
  log "stage A2: build_rust.py --prepare-run-xpy --skip-checkout (host LLVM, configure)"
  "${THROTTLE[@]}" python3 tools/rust/build_rust.py --prepare-run-xpy --skip-checkout \
    2>&1 | tee -a "$EVIDENCE/toolchain-A2.log" | tail -20
  is_aarch64 "$LLVM_INSTALL/bin/clang" || die "stage A2 did not produce an aarch64 llvm-host-install/bin/clang"
  rm -f "$STAMPS"/B-* "$STAMPS"/C-* "$STAMPS"/D-*
  touch "$STAMPS/A2-llvm"
fi

# ---- stage B: rust build + install (wipes rust-toolchain) ---------------------
if [ ! -f "$STAMPS/B-rust" ] || ! is_aarch64 "$RUST_TC/bin/rustc"; then
  log "stage B: build_rust.py --skip-checkout --skip-llvm-build --skip-test --skip-clean"
  rm -f "$STAMPS"/C-* "$STAMPS"/D-*
  "${THROTTLE[@]}" python3 tools/rust/build_rust.py --skip-checkout --skip-llvm-build --skip-test --skip-clean \
    2>&1 | tee -a "$EVIDENCE/toolchain-B.log" | tail -20
  is_aarch64 "$RUST_TC/bin/rustc" || die "stage B did not produce an aarch64 rustc"
  is_aarch64 "$RUST_TC/bin/rustfmt" || die "stage B did not install rustfmt"
  touch "$STAMPS/B-rust"
fi

# ---- stage C: bindgen (+ libclang.so into rust-toolchain/lib) -----------------
if [ ! -f "$STAMPS/C-bindgen" ] || ! is_aarch64 "$RUST_TC/bin/bindgen"; then
  log "stage C: build_bindgen.py --skip-test"
  "${THROTTLE[@]}" python3 tools/rust/build_bindgen.py --skip-test 2>&1 | tee -a "$EVIDENCE/toolchain-C.log" | tail -20
  is_aarch64 "$RUST_TC/bin/bindgen" || die "stage C did not produce an aarch64 bindgen"
  touch "$STAMPS/C-bindgen"
fi

# ---- stage D: crubit (cc_bindings_from_rs + rs_bindings_from_cc + support) ----
if [ ! -f "$STAMPS/D-crubit" ] || ! is_aarch64 "$RUST_TC/bin/cc_bindings_from_rs"; then
  log "stage D: build_crubit.py"
  "${THROTTLE[@]}" python3 tools/rust/build_crubit.py 2>&1 | tee -a "$EVIDENCE/toolchain-D.log" | tail -20
  is_aarch64 "$RUST_TC/bin/cc_bindings_from_rs" || die "stage D did not produce an aarch64 cc_bindings_from_rs"
  touch "$STAMPS/D-crubit"
fi

# ---- stage E: clang resource-dir runtimes + ignorelists -----------------------
# llvm-host-install is built --no-runtimes. Chromium links clang_rt.builtins for
# every clang target (build/config/clang:compiler_builtins) and CFI needs
# share/cfi_ignorelist.txt. The official package that gclient synced into
# llvm-build/Release+Asserts is the same CLANG_REVISION; its target runtimes
# (.a/.o archives) and share/*.txt are host-independent, so copy them over.
RES="$LLVM_INSTALL/lib/clang/$CLANG_MAJOR"
PKG_RES="$RELEASE_ASSERTS/lib/clang/$CLANG_MAJOR"
if [ ! -f "$STAMPS/E-resource" ] || [ ! -f "$RES/share/cfi_ignorelist.txt" ]; then
  log "stage E: overlay resource-dir runtimes from $PKG_RES"
  [ -f "$PKG_RES/share/cfi_ignorelist.txt" ] || die "official clang package missing at $PKG_RES (run arm64-chromium-sync.yml)"
  [ "$("$LLVM_INSTALL/bin/clang" -print-resource-dir)" = "$RES" ] || die "native clang resource dir is not $RES"
  mkdir -p "$RES/share" "$RES/lib"
  cp -a "$PKG_RES/share/." "$RES/share/"
  for triple in aarch64-unknown-linux-gnu x86_64-unknown-linux-gnu; do
    [ -d "$PKG_RES/lib/$triple" ] && sync_dir "$PKG_RES/lib/$triple" "$RES/lib/$triple"
  done
  touch "$STAMPS/E-resource"
fi

# ---- stage F: native clang-format at the same LLVM revision -------------------
# crubit_shared_args.gni formats generated headers with
# //buildtools/linux64-format/clang-format (an x86-64 GCS download on Linux).
if [ ! -f "$STAMPS/F-clang-format" ] || ! is_aarch64 "$FORMAT_DIR/clang-format"; then
  log "stage F: ninja clang-format in llvm-host-build"
  if [ -f "$LLVM_BUILD/build.ninja" ]; then
    "${THROTTLE[@]}" ninja -C "$LLVM_BUILD" -j "$JOBS" -l 8 clang-format 2>&1 | tail -5
  fi
  if is_aarch64 "$LLVM_BUILD/bin/clang-format"; then
    stage_clang_format "$LLVM_BUILD/bin/clang-format"
  else
    die "could not build an aarch64 clang-format in $LLVM_BUILD"
  fi
  touch "$STAMPS/F-clang-format"
fi

# ---- stage G (amd64 cross only): x86_64 Rust std -------------------------------
# Ported from docs/amd64-cross-build.md (patches-156/0038), step 3/4.
if [ "$NEED_X64" = 1 ] && ! ls "$RUST_TC"/lib/rustlib/x86_64-unknown-linux-gnu/lib/libstd-*.rlib >/dev/null 2>&1; then
  log "stage G: x86_64 Rust std via -Z build-std with the installed rustc"
  AMD64_SYSROOT="$SRC/build/linux/debian_bullseye_amd64-sysroot"
  [ -d "$AMD64_SYSROOT/usr" ] || die "amd64 sysroot missing at $AMD64_SYSROOT (run arm64-chromium-sync.yml)"
  if [ ! -e "$RUST_TC/lib/rustlib/src/rust/library" ]; then
    mkdir -p "$RUST_TC/lib/rustlib/src"
    ln -sfn "$TP/rust-src" "$RUST_TC/lib/rustlib/src/rust"
  fi
  LINKER="$BUILD_ROOT/bin/x64-clang-linker.sh"
  mkdir -p "$BUILD_ROOT/bin" "$BUILD_ROOT/x64-std-build/src"
  cat > "$LINKER" <<EOF
#!/bin/sh
exec "$LLVM_INSTALL/bin/clang" --target=x86_64-unknown-linux-gnu --sysroot="$AMD64_SYSROOT" -fuse-ld=lld "\$@"
EOF
  chmod 0755 "$LINKER"
  printf '[package]\nname = "x64_std_scratch"\nversion = "0.0.0"\nedition = "2021"\n[lib]\npath = "src/lib.rs"\n' \
    > "$BUILD_ROOT/x64-std-build/Cargo.toml"
  : > "$BUILD_ROOT/x64-std-build/src/lib.rs"
  (
    cd "$BUILD_ROOT/x64-std-build"
    RUSTC="$RUST_TC/bin/rustc" RUSTC_BOOTSTRAP=1 \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="$LINKER" \
    CC_x86_64_unknown_linux_gnu="$LLVM_INSTALL/bin/clang" \
    CFLAGS_x86_64_unknown_linux_gnu="--target=x86_64-unknown-linux-gnu --sysroot=$AMD64_SYSROOT" \
      "${THROTTLE[@]}" "$RUST_TC/bin/cargo" build --release --target x86_64-unknown-linux-gnu -Z build-std=std
  ) 2>&1 | tee -a "$EVIDENCE/toolchain-G.log" | tail -10
  mkdir -p "$RUST_TC/lib/rustlib/x86_64-unknown-linux-gnu/lib"
  find "$BUILD_ROOT/x64-std-build/target/x86_64-unknown-linux-gnu/release/deps" -maxdepth 1 -name 'lib*.rlib' \
    ! -name 'libx64_std_scratch*' -exec cp -f {} "$RUST_TC/lib/rustlib/x86_64-unknown-linux-gnu/lib/" \;
fi

# ---- mark, verify, cache -------------------------------------------------------
echo "$KEY" > "$RUST_TC/.antimony-toolchain-key"
if ! verify > "$EVIDENCE/toolchain-verify-post.txt" 2>&1; then
  cat "$EVIDENCE/toolchain-verify-post.txt" >&2
  die "toolchain verification failed after build"
fi
log "caching toolchain to $CACHE"
rm -f "$CACHE/.complete"
sync_dir "$LLVM_INSTALL" "$CACHE/llvm-host-install"
sync_dir "$RUST_TC" "$CACHE/rust-toolchain"
install -m 0755 "$FORMAT_DIR/clang-format" "$CACHE/clang-format"
echo "$KEY" > "$CACHE/.complete"
record
log "toolchain ready"
