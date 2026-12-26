# Antimony

Antimony is a Linux web browser built on Chromium with an **engine-layer content-provenance gate**: C2PA manifest inspection runs inside the browser (C++ in the data-decoder service), and the browser can block, soft-block, or require provenance for AI-generated content — configurable, user-overridable, and fail-closed in strict mode. There is no extension and no proxy; the gate lives in the browser itself.

Development follows the Brave / ungoogled-chromium model: [`yubi-OS/chromium`](https://github.com/yubi-OS/chromium) is a clean mirror fork that is never patched directly, and this repo pins a Chromium tag (`PINNED.md`) and carries the delta (`components/`, `patches/`, `policy/`, `verifier/`, `demo/`).

**Status: prerelease.** The first packages shipped 2026-10-07 as [`antimony-v153.0.8010.36-r2`](https://github.com/yubi-OS/chromium-provenance/releases/tag/antimony-v153.0.8010.36-r2). The newest published prerelease is [`antimony-v156.0.8078.47-r1`](https://github.com/yubi-OS/chromium-provenance/releases/tag/antimony-v156.0.8078.47-r1) (2026-10-23), built on Chromium 156.0.8078.47. The overlay is now pinned at Chromium 159.0.8154.112 (`PINNED.md`, `patches/patches-159/`); no 159 packages have been published yet. This is not production-ready software; the honest boundaries are listed below and enforced in `CONSTRAINTS.md`.

Project site: [antimonybrowser.com](https://antimonybrowser.com) (also [antimony-browser.com](https://antimony-browser.com)).

## Install (prerelease antimony-v156.0.8078.47-r1)

| Package | Architecture | Size | SHA256 |
|---|---|---|---|
| [antimony-stable_156.0.8078.47-1_amd64.deb](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v156.0.8078.47-r1/antimony-stable_156.0.8078.47-1_amd64.deb) | x86_64 | 135.9 MB | `d7044f69e651aef332ad6a7a06faaf8be4e7107863a8962e670e542f3f5b5335` |
| [antimony-stable_156.0.8078.47-1_arm64.deb](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v156.0.8078.47-r1/antimony-stable_156.0.8078.47-1_arm64.deb) | arm64 | 121.1 MB | `10983fe794b065efb13b085e69a353c7fe061a2aa6ad98633abb599299250f60` |
| [antimony-stable-156.0.8078.47-1.x86_64.rpm](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v156.0.8078.47-r1/antimony-stable-156.0.8078.47-1.x86_64.rpm) | x86_64 | 142.6 MB | `1e7260b6e01bfbfa77599e4a69a3a3118f826146b1e373e92adce4e756384168` |
| [antimony-stable-156.0.8078.47-1.aarch64.rpm](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v156.0.8078.47-r1/antimony-stable-156.0.8078.47-1.aarch64.rpm) | arm64 | 134.6 MB | `7921e25c1cf2a379f7be3ff96b10813704153128426b34e38696900b4a48ecef` |
| [Antimony-156.0.8078.47-x86_64.AppImage](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v156.0.8078.47-r1/Antimony-156.0.8078.47-x86_64.AppImage) | x86_64 | 156.8 MB | `6d159e15e13381a387a5b0d357e1a7f95787ccc7696000ead916b867c3d3e37f` |
| [Antimony-156.0.8078.47-aarch64.AppImage](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v156.0.8078.47-r1/Antimony-156.0.8078.47-aarch64.AppImage) | arm64 | 160.3 MB | `01dd84f7b0ba80778e7332fca82a97e5dad5822dc65da8eb8b47972a5c1ca7a4` |

The release also carries a `SHA256SUMS` file. Verify before installing:

```sh
sha256sum -c SHA256SUMS --ignore-missing
```

The deb and rpm install to `/opt/antimony` under the package name `antimony-stable`. AppImages need unprivileged user namespaces; on Ubuntu 24.04 and later they also need the AppArmor profile in [`packaging/appimage/`](packaging/appimage/README.md). The arm64 AppImage was tested on Ubuntu 26.04; the x86_64 AppImage is not tested yet.

### Previous prerelease (antimony-v153.0.8010.36-r2)

| Package | Architecture | Size | SHA256 |
|---|---|---|---|
| [antimony-stable_153.0.8010.36-1_amd64.deb](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v153.0.8010.36-r2/antimony-stable_153.0.8010.36-1_amd64.deb) | x86_64 | 120.7 MB | `3ffedd4165db5fa6a29e318bdfa4d1eaeebb36d7b91afabcb6a84429db1bbea0` |
| [antimony-stable_153.0.8010.36-1_arm64.deb](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v153.0.8010.36-r2/antimony-stable_153.0.8010.36-1_arm64.deb) | arm64 | 107.7 MB | `1046f0f5c809e1e3785d77f2013f2cc4ce64b3225335ee1abce94be02631e763` |
| [antimony-stable-153.0.8010.36-1.x86_64.rpm](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v153.0.8010.36-r2/antimony-stable-153.0.8010.36-1.x86_64.rpm) | x86_64 | 122.1 MB | `cdfc72060e48c0b4cc7902edc53707d63f1ae32a368633753b33b2552f87e518` |
| [antimony-stable-153.0.8010.36-1.aarch64.rpm](https://github.com/yubi-OS/chromium-provenance/releases/download/antimony-v153.0.8010.36-r2/antimony-stable-153.0.8010.36-1.aarch64.rpm) | arm64 | 109.1 MB | `5472c7a92a9d66bef89daf2fcdc7b506215b938902d1bf278a155cea00ba2c47` |

All published packages are official builds (`is_official_build=true`, thin LTO + CFI) with stripped inner binaries, built from this repo's patch series at the Chromium version in their file names.

## What the gate does

- **C2PA content-credential inspection** shipped: JPEG APP11, PNG caBX, and WebP RIFF JUMBF manifests are parsed in-process; images carrying unverified AI-generation claims can be gated.
- **Four modes** (default `block_on_detect`; change in `chrome://settings/provenance`):

| Mode | Semantics |
|---|---|
| `off` | Gate disabled. |
| `block_on_detect` (default) | Render unless a signal fires. Verifier down → allow + badge (fail-open). |
| `soft_block_images` | Gate-flagged images are replaced in-page with same-dimension notices and a per-page Allow action. |
| `provenance_required` | Media must carry a valid, trusted C2PA manifest with no AI-generation action; verifier down → block (fail-closed). Blocks most of today's web by design. |

- **Bypass scoping**: interstitial Proceed and soft-mode Allow create session- or page-scoped exemptions; persistent per-origin exemptions are managed only in the settings page.
- **On-device model toggle**: optionally removes the browser's on-device AI models (Writer/Rewriter/Summarizer) from the scripting context, with its own exemption list.
- **Omnibox provenance chip** shows gate state per page and opens the settings page.

## What it can and cannot promise

- **Shipped detector:** C2PA AI-action declarations (unverified-manifest gating).
- **Planned detection targets** (not yet enabled): Google SynthID, OpenAI provenance signals, Adobe TrustMark, the Anthropic Claude text watermark (private-preview API, application required), calibrated text classifiers, and a Binoculars backend (disabled until its false-positive rate is measured). Access, actual schemas and calibration must be verified before enabling any adapter.
- **Cannot:** certify content is human-made. Every vendor states in writing that absence of a mark is not evidence of human authorship. Unwatermarked models, paraphrased text and pre-2026-08-02 Claude output are invisible to watermark detectors. The interstitial says so.
- **Never claimed:** "human-verified". Classifier-only blocks use bounded floors (≥800 characters, ≥0.98 confidence) and stay user-overridable.

## Try it

The `demo/` directory carries a test page with a synthetic C2PA-tagged image and a human-generated control. Serve it locally, load it in Antimony, and watch the gate fire in `block_on_detect` or `soft_block_images` mode. The full block-chain demo (scan → evidence → block → interstitial) runs end-to-end on the built browser.

## Layout

```
PINNED.md                    Chromium version + commit + active patch series (CI parses it)
components/provenance_gate/  Policy engine + gate (C++, Chromium style) + unit tests
patches/                     One patch series per Chromium pin; patches-159/ is active (see patches/README.md)
policy/                      Default policy JSON + schema
verifier/                    Cloudflare Worker: single endpoint the browser calls for remote/heavy checks
demo/                        Gate test pages (synthetic C2PA image + human control)
docs/                        ARM64 CI notes, GN args for arm64-release / amd64-release / arm64-qual, ADRs
scripts/                     Host bootstrap and CI helpers (scripts/ci/: CIPD guard, hook runner,
                             patch-series apply, native aarch64 toolchain)
packaging/appimage/          AppArmor profile for the AppImage
```

## Build and CI

The ARM64 Chromium build runs on the org’s self-hosted ARM64 runner (`HIGH-MEM`), and the AMD64 build is cross-compiled from the same tree. The normal release path is four manually dispatched workflows, each defaulting to `all`. Dispatch in order, waiting for each verified successful result before dispatching the next:

1. `arm64-chromium-sync.yml` — pin checkout, materialize source and native host prerequisites, and verify all 43 reviewed patches.
2. `chromium-guarded-arm64-release.yml` — stage native LLVM/Rust/auxiliary tools, configure and build Chrome, package and verify native DEB/RPM.
3. `chromium-guarded-amd64-release.yml` — verify native output, prepare the AMD64 target, configure/build, package and verify cross-built DEB/RPM.
4. `antimony-package-upload.yml` — build or verify both AppImages, validate all six binaries and checksums, and create an unpublished draft using an unused release tag.

Do not enqueue all four at once; the shared high-memory runner concurrency group is a single-writer guard, not a workflow ordering mechanism. Explicit resume phases retain exact receipt checks. Separately scoped diagnostics and recovery workflows are not part of the ordinary four-dispatch route. Superseded workflow definitions are preserved byte-for-byte in [the CI workflow archive](docs/ci-workflow-archive/). GitHub-hosted push/PR CI still validates the policy engine and the verifier independently.

See [the consolidation runbook](docs/four-workflow-consolidation.md) for prerequisites, preserved evidence and validation status. The source consolidation has offline tests; a new complete clean-host replay is not yet verified. [ARM64 CI history](docs/arm64-linux-ci.md) documents the earlier workflow sequence. The pinned GN argument files remain `docs/arm64-release-args.gn` and `docs/amd64-release-args.gn`.

## Known gaps

- **Chromium base is pinned at 159.0.8154.112 for the next release; the newest published packages are 156.0.8078.47.** The rebase cadence is tracked in `PINNED.md`; this README makes no claim that Antimony is security-current with upstream Chromium. Check upstream advisories for CVEs fixed after the pin.
- **Detector coverage is partial.** Only the C2PA path is enabled today; the deferred detectors above have not shipped.
- **Packages are not GPG-signed yet.** Verify with the SHA256 tables above or the release's `SHA256SUMS`; signing infrastructure is on the roadmap.
- **False-positive rate is not yet measured on a public corpus.** Report gate false positives as issues; a dedicated reporting template is planned.
- Full-browser builds run only on the self-hosted build runner (manual dispatch), not on every push.

## Independence

Antimony is an independent open-source project by [yubi-OS](https://github.com/yubi-OS). It is not affiliated with, endorsed by, or certified by Google LLC. Chromium is a trademark of Google LLC; the upstream attribution ("Antimony is made possible by the Chromium open source project") is preserved in the product.
