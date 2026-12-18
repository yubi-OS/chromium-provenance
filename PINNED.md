# Pinned upstream

| Component | Pin | Source |
|---|---|---|
| Chromium stable (Linux) | `159.0.8154.112` | Chromium Stable, pinned 2026-12-17; `chrome/VERSION` at the commit reads 159.0.8154.112 (chromium.googlesource.com, checked 2026-12-17) |
| Chromium commit | `320e043c27115e490236803d38a3bac84239eff5` | same |
| Overlay patch series | `patches/patches-159/` | 42 patches, described in `patches/patches-159/SERIES.md` |
| Fork | https://github.com/yubi-OS/chromium (mirror of chromium/chromium, main only, created 2026-09-09T20:44:29Z) | GitHub API |
| c2pa-rs | TBD (pin on first vendoring) | https://github.com/contentauth/c2pa-rs |
| adobe/trustmark | TBD | https://github.com/adobe/trustmark |
| Binoculars | TBD | https://github.com/ahans30/Binoculars |

CI parses the first three rows: `arm64-chromium-sync.yml` and `arm64-chromium-build.yml` read the version, the commit and the patch directory plus patch count from this table. Keep their format (backticked values, `N patches`).

## Toolchain revisions at the pin (informational)

Read from the pinned tree; the native aarch64 toolchain cache on the build host is keyed by these values (`scripts/ci/native-toolchain.sh`).

| Tool | Revision at `320e043c` | Defined in |
|---|---|---|
| Clang/LLVM | `llvmorg-24-init-17044-gc3223914`, sub-revision 1 (package `llvmorg-24-init-17044-gc3223914-1`, resource dir `lib/clang/24`) | `tools/clang/scripts/update.py` |
| Rust | `96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9`, sub-revision 4 | `tools/rust/update_rust.py` |
| Crubit | `6cdbd6b427cbaf539e32c84d8df42a4830981304` | `tools/rust/update_rust.py` |
| bindgen | `73c69d681eec90b84ffba4f993b5fb2f19580781` (unchanged from 156) | `tools/rust/update_rust.py` |
| GN | `git_revision:4df39f484f1f49f5c7f6264adc88d27811cb7b00` (CIPD `gn/gn/linux-arm64`) | `DEPS` |
| TypeScript (tsgo) | `7.0.2` (CIPD linux-amd64; native arm64 binary from npm `@typescript/typescript-linux-arm64@7.0.2`) | `DEPS` |

Previous pins: `156.0.8078.47` (`1d17a2e2ee147bb7d6ae2ab6abdb3a2510c17775`, `patches/patches-156/`), `153.0.8010.36` (`507c6ee3e2f3b2ca0e660547e5b9ea4820c67f4c`, `patches/patches-153/`).

Bump procedure: update this table, regenerate `patches/` against the new tag, run `verifier` + `components` tests, open a PR titled `chore(pin): chromium <version>`.
