#!/usr/bin/env bash
set -euo pipefail
test "$ACTUAL_RUNNER" = ubuntu
test "$(dpkg --print-architecture)" = arm64
device='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
for dir in / /etc /usr /usr/bin /var /var/lib/dpkg /var/lib/apt /var/cache/apt /var/log /srv/chromium-ci/chromium-build; do
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$dir")" = "$device"
done
test "$(findmnt -n -o FSTYPE -T /tmp)" = tmpfs
boot=$(cat /proc/sys/kernel/random/boot_id)
test "$boot" = 11e10278-b2e8-454b-ad75-331d7b319ac4
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
printf '%s boot=%s stage=packager-install-preflight\n' "$(date -u +%FT%TZ)" "$boot"
export LC_ALL=C
top=(fakeroot=2.1.4-1ubuntu2 rpm=6.1.0-1 rpm2cpio=6.1.0-1)
apt_opts=(-o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= -o DPkg::Lock::Timeout=0 -o Acquire::Retries=0 -o Acquire::http::Dl-Limit=3072 -o Acquire::https::Dl-Limit=3072 --no-install-recommends --no-remove --no-upgrade)
plan=$(timeout 45s sudo -n env LC_ALL=C apt-get "${apt_opts[@]}" --simulate install "${top[@]}")
python3 -I -B - "$plan" <<'PY'
import re,sys,subprocess
allowed={"debugedit=1:5.3-4ubuntu1":[52094,260096],"fakeroot=2.1.4-1ubuntu2":[68114,295936],"libfakeroot=2.1.4-1ubuntu2":[34490,172032],"libfsverity0=1.6-1.2ubuntu2":[10802,82944],"liblua5.3-0=5.3.6-4":[140016,547840],"librpm-sequoia-1=1.10.2-1":[859118,2719744],"librpm10=6.1.0-1":[306300,837632],"librpmbuild10=6.1.0-1":[108360,287744],"librpmio10=6.1.0-1":[116592,361472],"librpmsign10=6.1.0-1":[13504,89088],"rpm-common=6.1.0-1":[41280,1040384],"rpm2cpio=6.1.0-1":[9372,87040],"rpm=6.1.0-1":[262984,1335296]}
lines=sys.argv[1].splitlines()
totals=[m for l in lines if (m:=re.fullmatch(r'0 upgraded, (\d+) newly installed, 0 to remove and \d+ not upgraded\.',l))]
if len(totals)!=1 or any(l.startswith(('Remv ','Purg ')) for l in lines):raise SystemExit('APT upgrade/removal plan not allowed')
selected=set()
for l in lines:
    if not l.startswith('Inst '):continue
    m=re.fullmatch(r'Inst ([a-z0-9+.-]+) \(([^ ]+) Ubuntu:26\.10/stonking \[arm64\]\)',l)
    if not m or f'{m[1]}={m[2]}' not in allowed:raise SystemExit('APT plan differs from reviewed candidate')
    selected.add(f'{m[1]}={m[2]}')
if len(selected)!=int(totals[0][1]):raise SystemExit('APT plan count differs')
for entry in sorted(set(allowed)-selected):
    name,ver=entry.split('=',1)
    v=subprocess.check_output(['dpkg-query','-W','-f=${Version}\t${db:Status-Abbrev}\t${Architecture}',name],text=True,timeout=8)
    if v.strip().split()!=[ver,'ii','arm64']:raise SystemExit('Unselected package is not installed at exact version')
compressed=expanded=0
for entry in sorted(selected):
    output=subprocess.check_output(['apt-cache','-o','Dir::Cache::pkgcache=','-o','Dir::Cache::srcpkgcache=','show',entry],text=True,timeout=8)
    sizes=set()
    for stanza in output.strip().split('\n\n'):
        d=dict(l.split(': ',1) for l in stanza.splitlines() if ': ' in l and not l.startswith(' '))
        if d.get('Package')==entry.split('=',1)[0] and d.get('Version')==entry.split('=',1)[1] and d.get('Architecture')=='arm64' and 'Size' in d and 'Installed-Size' in d:
            sizes.add((int(d['Size']),int(d['Installed-Size'])*1024))
    if sizes!={tuple(allowed[entry])}:raise SystemExit('Reviewed package byte size differs')
    a,b=sizes.pop();compressed+=a;expanded+=b
    print(f'stage=packager-install-reviewed {entry} bytes={a} installed_bytes={b}',flush=True)
if len(selected)>13 or compressed>2023026 or expanded>8117248:raise SystemExit('Reviewed budget exceeded')
print(f'stage=packager-install-plan count={len(selected)} compressed_bytes={compressed} installed_bytes={expanded}',flush=True)
PY
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
nice -n 19 ionice -c3 sudo -n env LC_ALL=C DEBIAN_FRONTEND=noninteractive apt-get "${apt_opts[@]}" --assume-yes -o Dpkg::Options::=--force-confold install "${top[@]}"
test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
python3 -I -B - <<'PY'
import subprocess
allowed=["debugedit=1:5.3-4ubuntu1","fakeroot=2.1.4-1ubuntu2","libfakeroot=2.1.4-1ubuntu2","libfsverity0=1.6-1.2ubuntu2","liblua5.3-0=5.3.6-4","librpm-sequoia-1=1.10.2-1","librpm10=6.1.0-1","librpmbuild10=6.1.0-1","librpmio10=6.1.0-1","librpmsign10=6.1.0-1","rpm-common=6.1.0-1","rpm2cpio=6.1.0-1","rpm=6.1.0-1"]
for entry in allowed:
    name,ver=entry.split('=',1)
    v=subprocess.check_output(['dpkg-query','-W','-f=${Version}\t${db:Status-Abbrev}\t${Architecture}',name],text=True,timeout=8)
    if v.strip().split()!=[ver,'ii','arm64']:raise SystemExit('Installed package differs '+entry)
    print('stage=packager-install-package-verified '+entry,flush=True)
PY
for tool in fakeroot dpkg dpkg-deb xz ar rpmbuild rpm rpm2cpio readelf; do
  command -v "$tool"
done
test -x /usr/lib/rpm/find-requires
fakeroot --version
rpmbuild --version
rpm --version
printf '%s boot=%s stage=packager-prereqs-verified\n' "$(date -u +%FT%TZ)" "$boot"
