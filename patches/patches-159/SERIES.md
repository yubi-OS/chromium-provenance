# patches-159: chromium-provenance (Antimony) on Chromium 159.0.8154.112

| | |
|---|---|
| Base | Chromium Stable **159.0.8154.112**, `src@320e043c27115e490236803d38a3bac84239eff5` ("[M159] LevelDB: disable reuse_logs") |
| Patches | 43 (`0001`–`0043`). `git format-patch --binary` output; icon/PNG/ICO changes are binary hunks |
| Derived from | `patches-156/0001..0039` (base `1d17a2e2`), rebased; plus `0040` (restores `patches-153/0020`), `0041` (Regression #1), `0042` (Regression #2) |
| Apply | `git am patches-159/0*.patch` on a `320e043c` checkout. Apply in order: later patches modify files that earlier ones create, so a single `git apply --check 0*.patch` over all files fails by design. That is a git limitation; the original `patches-156` fails the same way at `0003`. |


**2026-12-23 ARM64 bootstrap correction:** patch 0039 now additionally supplies `[target.aarch64-unknown-linux-gnu]` in `tools/rust/config.toml.template`, using the same external LLVM paths as the existing Linux x86-64 target. Without this target table the Rust bootstrap would fall back to its own LLVM source build despite Chromium's separately compiled pinned LLVM. Exact Chromium base template blob `c9fd135422c8f717eb8859d6a30267a279e5e775`, expected postimage `94abc788e4b5f636d5e7f1c32e7020dae65f6f4e`. The revised 0039 passed `git apply --check --whitespace=error` and `git apply` against all six exact upstream files, and the rendered TOML target entries agree. The prior full-series results below describe the December 17 verification; the updated complete series and actual host placement are still to be rerun.

**2026-12-24 M159 compile correction (0043):** native ARM64 build run 51502236897 attempt 2 reached 12,102/12,523 remaining Ninja actions before the chip translation unit failed at `WindowOpenDisposition::NEW_FOREGROUND_TAB`. The pinned M159 Mojo alias declares `kNewForegroundTab = 3`. Patch 0043 changes only that enum name; the destination and foreground-tab navigation are unchanged. Off-host strict application and `git am` on the exact reconstructed file passed, from blob `005c0f6a95736e7690066971ba681be758aea5a7` to `6c6fc2fc4b8e726f5f91e98237eaef297164b211`. The previous 42-member tree and immutable native/GN receipts remain baseline evidence; the guarded release lane derives and verifies the corrected tree and records the separate source transition. Complete native compilation and package verification are still pending.

## Verification (clean room)

The clean-room repo is a new git repository holding only the untouched `320e043c` files the series touches, plus `DEPS`: 85 files, each fetched from gitiles `?format=TEXT` and blob-hash-checked, with upstream modes (`typescript.py`, `build_rust.py` and `build_bindgen.py` are 100755, `host_tools.py` 100644). It has no 153 or 156 objects, so no 3-way fallback is possible. Re-run independently during integration (2026-12-17) after 0039/0040 were reconciled.

| Check | Result |
|---|---|
| `git apply --check` then `git apply`, one patch at a time in order | **42/42 pass. No warnings, no fuzz, no offsets; no output at all.** |
| `git am patches-159/0*.patch` (no `-3`) | **42/42 applied, exit 0. The only output is the 42 `Applying:` lines.** |
| Final trees | `git am` tree = sequential-apply tree = `scripts/ci/apply_series.sh` expected tree = working tree = `d169df483fb0c32671f8ee29cc2fbc44cb729e60` |
| `scripts/ci/apply_series.sh` (the CI path) | Run 1 on the pristine clean room: exit 0, 130 paths written, 0 tracked files reset. Run 2: exit 0, **0 paths rewritten**, no mtime changed (idempotent). `DEPS` equals the pin afterwards. |
| `native-toolchain.sh` `check_aarch64_fixes` | All four detectors pass on the patched tree; on the unpatched 320e043c files all four fire. |
| Policy engine unit tests: `policy.cc` + `policy_unittest.cc`, `-std=c++20 -Wall -Wextra -Werror -DSTANDALONE_TEST` | Compiles and prints `provenance_gate policy tests: PASS`, exit 0, for both the patched-tree copy and the overlay copy that `ci.yml` builds. **g++ is not installed in the sandbox, so this used `zig c++` (clang, `ziglang` wheel) with the same flags;** `ci.yml` runs it with g++ on ubuntu-24.04. |
| `0029`: `ET.parse` on `chromium_strings.grd`, `settings_chromium_strings.grdp`, `glic_strings.grdp` | All 3 are valid XML. 0 lines still match `\bChromium\b`. |
| `0041` C++: 8 translation units (scanner, page-text service, gate throttle, the 3 stores, navigation throttle, renderer observer) | `clang -Wall -Wextra -Werror -Wunreachable-code-aggressive -Wshadow` (`-Wno-unused-parameter`, which Chromium does not enable) against stand-in headers whose signatures were copied from the `320e043c` public headers (`render_frame_host.h`, `navigation_controller.h`, `back_forward_cache.h`, `web_contents.h`, `navigation_throttle.h`, `data_decoder.h`, `render_frame_observer.h`). All OK. |
| `if ((true)) { return false; }` versus a bare `return false;` | Under `-Wunreachable-code-aggressive -Werror` the parenthesized form compiles clean; the bare form errors ("'return' will never be executed"). |
| Lit/Polymer TypeScript (`0016`) | `tsc 5.9 --strict --noImplicitOverride` passes on (a) the final `provenance_page.ts`, with stubbed imports, and (b) the `settings_main.html.ts` / `settings_menu.html.ts` template patterns (protected `this` access, `PROVENANCE?` narrowing). |

**Not verified:** a full `gn gen` / `ninja` build of 159. The sparse tree holds only the 83 touched upstream files.

## Patch table

Status is relative to `patches-156` applied on `320e043c`:
- **clean**: applies unchanged (only the index lines differ).
- **auto**: context drift only; resolved by 3-way with an identical result.
- **resolved**: hand-resolved (details below).
- **new**: not in `patches-156`.

| # | Subject (short) | Files | Status |
|---|---|---|---|
| 0001 | build: provenance_gate policy engine component | 5 | clean |
| 0002 | network: gate throttle wired into content_shell | 4 | clean |
| 0003 | network: gate cancels blocked loads | 1 | clean |
| 0004 | policy: --provenance-mode switch (content_shell) | 1 | clean |
| 0005 | blink: report main-content page text (series 0004) | 9 | clean |
| 0006 | data_decoder: C2PA manifest inspection first cut | 15 | auto (`services/data_decoder/BUILD.gn` and `data_decoder_service.h` context) |
| 0007 | provenance: wire C2PA inspection into the gate | 12 | clean |
| 0008 | provenance: defer the img walk off DidFinishLoad | 2 | clean |
| 0009 | chrome: integrate the gate into the full browser | 17 | **resolved** (`chrome/browser/BUILD.gn`) |
| 0010 | ui: omnibox provenance chip | 7 | **resolved** (`location_bar_view.cc` `Update()`) |
| 0011 | ui: chip persists across navigations | 2 | clean |
| 0012 | ui: provenance interstitial | 9 | auto (`chrome_content_browser_client.cc` include list) |
| 0013 | policy: live modes, persistent exemptions, prefs sync | 18 | clean |
| 0014 | policy: soft-block-images mode | 5 | clean |
| 0015 | ui: disable AI Mode, remove AI settings page | 2 | **resolved** (`settings_ui.cc`, `aim_eligibility_service.cc`) |
| 0016 | policy: session/persistent exemptions + chrome://settings/provenance | 17 | **resolved** (Lit settings shell port) |
| 0017 | fix(settings): prefs_service.h signature + router.ts PROVENANCE | 2 | **resolved** (no-op hunk dropped, subject updated) |
| 0018 | ui: settings/provenance redesign | 2 | resolved (import-block union with 0016's additions) |
| 0019 | ui: settings/provenance Add button inline | 1 | clean |
| 0020 | ui: kill AI Mode omnibox entrypoint via IsAimEligible | 1 | **resolved** (`if ((true))`) |
| 0021 | ui: interstitial drops second sentence | 1 | clean |
| 0022 | ui: chip becomes OmniboxChipButton smart chip | 2 | clean |
| 0023 | ui: chip centered label + security icon | 1 | clean |
| 0024 | policy: radio selected-changed, no mode_ default | 7 | clean |
| 0025 | policy: per-image-URL evidence | 4 | clean |
| 0026 | parser: WebP RIFF C2PA | 1 | clean |
| 0027 | renderer: GetBlockedImages retry 2 s → 500 ms | 2 | clean (superseded in behaviour by 0041) |
| 0028 | series 0017: on-device AI blocking + mode-gated reload | 13 | resolved (import-block union); the reload is removed by 0041 |
| 0029 | series 0018: Antimony rebrand | 27 | **resolved** (3 grd/grdp files regenerated) |
| 0030–0035 | series 0018 fixups 1–6 (icons, vector icons, rotation, copyright, license line) | 9/3/6/8/2/1 | clean; binary blobs byte-identical to net-156 |
| 0036 | series 0019: deb identity antimony | 2 | auto + **`SNAPNAME="antimony"`** (new in 159) |
| 0037 | debian: --novendor icon registration | 1 | clean |
| 0038 | cross-build: clang_arm64_v8_x64 + amd64 docs | 3 | clean |
| 0039 | series 0023: aarch64 host build env | 5 | **resolved** (DEPS hunk dropped; `host_tools.py` + `build_bindgen.py` aarch64 fixes added; see below) |
| 0040 | args: release is_official_build + chrome_pgo_phase=0 (arm64) | 1 | **new** (args aligned with the overlay's `docs/arm64-release-args.gn`) |
| 0041 | fix(provenance): first-visit full block, no reload churn, live mode (Regression #1) | 11 | **new** |
| 0042 | ui: remove "Ask" AI badge + all AI omnibox page actions (Regression #2) | 3 | **new** |

| 0043 | fix(ui): M159 foreground-tab enum for provenance chip | 1 | **new** |

Net check: every file the series adds is byte-identical to net-156, except `provenance_page.ts` (intentional, `0016`) and the files `0041` changes. Every hunk on an upstream file has the same +/- lines as net-156, except the resolutions listed below.

## Conflict resolutions (159 vs 156)

- **0006, 0012**: context drift only. 3-way gives exactly 156's added lines.
- **0009** `chrome/browser/BUILD.gn`: 156's anchor `//components/activity_reporter` moved into a conditional `deps +=` in 159. `"//components/provenance_gate:browser",` now sits in `source_set("core")` `deps`, right after `"//chrome/services/speech/buildflags",`. The `chrome_content_browser_client.cc` hunks apply as-is.
- **0010** `LocationBarView::Update()`: 159 adds a `kOmniboxSkipRedundantLocationBarUpdates` early return at the top of `Update()`.
  - That early return fires only when `!is_initialized_ && browser_ && !contents && !GetWebContents()`: before `Init()`, with no tab, so there is nothing for the chip to show.
  - The chip refresh goes **after** that block and is null-checked: `if (provenance_chip_view_) { provenance_chip_view_->Update(contents); }`. `Update()` can run before `Init()` creates the chip, which 156's unguarded `->` would have crashed on.
  - Every `Update()` from a tab or navigation change (`contents != nullptr`, or after init) still reaches the chip.
- **0015**:
  - `settings_ui.cc` keeps 159's `ai_settings_section` structure and forces `html_source->AddBoolean("showAiPage", false)`.
  - 159 renamed `UpdateShowGlicState` to `SettingsUI::UpdateAiSettingsSection()`. That function now sets `update.Set("showAiPage", false)`.
  - No `(void)` is needed: `ai_settings_section`, `show_ai_features_section` and `enable_ai_mode_search` are all still read by other `AddString`/`AddBoolean` calls, so nothing is left unused.
  - `aim_eligibility_service.cc` `IsEligibleByServer()` uses `if ((true)) { return false; }`.
- **0016** (Settings shell is Lit in 159):
  - Verified first:
    - `chrome/browser/resources/settings/BUILD.gn` at 320e043c still has `web_component_files`; its first entry is `privacy_page/privacy_page_index.ts`, a Polymer `.ts` + `.html` pair.
    - `build_webui.gni` still runs `html_to_wrapper()` on `web_component_files`. With both Polymer and Lit in `ts_deps`, the template is `"detect"`.
    - So `provenance_page` **stays Polymer** and is listed in `web_component_files` after `privacy_page/privacy_page_index.ts`.
  - `settings_main.ts`: import `../provenance_page/provenance_page.js`, plus `protected showProvenancePage_(): boolean`. It must be `protected` because the Lit template, a free function with `this:`, calls it.
  - `settings_main.html.ts`: a new view slot after the AI view:
    ```
    ${this.showProvenancePage_() ? html`<div slot="view" id="provenance">${this.routes_.PROVENANCE && this.renderPlugin_(this.routes_.PROVENANCE) ? html`<settings-provenance-page></settings-provenance-page>` : ''}</div>` : ''}
    ```
    - `renderPlugin_` takes one `Route` in 159.
    - `PROVENANCE?` is optional (0017), hence the `&&` narrowing.
    - **No `.prefs` binding:** 159's `SettingsMainElement` has no `prefs` property (settings moved to prefs2), and the page never read one. `.prefs="${this.prefs}"` would be a tsc error.
  - `settings_menu.ts`: `showProvenancePage_: {type: Boolean}` in `properties`, plus `protected accessor showProvenancePage_: boolean = loadTimeData.getBoolean('showProvenancePage')`.
  - `settings_menu.html.ts`: after the `#ai` entry, `<a role="menuitem" id="provenance" href="/provenance" ?hidden="${!this.showProvenancePage_}" class="cr-nav-menu-item"><cr-icon icon="settings:security"></cr-icon><span class="menu-label">Provenance</span><cr-ripple></cr-ripple></a>`.
  - `route.ts` applies as-is.
  - `provenance_page.ts` gets two additions:
    - **`implements SettingsPlugin` with `searchContents()`**, returning 0 matches. 159's `settings-main` calls `searchContents()` on every `[slot=view] > *` child, so without it the first settings search throws a TypeError.
    - `import '../settings_shared.css.js'`, for the `<style include="settings-shared">` it uses.
  - `settings_ui.cc` (0016): 156's 0016 turned `AddSettingsPageUIHandler()`'s body into a self-recursive call. That hunk is resolved to 159's body (`CHECK(handler, base::NotFatalUntil::M162); web_ui()->AddMessageHandler(...)`). The handler registration and the `showProvenancePage` hunks apply.
- **0017**: its `settings_ui.cc` hunk only reverted that recursion, which 0016 no longer introduces, so the hunk is dropped. The subject now names what the patch does (`prefs_service.h` signature, `router.ts` `PROVENANCE?: Route`).
- **0018, 0028**: `provenance_page.ts` import-block conflicts with 0016's two added imports. Resolved by keeping both (union).
- **0020** `IsAimEligible()`: bare `return false;` becomes `if ((true)) { return false; }`.
- **0029** rebrand:
  - The rule is recovered from 156's 0029 and is rule-exact on `settings_chromium_strings.grdp` and `glic_strings.grdp`, and on every converted line of `chromium_strings.grd`:
    1. `The Chromium Authors` → `yubi-OS`
    2. `\bChromium\b` → `Antimony`
  - The rule is case-sensitive and word-bounded. That keeps `chromium.org` URLs, `ChromiumOS`, `CHROMIUM` ids, `<ph>` placeholders and attributes unchanged.
  - It was re-run on the 320e043c files rather than hand-merging 156's hunks. 156's grd hunk came from an older stale copy: it carried a `use_titlecase` block that 159 dropped and missed 48 newer strings.
  - Result: 739, 143 and 1 changed lines; 0 remaining `\bChromium\b`; all three parse as XML.
  - The license-line attribution (`IDS_VERSION_UI_LICENSE*`) is in `components_chromium_strings.grd`, which 0031/0035 handle unchanged.
- **0036**: also sets `SNAPNAME="antimony"`, a key that is new in 159's `chromium-browser.info`.
- **0039** (reconciled with `scripts/ci/native-toolchain.sh` and `arm64-chromium-sync.yml` during integration):
  - `DEPS`: **no hunk.** 156 removed the gperf CIPD entry because `version:3@3.2` had no linux-arm64 instance. At 320e043c the entry pins `version:3@3.2.chromium.1`, and `infra/3pp/tools/gperf/linux-arm64` exists at that version (downloaded: ELF aarch64). Keeping the entry means DEPS equals the pin, `cipd_arm64_guard.py` reports it OK, the sync workflow stages gperf from CIPD (with `/usr/bin/gperf` only as a fallback), and the sync step never warns about a locally modified DEPS.
  - `tools/rust/build_rust.py`: `RustTargetTriple()` returns `aarch64-unknown-linux-gnu` on aarch64; the host LLVM is built with `--use-system-cmake --host-cc=/usr/bin/clang --host-cxx=/usr/bin/clang++`; `VendorForStdlib` uses `/usr/bin/cargo` on aarch64 (the override now sits after the docstring and is aarch64-only); `AddOpenSSLToEnv()` is skipped on aarch64. The amd64 Debian sysroot download stays inside the Linux branch and is skipped on aarch64 (156's hunk dedented it to function level, so non-Linux hosts would also have fetched it). On aarch64 the **arm64** Debian sysroot is fetched instead: `tools/clang/scripts/build.py` uses it as `CMAKE_SYSROOT` for the host LLVM on aarch64, and `native-toolchain.sh` stage A2 runs build.py with `--skip-checkout`, which never downloads sysroots itself.
  - `tools/rust/host_tools.py` (new in 159): `GetHostDebianSysroot()` returns the arm64 Debian sysroot on aarch64 instead of the hardcoded amd64 one, so bindgen and Crubit (Abseil CMake, cargo link args) build against the sysroot the host LLVM libraries were built with.
  - `tools/rust/build_bindgen.py`: `FetchNcurseswLibrary()` fetches `infra/3pp/static_libs/ncursesw/linux-arm64` on aarch64 (same `version:2@6.0.chromium.1`; the CIPD download URL returns 200).
  - `typescript.py` and `translation_unit/CMakeLists.txt` hunks are unchanged. The sync workflow mirrors the whole `linux-amd64/src/lib/` (native `tsc` plus Chromium's patched `lib/*.d.ts`) into `linux-arm64/src/lib/`, so the `typescript.py` path and `tsgo.gni`'s `linux-amd64` input both resolve.
  - All three `.py` files compile; `build_rust.py` and `build_bindgen.py` keep mode 100755, `host_tools.py` 100644 (upstream modes). All four `check_aarch64_fixes` detectors in `native-toolchain.sh` pass on the patched tree.

## 0040: docs/arm64-release-args.gn

Restores `patches-153/0020`. The values are `is_official_build = true` and `chrome_pgo_phase = 0`, matching `docs/amd64-cross-args.gn` (0038). The other args are the same set as the overlay's `docs/arm64-release-args.gn`, which is the copy `arm64-chromium-build.yml` actually renders into `out/arm64-release/args.gn`: `is_debug = false`, `is_component_build = false`, `symbol_level`/`blink_symbol_level`/`v8_symbol_level = 0`, `treat_warnings_as_errors = false`, `target_cpu = "arm64"`, `use_siso = false`, `clang_base_path` = the native `llvm-host-install` (`/mnt/extended/chromium-build/src/third_party/rust-toolchain-intermediate/llvm-host-install`, the path `native-toolchain.sh` substitutes for `@LLVM_HOST_INSTALL@`), `clang_use_chrome_plugins = false`. The 153-era `rust_bindgen_root = "//third_party/rust-toolchain-intermediate/llvm-host-install"` is dropped: at 159 `build_bindgen.py` installs `bin/bindgen` and `lib/libclang.so*` into `//third_party/rust-toolchain` (the default), and `llvm-host-install` has no `bin/bindgen`. Every arg exists at 320e043c (`clang.gni`, `pgo.gni`, `siso.gni`, `compiler.gni`, `v8.gni`).

## 0041: Regression #1 (content only blocked after a manual reload)

| Part | File(s) | Change |
|---|---|---|
| a | `browser/provenance_page_inspector.{h,cc}`, `browser/provenance_page_text_service.h` | `ProvenancePageImageScanner` is a by-value member of `ProvenancePageTextImpl`, created once per binding. `Scan()` dedupes `"<page origin> <image url>"` in `seen_`, so a repeat report never cancels a `SimpleURLLoader` or `InspectImage`. Finished loaders are erased (map keyed by loader). One `DataDecoder` per scanner, with a 30 s idle window. The inspection pipe is rebound only when no inspection is pending, and its disconnect handler resets it. Caps: 10 new images per report, 512 tracked pairs. |
| b | `renderer/provenance_page_text_observer.{h,cc}` | Each `<img>` URL is reported **once per document**, from the initial posted walk plus one late walk at 1.5 s that sends only new URLs. `GetProvenanceMode` is asked once per document. `GetBlockedImages` and its 8×500 ms retry run **only in `soft_block_images`** and re-query only, never `ReportPageImages`. |
| c | observer, `browser/provenance_page_text_service.{h,cc}` | The 4 s `location.reload()` timer and `ReloadedOrigins()` are removed. `DidCommitProvisionalLoad` resets `reported_`, `reported_urls_`, `page_image_urls_`, mode state, polls and retries, and calls `InvalidateWeakPtrs()`. When evidence lands, `EnforceBlockOnFrame(GlobalRenderFrameHostId, page_origin)` runs on the UI thread: if the live mode is full-block, the origin is not bypassed, and `Evaluate(policy{mode=live}, evidence)` blocks, it flushes that tab's `BackForwardCache` (page activations never run throttles). Then, if the frame is still the primary main frame, `!IsErrorDocument()`, same-origin and not bypassed, it calls `GetController().Reload(content::ReloadType::NORMAL, false)`. This runs once per binding (`block_enforced_`). |
| d | `browser/provenance_gate_throttle.{h,cc}`, `chrome/browser/provenance/provenance_navigation_throttle.{h,cc}` | `EvaluateLive()` copies `policy_` (thresholds) and sets `mode = live_mode`, so `provenance_required` set at runtime fails closed. **New `ProvenanceGateThrottle::WillStartRequest` block** (http(s), full-block modes, bypass marker adopted first) calls `CancelWithError(ERR_BLOCKED_BY_CLIENT)` before any network I/O. **New `ProvenanceNavigationThrottle::WillStartRequest`**: for primary-main-frame http(s) with blocking evidence it returns `CANCEL` + the interstitial HTML. `NavigationRequest::OnStartChecksComplete` at 320e043c passes `result.error_page_content()` to `OnRequestFailedInternal`, the same path as `WillFailRequest`. This also covers prefetch-served navigations, which skip URL-loader throttles. `WillFailRequest` is unchanged; it shares `MaybeInterstitial()`. |
| e | `public/mojom/provenance_gate.mojom`, observer, service | `SetAiBlocking` is renderer→browser, and the renderer's `ProvenancePolicyStore` copy was never populated, so 0028's AI blocking never ran. A new `GetAiBlocking() => (bool enabled, array<string> ai_exempt_origins)` is asked at frame creation and on every commit. `DidCreateScriptContext` uses the cached state and checks exemptions itself. The renderer no longer includes the browser-side policy store header, which also fixes a `gn check` layering violation. `std::ignore =` on `v8::Object::Delete` handles `V8_WARN_UNUSED_RESULT`. |

How it behaves end to end:
1. On a first visit the load is allowed; there is no evidence yet.
2. Images are scanned once. The evidence lands and triggers a browser `Reload()`.
3. Both `WillStartRequest` throttles see the evidence, and the interstitial (an error document) is shown with no network fetch.
4. The interstitial has no images, so there is no loop.
5. Proceed appends `__provenance_bypass=1`, which `WillStartRequest` adopts, and the page loads. The bypass lasts for the session.

Threading: every new path runs on the UI thread (`RenderFrameHost::FromID`, `Reload`, `BackForwardCache::Flush`, mojo replies). The evidence, bypass and policy stores keep their locks.

## 0042: Regression #2 ("Ask" AI badge)

- `LensOverlayHomeworkPageActionController::ShouldShow()` starts with `if ((true)) { return false; }`, so it takes no CallToActionLock and records no metric.
- `page_actions::IsYubiOsBlockedAiPageAction()` blocks `PageActionControllerImpl::Show`, `ShowSuggestionChip` and `ShowAnchoredMessage` for:
  - `kActionAiMode`, `kActionLensOverlayHomework`, `kActionSidePanelShowLensOverlayResults`, `kActionAnchoredContextualCue`, `kActionGlicContextualCueing`, `kActionIndigo`, `kActionSidePanelShowContextualTasks`.
  - All seven are unconditional entries in `chrome_action_id.h` at 320e043c, and `action_ids.h` is already included.
  - `Hide*()` is untouched.
- `OmniboxFieldTrial` `IsAimOmniboxEntrypointEnabled()` starts with `if ((true)) { return false; }`. This closes the non-Google default-search-engine path (`kAim3pEntrypoint`), which never calls `IsAimEligible`. It does not conflict with 0020, which edits a different file.
- Expected test fallout: the AI-mode, homework and Lens page-action interactive UI tests and the contextual-cueing/Indigo page-action browser tests (see `ask-ai-omnibox-159.md` §5).

## Known limits / follow-ups

- **Prerender activations** never run throttles, and the BFCache flush only covers the tab that reported the evidence. Antimony should also disable prerender (or add a `DidFinishNavigation` re-check) if that path matters.
- **AI state timing:** the first document of a new RenderFrame relies on the `GetAiBlocking` reply (requested in the observer constructor) arriving before its script context is created. That is normal because commit waits on the network, but it is not guaranteed for very fast loads such as cache or `data:`. A guaranteed path would be a browser-side `AIManager` gate.
- The `fieldtrial_testing_config.json` features stay live in non-branded builds. Setting `disable_fieldtrial_testing_config = true` in `0040`'s args is optional and was not done because it is a broad change.
- CI follow-ups from the audit: parameterise the sync pin, make patch application strict, and stop hard-coding versions in the release workflows.

## sha256 (first 16 hex)

```
32331b2dc73654f2 0001  80e455ed8d6904da 0002  2aa1225feb9d37b2 0003
66bf91a1257a2e28 0004  dd6ea9ee0ff3db38 0005  a73fdc0addf1e6d0 0006
434332a73682407b 0007  1e43c93a9c1309bf 0008  3fd557a6ba9b18d5 0009
9cdc9b3aafd6a931 0010  92d82f96a90c6aa9 0011  d595d1a867435fdd 0012
26167e36a124fe58 0013  53ab90ddc66c994e 0014  c9da01707c80f37b 0015
36fb1dd81a0bf169 0016  7635cf3bda72ceab 0017  befad4684ec23b82 0018
5d23f9d9a7506423 0019  ca3cadfaaa971d71 0020  529fcfcafa3b9128 0021
cd087384d495af88 0022  7120cf00cebdbc5f 0023  853dae4117b01764 0024
f9667dbff6ee0584 0025  b0355365607c92dc 0026  ebfced06fe06bef4 0027
a655b6a27712cc76 0028  89e5b2069711be2a 0029  0dada8ee086cb67c 0030
1d60c47702eddce4 0031  f2295eda52698073 0032  ac4a312ff762107c 0033
07d432a90e340e31 0034  283554811c501794 0035  455201e649a3c23b 0036
1bb9ac05ac5cfd8f 0037  0cfe370aa49b7f96 0038  172b758453019b15 0039
2d6f7d8f212c783e 0040  fda60368bb982455 0041  4f522f44e982f270 0042
```
