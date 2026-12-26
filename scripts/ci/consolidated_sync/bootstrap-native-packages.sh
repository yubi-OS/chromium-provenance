#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
test "$(dpkg --print-architecture)" = arm64
device='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for dir in / /etc /usr /usr/bin /var /var/lib/dpkg /var/cache/apt /var/log /srv/chromium-ci/chromium-build; do
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$dir")" = "$device"
done
test "$(findmnt -n -o FSTYPE -T /tmp)" = tmpfs
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
boot=$(cat /proc/sys/kernel/random/boot_id)
printf '%s boot=%s stage=native-tools-preflight\n' "$(date -u +%FT%TZ)" "$boot"
export LC_ALL=C
apt_opts=(
  -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=
  -o DPkg::Lock::Timeout=0 -o Acquire::Retries=0
  -o Acquire::http::Dl-Limit=3072 -o Acquire::https::Dl-Limit=3072
  --no-install-recommends --no-remove --no-upgrade
)
top=(nodejs=24.19.0+dfsg+~cs24.13.3-1ubuntu1 ninja-build=1.13.2-1 gperf=3.3-1)
allowed=(
    gperf=3.3-1
    libada-url0-3=3.4.4-1
    libhdr-histogram6=0.11.8-4build1
    libllhttp9.4=9.4.3+~cs12.11.9-2
    libsimdjson33=4.6.8-1
    node-corepack=0.35.0-2
    nodejs=24.19.0+dfsg+~cs24.13.3-1ubuntu1
    node-xtend=4.0.2-3
    node-acorn=8.17.0+ds+~cs28.27.25-1
    node-balanced-match=2.0.0-1
    node-brace-expansion=2.1.4+~1.1.2-1
    node-minimatch=9.0.7-1
    node-ms=2.1.3+~cs0.7.31-3
    node-debug=4.4.3+~4.1.13-1
    node-lru-cache=11.2.7-7
    node-semver=7.7.4+~cs9.7.4-2
    node-llhttp=9.4.3+~cs12.11.9-2
    node-undici=8.9.0+dfsg+~cs3.2.0-1
    libnode137=24.19.0+dfsg+~cs24.13.3-1ubuntu1
    ninja-build=1.13.2-1
)
plan=$(timeout --kill-after=2s 25s apt-get "${apt_opts[@]}" --simulate install "${top[@]}")
printf '%s\n' "${allowed[@]}" | timeout 10s python3 -I -B -c '
import re
import sys
allowed = set(line.strip() for line in sys.stdin if line.strip())
p = sys.argv[1].splitlines()
totals = [re.fullmatch(r"0 upgraded, (\d+) newly installed, 0 to remove and \d+ not upgraded\.", x) for x in p]
totals = [x for x in totals if x]
if len(totals) != 1 or any(x.startswith(("Remv ", "Purg ")) for x in p):
    raise SystemExit("Unexpected APT upgrade/removal plan")
pending = set()
for x in p:
    if not x.startswith("Inst "):
        continue
    m = re.match(r"^Inst ([a-z0-9+.-]+) \(([^ ]+) Ubuntu:26\.10/stonking \[(arm64|all)\]\)", x)
    if m is None or (f"{m[1]}={m[2]}") not in allowed:
        raise SystemExit("APT plan differs from reviewed package, version or source")
    pending.add(f"{m[1]}={m[2]}")
if len(pending) != int(totals[0][1]):
    raise SystemExit("APT plan has duplicate or unreviewed operations")
for item in sorted(pending):
    print("stage=native-tools-reviewed-package " + item)
' "$plan"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
timeout --kill-after=15s 240s nice -n 19 ionice -c3 sudo -n env LC_ALL=C DEBIAN_FRONTEND=noninteractive \
  apt-get "${apt_opts[@]}" --assume-yes -o Dpkg::Options::=--force-confold install "${top[@]}"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
readback=$(dpkg-query -W -f='${Package}=${Version}\t${db:Status-Abbrev}\n' nodejs ninja-build gperf)
printf '%s\n' "$readback"
for item in "${top[@]}"; do
  printf '%s\n' "$readback" | awk -v want="$item" 'BEGIN {ok=0} $1==want && $2=="ii" {ok=1} END {exit !ok}'
done
for bin in /usr/bin/node /usr/bin/ninja /usr/bin/gperf; do
  test -x "$bin"
  file -L "$bin" | grep -F 'ARM aarch64'
done
printf '%s boot=%s stage=native-tools-verified\n' "$(date -u +%FT%TZ)" "$boot"
