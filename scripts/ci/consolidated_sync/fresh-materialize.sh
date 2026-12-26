#!/usr/bin/env bash
# Ordinary pinned source materialization. Existing legacy checkout is never adopted.
set -euo pipefail
umask 022
test "$ACTUAL_RUNNER" = ubuntu
test "$(uname -m)" = aarch64
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$root")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(stat -c %u -- "$root")" = "$(id -u)"
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
export DEPOT_TOOLS_UPDATE=0 GIT_OPTIONAL_LOCKS=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 PYTHONDONTWRITEBYTECODE=1
case "$PHASE" in
  checkout)
    test "$(df -BG --output=avail "$root" | tail -1 | tr -dc '0-9')" -ge 120
    python3 -I -B scripts/ci/fresh_sync_checkout.py checkout "$root" "$boot"
    ;;
  deps)
    python3 -I -B scripts/ci/fresh_sync_checkout.py verify-checkout "$root" "$boot"
    if [[ -e "$root/.antimony-fresh-gclient.json" || -L "$root/.antimony-fresh-gclient.json" ]]; then
      python3 -I -B scripts/ci/fresh_sync_checkout.py verify-sync "$root" "$boot"
      printf 'stage=fresh-gclient-existing-verified\n'
      exit 0
    fi
    # A completed overlay must never go through gclient again.
    test ! -e "$root/.antimony-source-overlay-43.json" && test ! -L "$root/.antimony-source-overlay-43.json"
    mkdir -p evidence
    logroot="$root/.sync-evidence"
    if [[ ! -e "$logroot" ]]; then mkdir -m 0700 "$logroot"; fi
    test -d "$logroot" && test ! -L "$logroot"
    test "$(stat -c %u -- "$logroot")" = "$(id -u)"
    logdir="$logroot/$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
    mkdir -m 0700 "$logdir"
    # Preserve the previously reviewed bounded writeback settings for the SD sync.
    sudo -n sysctl -w vm.dirty_background_bytes=16777216 vm.dirty_bytes=67108864
    test "$(sysctl -n vm.dirty_background_bytes)" = 16777216
    test "$(sysctl -n vm.dirty_bytes)" = 67108864
    sysctl vm.dirty_background_bytes vm.dirty_bytes | tee evidence/sysctl.txt
    export PATH="$root/depot_tools:$PATH"
    unset VPYTHON_BYPASS
    (
      cd "$root"
      PYTHONUNBUFFERED=1 timeout --kill-after=30s 28800s nice -n 19 ionice -c3 \
        "$root/depot_tools/vpython3" -vpython-spec "$root/depot_tools/vpython.toml" \
        "$GITHUB_WORKSPACE/scripts/ci/fresh_gclient_sync.py" "$root" 2>&1 | tee "$logdir/sync.log"
    )
    test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
    test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
    python3 -I -B - "$logdir/sync.log" evidence/deferred-inputs.json <<'PY'
import json,sys
from pathlib import Path
log,out=map(Path,sys.argv[1:])
rows=[]
with log.open() as f:
    for line in f:
        if line.startswith("FRESH_GCLIENT_DEFERRED_JSON="):
            rows.append(json.loads(line.split("=",1)[1]))
if len(rows)!=1:raise ValueError("Missing/ambiguous gclient deferral completion evidence")
out.write_text(json.dumps(rows[0],sort_keys=True))
PY
    python3 -I -B scripts/ci/fresh_sync_checkout.py seal-sync "$root" "$boot" evidence/deferred-inputs.json
    ;;
  *) exit 2;;
esac
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
