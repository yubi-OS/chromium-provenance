#!/usr/bin/env bash
# Initial fresh native release lane: all 43 patches, no historical transitions.
set -euo pipefail
phase=$1; root=$2; boot=$3; repo=$4
case "$phase" in configure|build|deb|rpm) ;; *) exit 2;; esac
src="$root/src"; inter="$src/third_party/rust-toolchain-intermediate"
llvm="$inter/llvm-host-install"; out="$src/out/arm64-release"
medium='/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
health() {
  test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
  test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
}
owned_dir() {
  test -d "$1" && test ! -L "$1" && test "$(realpath -e -- "$1")" = "$1"
  test "$(stat -c %u -- "$1")" = "$(id -u)"
  test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$1")" = "$medium"
}
health
for p in "$src" "$inter" "$llvm"; do owned_dir "$p"; done
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$repo/docs/arm64-release-args.gn")" = b54c58ea89b835aee4aee0249f946459b7e38c48
work=$(mktemp -d /dev/shm/chromium-guarded-release.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/evidence"
mapfile -t patches < <(find "$repo/patches/patches-159" -maxdepth 1 -type f -name '0*.patch' -print | LC_ALL=C sort)
test "${#patches[@]}" = 43
bash "$repo/scripts/ci/verify_guarded_release_overlay_43.sh" "$src" 320e043c27115e490236803d38a3bac84239eff5 "$work/evidence" fresh "${patches[@]}"
health
python3 -I -B "$repo/scripts/ci/guarded_release_package_boundary.py" source "$src"
# Confirm release packager tools exist before the long browser compile.
for tool in fakeroot dpkg dpkg-deb xz ar rpmbuild rpm rpm2cpio readelf; do
  command -v "$tool"
done
test -x /usr/lib/rpm/find-requires
# Dedicated packager phase avoids concurrent high-memory compression.
xz --version
rpm --version
python3 -I -B "$repo/scripts/ci/seal_native_arm64_release.py" "$src" "$boot" | tee "$work/toolchain.txt"
tail -n1 "$work/toolchain.txt" > "$work/toolchain.json"
python3 -I -B "$repo/scripts/ci/verify_llvm_link_affinity.py" "$llvm" | tee "$work/affinity.txt"
cpus=$(tail -n1 "$work/affinity.txt")
[[ "$cpus" =~ ^[0-9]+,[0-9]+$ ]]
test "$(file -L /usr/bin/ninja)" != ""
file -L /usr/bin/ninja | grep -F 'ARM aarch64'
sed "s#@LLVM_HOST_INSTALL@#$llvm#" "$repo/docs/arm64-release-args.gn" > "$work/args.gn"
test "$(grep -cF "clang_base_path = \"$llvm\"" "$work/args.gn")" = 1
printf '\n# Bound DEB compression independently of LLVM affinity.\nlinux_debian_pkg_xz_nthreads = 1\n' >> "$work/args.gn"
# Scope all outputs to an owned directory; never adopt unrelated outputs.
if test "$phase" = configure; then
  if test ! -d "$src/out"; then mkdir "$src/out"; fi
  owned_dir "$src/out"
  if test ! -e "$out" && test ! -L "$out"; then mkdir "$out"; fi
fi
owned_dir "$out"
python3 -I -B - "$work" "$out" "$cpus" "$phase" <<'PY'
import hashlib,json,os,pathlib,shutil,stat,sys
w,out=map(pathlib.Path,sys.argv[1:3]);cpus,phase=sys.argv[3:5]
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def reg(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_nlink!=1 or s.st_dev!=out.stat().st_dev:raise ValueError('Unexpected output '+str(p))
def preserved(p,data):
    if os.path.lexists(p):
        reg(p)
        if p.read_bytes()!=data:raise ValueError('Existing different output preserved '+str(p))
        return
    if phase!='configure':raise ValueError('Missing configure output '+str(p))
    with p.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
toolchain=json.loads((w/'toolchain.json').read_text())
if toolchain.get('schema')!='fresh-native-seal-v1' or toolchain.get('overlay')!='4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1' or 'metagen' not in toolchain.get('toolchain_receipts',{}):raise ValueError('Fresh full source/toolchain/Metagen seal required')
plan={'version':'159.0.8154.112','target':'chrome-release','jobs':2,'cpus':cpus,'toolchain':toolchain,'args_sha256':sha(w/'args.gn'),'ninja_sha256':sha(pathlib.Path('/usr/bin/ninja').resolve()),'out':str(out),'inode':out.stat().st_ino,'device':out.stat().st_dev}
data=(json.dumps(plan,sort_keys=True,separators=(',',':'))+'\n').encode()
owner=out/'.antimony-arm64-release-owner.json'
if not os.path.lexists(owner):
    if phase!='configure' or any(out.iterdir()):raise ValueError('Existing unowned build output preserved')
    if shutil.disk_usage(out).free<100*1024**3:raise ValueError('Insufficient initial release space')
for n in ('.antimony-arm64-release-node-transition.json','.antimony-arm64-release-pinned-node-transition.json','.antimony-arm64-chip-source-transition.json'):
    if os.path.lexists(out/n):raise ValueError('Mixed fresh and historical release evidence preserved')
preserved(owner,data)
preserved(out/'args.gn',(w/'args.gn').read_bytes())
print('stage=arm64-release-plan-verified sha256='+sha(owner))
PY
health
owned_dir "$src/build/config"
timeout --kill-after=3s 60s nice -n 19 ionice -c3 python3 -I -B "$repo/scripts/ci/guarded_gclient_gn_args.py" "$phase" "$root"
health
cd "$src"
gn="$src/buildtools/linux64/gn"
reuse=$(python3 -I -B "$repo/scripts/ci/guarded_release_package_boundary.py" "fresh-resume-$phase" "$out")
case "$reuse" in
  reuse) health; printf 'stage=fresh-arm64-phase-reused phase=%s\n' "$phase"; exit 0;;
  run) ;;
  *) exit 2;;
esac
if test "$phase" = configure; then
  nice -n 19 ionice -c3 taskset -c "$cpus" "$gn" gen "$out"
  health
  for a in target_cpu is_official_build use_siso use_thin_lto is_cfi linux_debian_pkg_xz_nthreads; do
    "$gn" args "$out" --list="$a" --short | tee "$work/gn-$a.txt"
  done
  grep -Eq '^target_cpu = "arm64"$' "$work/gn-target_cpu.txt"
  grep -E '^is_official_build = true$' "$work/gn-is_official_build.txt"
  grep -E '^use_siso = false$' "$work/gn-use_siso.txt"
  grep -E '^use_thin_lto = true$' "$work/gn-use_thin_lto.txt"
  grep -E '^is_cfi = (true|false)$' "$work/gn-is_cfi.txt"
  grep -E '^linux_debian_pkg_xz_nthreads = 1$' "$work/gn-linux_debian_pkg_xz_nthreads.txt"
  python3 -I -B - "$out" "$work" <<'PY'
import hashlib,json,os,pathlib,stat,sys
out,w=map(pathlib.Path,sys.argv[1:])
def sha(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=out.stat().st_dev:raise ValueError('Unexpected GN output '+str(p))
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
r={'plan_sha256':sha(out/'.antimony-arm64-release-owner.json'),'args_sha256':sha(out/'args.gn'),'build_ninja_sha256':sha(out/'build.ninja'),'toolchain_ninja_sha256':sha(out/'toolchain.ninja'),'gclient_args_sha256':sha(out.parents[1]/'build/config/gclient_args.gni'),'effective_args':{p.stem[3:]:p.read_text().strip() for p in w.glob('gn-*.txt')}}
p=out/'.antimony-arm64-gn-verified.json';data=(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n').encode()
if os.path.lexists(p):
    sha(p)
    if p.read_bytes()!=data:raise ValueError('Existing GN receipt differs')
else:
    with p.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
print('stage=arm64-gn-verified receipt_sha256='+hashlib.sha256(data).hexdigest())
PY
else
  python3 -I -B - "$out" <<'PY'
import hashlib,json,pathlib,stat,os,sys
out=pathlib.Path(sys.argv[1])
def sha(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=out.stat().st_dev:raise ValueError('Unexpected GN file '+str(p))
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
proof=out/'.antimony-arm64-gn-verified.json';sha(proof);r=json.loads(proof.read_text())
for k,n in [('plan_sha256','.antimony-arm64-release-owner.json'),('args_sha256','args.gn'),('build_ninja_sha256','build.ninja'),('toolchain_ninja_sha256','toolchain.ninja')]:
    if sha(out/n)!=r[k]:raise ValueError('GN receipt differs '+n)
if sha(out.parents[1]/'build/config/gclient_args.gni')!=r['gclient_args_sha256']:raise ValueError('GN input differs from configure receipt')
PY
  health
  boundary="$repo/scripts/ci/guarded_release_package_boundary.py"
  python3 -I -B "$boundary" "$phase-pre" "$out"
  # CPU affinity limits LLVM ThinLTO; package runs are separate and serial.
  case "$phase" in
    build) nice -n 19 ionice -c3 taskset -c "$cpus" /usr/bin/ninja -C "$out" -j2 -l8 chrome;;
    deb)
      # Explicit GN -T1; report runner xz memory limits under affinity.
      taskset -c "$cpus" xz --robot --info-memory
      XZ_DEFAULTS=--memlimit-compress=4GiB XZ_OPT= nice -n 19 ionice -c3 taskset -c "$cpus" /usr/bin/ninja -C "$out" -j1 -l8 chrome/installer/linux:stable_deb;;
    rpm) nice -n 19 ionice -c3 taskset -c "$cpus" /usr/bin/ninja -C "$out" -j1 -l8 chrome/installer/linux:stable_rpm;;
  esac
  health
  python3 -I -B "$boundary" "$phase-post" "$out"
fi
health
