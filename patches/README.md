# Patches

Chromium provenance-gate series for Antimony, one directory per Chromium pin. `PINNED.md` names the active series and its patch count; CI reads both from there.

| Directory | Chromium | Base commit | Patches | Status |
|---|---|---|---|---|
| `patches-153/` | 153.0.8010.36 | `507c6ee3e2f3b2ca0e660547e5b9ea4820c67f4c` | 22 (+ SERIES.md) | Historical. Built `antimony-v153.0.8010.36-r2`. CI no longer applies it. |
| `patches-156/` | 156.0.8078.47 | `1d17a2e2ee147bb7d6ae2ab6abdb3a2510c17775` | 39 (+ SERIES.md) | Historical. Built `antimony-v156.0.8078.47-r1`. CI no longer applies it. |
| `patches-159/` | 159.0.8154.112 | `320e043c27115e490236803d38a3bac84239eff5` | 42 (+ SERIES.md) | **Active.** `arm64-chromium-build.yml` applies `patches/patches-159/0*.patch` in filename order. |

Each series is exported with `git format-patch --binary` from the provenance-gate branch of the build tree. `SERIES.md` in each directory describes every patch.

## How CI applies the active series

`scripts/ci/apply_series.sh` applies patch N on top of patches 1..N-1 in a scratch git index seeded from the base commit, so a patch that edits a file an earlier patch changed is checked against the right content. A patch that does not apply stops the run and is named. The script then compares the working tree with the resulting tree and rewrites only the paths that differ: a fully patched tree is left untouched (no mtime churn, no ninja rebuild), and a half-applied or locally edited tree is brought back to exactly base + series. Tracked files outside the series that differ from the base are reset to the base.

Passing the whole series to a single `git apply --check` does not work for this: the check does not chain edits to the same file, so it fails on any series where two patches touch one file. The previous workflow read that failure as "already applied" and continued.

## aarch64 host build environment (patch 0039)

The HIGH-MEM runner builds natively on aarch64. Chromium's toolchain scripts assume an x86-64 Linux host, so `patches-159/0039` carries host-side fixes. What it changes at 159.0.8154.112 (`320e043c`), compared with `patches-156/0039`:

| Area | 156 (patch 0039) | 159 (`patches-159/0039`) |
|---|---|---|
| `DEPS` gperf entry | Removed: CIPD had no linux-arm64 build of `infra/3pp/tools/gperf` at `version:3@3.2` | **Not touched.** DEPS now pins `version:3@3.2.chromium.1`, which has a linux-arm64 instance (ELF aarch64). DEPS stays identical to the pin; `arm64-chromium-sync.yml` checks it with `scripts/ci/cipd_arm64_guard.py` and stages gperf from CIPD (falls back to `/usr/bin/gperf` only if the CIPD binary is missing). |
| `DEPS` reclient entry | Not fetched on this host | Gone from DEPS at 159. |
| `tools/rust/build_rust.py` | `RustTargetTriple()` returns `aarch64-unknown-linux-gnu` on aarch64; host LLVM built with the system clang/cmake; no amd64 Debian sysroot or linux-amd64 OpenSSL on aarch64 | Same fixes, plus: on aarch64 the arm64 Debian sysroot is fetched (build.py uses it as `CMAKE_SYSROOT` for the host LLVM; `native-toolchain.sh` stage A2 runs build.py with `--skip-checkout`, which never downloads it), and the `/usr/bin/cargo` override in `VendorForStdlib` applies only on aarch64. |
| `tools/rust/host_tools.py` | (file did not exist) | New file in 159. `GetHostDebianSysroot()` returns the arm64 Debian sysroot on aarch64 instead of the hardcoded amd64 one; bindgen and Crubit host builds use it. |
| `tools/rust/build_bindgen.py` | Not used (bindgen 0.73.2 from `cargo install`) | `FetchNcurseswLibrary()` fetches `infra/3pp/static_libs/ncursesw/linux-arm64` on aarch64 (same `version:2@6.0.chromium.1`). |
| `tools/rust/build_crubit.py` | Ran unpatched | Unpatched. It builds `rs_bindings_from_cc` and Abseil (CMake) and takes the sysroot from `host_tools.py`. |
| `third_party/typescript/typescript.py` | Selects `linux-arm64/src/lib/tsc` on aarch64 | Same. `tsgo.gni` still lists `linux-amd64/src/lib/tsc` on every Linux host, so the sync workflow swaps that binary for the native arm64 `tsc` 7.0.2 and mirrors the whole `lib/` (with Chromium's patched `lib/*.d.ts`) to `linux-arm64/src/lib/`. |
| `tools/clang/translation_unit/CMakeLists.txt` | `target_link_libraries(... PRIVATE ...)` | Same. |

`scripts/ci/native-toolchain.sh` checks for the `build_rust.py`, `host_tools.py` and `build_bindgen.py` fixes before it runs the upstream build scripts and fails with the missing item named. All four checks pass on the tree that `patches-159` produces. When the toolchain cache for the pinned revisions is already complete, the scripts do not run and the check is skipped.

`docs/arm64-release-args.gn` exists twice: in this repo (the template `arm64-chromium-build.yml` renders, with `@LLVM_HOST_INSTALL@`) and inside the Chromium tree via patch 0040 (the same args with the absolute `llvm-host-install` path). Keep them in sync.

Host tools that need no patch at 159: `gn` (DEPS fetches `gn/gn/linux-arm64`), `ninja`, `siso`, `cpython3`, the luci tools, `gperf` (all have linux-arm64 CIPD instances). The x86-64 `node` from DEPS is replaced by the host's `/usr/bin/node` at sync time, and `buildtools/linux64-format/clang-format` by a native build at the pinned LLVM revision.
