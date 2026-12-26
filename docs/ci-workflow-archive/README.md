# Historical CI workflow definitions

These 48 YAML files are exact Git blobs moved out of `.github/workflows/` on the four-workflow consolidation branch. GitHub Actions does not discover workflows here. They remain available as historical evidence and in their original commits/run logs. Do not dispatch them as normal prerequisites.

Active ordinary entry points: source sync, ARM64 release, AMD64 release, package upload. All four default to `all`. See [the runbook](../four-workflow-consolidation.md). Existing repository CI and read-only qualification/diagnostic jobs remain active; explicit bounded repair/recovery jobs are retained only for faults, outside the normal path. In particular, the five bounded dependency-recovery wrappers and historical LLVM native resume are retained for explicit diagnosis/recovery, and the pinned dependency manifest is read-only. The older combined build and Chromium 153 content_shell publishing wrapper are archived, not part of the 159 release path.

[Archive index](index.json) records the exact original Git blob identity and stage classification for each file. No scripts or old GitHub run artifacts were deleted.
