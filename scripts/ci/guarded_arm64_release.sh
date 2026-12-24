#!/usr/bin/env bash
# Proposed guarded native release lane: no cleanup, checkout rewrite or release.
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
if test "$phase" = configure; then
  # The existing configure path remains tied to its original 42-member source seal.
  bash "$repo/scripts/ci/verify_guarded_release_overlay.sh" "$src" 320e043c27115e490236803d38a3bac84239eff5 "$work/evidence" "${patches[@]:0:42}"
else
  bash "$repo/scripts/ci/verify_guarded_release_overlay_43.sh" "$src" 320e043c27115e490236803d38a3bac84239eff5 "$work/evidence" "$phase" "${patches[@]}"
fi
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
plan={'version':'159.0.8154.112','target':'chrome-release','jobs':2,'cpus':cpus,'toolchain':json.loads((w/'toolchain.json').read_text()),'args_sha256':sha(w/'args.gn'),'ninja_sha256':sha(pathlib.Path('/usr/bin/ninja').resolve()),'out':str(out),'inode':out.stat().st_ino,'device':out.stat().st_dev}
data=(json.dumps(plan,sort_keys=True,separators=(',',':'))+'\n').encode()
owner=out/'.antimony-arm64-release-owner.json'
if not os.path.lexists(owner):
    if phase!='configure' or any(out.iterdir()):raise ValueError('Existing unowned build output preserved')
    if shutil.disk_usage(out).free<100*1024**3:raise ValueError('Insufficient initial release space')
# Keep the original GN owner and first transition immutable. Bind the
# pinned Chromium runtime as a second exact host/node digest transition.
old_node='bb1497bdf93ca44251a2eaaff4fd128d3950b2ca433deba0ad9e16fbd7f24ed5'
previous_node='3e53e5ff5eaa922f1b4308312d50da9091db62d40b87716ad36c60b347e7f984'
new_node='1d85dcfd413b46869a6b34072bdb91e429df128bf8c3381d2dbd57b0f29da225'
original_plan='9611b8f3f72d1d0c84eba176394bb547939643ad803fe514e1bd962627d67063'
original_gn='3cc62be35e2ccd314a643c147c1dd4dfecd88afe1e7c6e9b1e019a7d190c7a28'
previous_transition=out/'.antimony-arm64-release-node-transition.json'
transition=out/'.antimony-arm64-release-pinned-node-transition.json'
if os.path.lexists(owner):
    reg(owner)
    stored=owner.read_bytes()
    if stored!=data:
        if phase=='configure' or hashlib.sha256(stored).hexdigest()!=original_plan:
            raise ValueError('Existing different release owner preserved')
        before=json.loads(stored)
        if before['toolchain']['hashes'].get('host/node')!=old_node or plan['toolchain']['hashes'].get('host/node')!=new_node:
            raise ValueError('Node transition does not match approved exact hashes')
        reg(previous_transition)
        if sha(previous_transition)!='d82e66db41453c13af83055c6b87db8547e93dd4c5345af54bcf7734f41835a4':
            raise ValueError('Previous Node transition evidence differs')
        normalized=json.loads(data)
        normalized['toolchain']['hashes']['host/node']=old_node
        if normalized!=before:
            raise ValueError('Release plan differs beyond the single exact Node runtime change')
        gn=out/'.antimony-arm64-gn-verified.json'
        reg(gn)
        if sha(gn)!=original_gn or json.loads(gn.read_bytes())['plan_sha256']!=original_plan:
            raise ValueError('Original GN receipt differs')
        src=out.parents[1]
        node=src/'third_party/node/linux/node-linux-x64/bin/node'
        native=src/'third_party/node/linux/node-linux-arm64-v24.12.0/bin/node'
        previous=src/'third_party/node/linux/node-linux-arm64/bin/node'
        previous_backup=node.with_name('node.antimony-original-official-v24.19.0')
        if not previous_backup.is_symlink() or previous_backup.resolve(strict=True)!=previous or sha(previous)!=previous_node:
            raise ValueError('Previous official runtime alias differs')
        backup=node.with_name('node.antimony-original-ubuntu-v24.19.0')
        if not node.is_symlink() or node.resolve(strict=True)!=native or sha(native)!=new_node:
            raise ValueError('Verified official Node alias differs')
        if not backup.is_symlink() or backup.resolve(strict=True)!=pathlib.Path('/usr/bin/node') or sha(backup)!=old_node:
            raise ValueError('Preserved original Node alias differs')
        preserved(out/'args.gn',(w/'args.gn').read_bytes())
        tr={'previous_transition_sha256':'d82e66db41453c13af83055c6b87db8547e93dd4c5345af54bcf7734f41835a4','previous_node_sha256':previous_node,'original_plan_sha256':original_plan,'effective_plan_sha256':hashlib.sha256(data).hexdigest(),'gn_receipt_sha256':original_gn,'old_node_sha256':old_node,'new_node_sha256':new_node}
        trdata=(json.dumps(tr,sort_keys=True,separators=(',',':'))+'\n').encode()
        if os.path.lexists(transition):
            reg(transition)
            if transition.read_bytes()!=trdata:raise ValueError('Existing Node transition receipt differs; preserved')
        else:
            if phase!='build':raise ValueError('Missing Node transition receipt; resume build first')
            with transition.open('xb') as f:f.write(trdata);f.flush();os.fsync(f.fileno())
        print('stage=arm64-release-node-transition-verified receipt_sha256='+hashlib.sha256(trdata).hexdigest()+' effective_plan_sha256='+tr['effective_plan_sha256'])
    else:
        if os.path.lexists(transition) or os.path.lexists(previous_transition):raise ValueError('Unexpected transition on unchanged owner plan')
else:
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
  python3 -I -B "$repo/scripts/ci/guarded_chip_transition.py" "$phase" "$src" "$out" "$work/evidence/chip-transition-trees.txt"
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
