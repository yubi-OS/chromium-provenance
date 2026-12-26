#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/bin:/bin
[ "${RUNNER_NAME:-}" = ubuntu ] && [ "$(uname -m)" = aarch64 ] || { echo "Unexpected runner"; exit 1; }
base="$(realpath -e /mnt/extended/chromium-build)"
[ "$base" = /srv/chromium-ci/chromium-build ] || exit 1
ver=159.0.8154.112
boot="$(cat /proc/sys/kernel/random/boot_id)"
errors=/sys/fs/ext4/mmcblk0p1/errors_count
health() { [ "$(cat /proc/sys/kernel/random/boot_id)" = "$boot" ] && [ "$(cat "$errors")" = 0 ] || { echo "Host boot or filesystem state changed"; exit 1; }; }
health
[ "$(df -PB1 "$base" | awk 'NR==2 {print $4}')" -gt 8589934592 ] || { echo "Need 8 GiB free"; exit 1; }
for c in curl dpkg-deb unsquashfs sha256sum python3 taskset nice ionice; do command -v "$c" >/dev/null || { echo "Missing packaging prerequisite $c"; exit 1; }; done
helper="$(dirname -- "$(realpath -e -- "${BASH_SOURCE[0]}")")/antimony_release_receipts.py"
# Reuse completed AppImages only if their exact package-bound receipt and content match.
# An incomplete pair or a mismatch must be preserved, not overwritten.
declare -A needed
for pair in arm64:aarch64 amd64:x86_64; do
  arch="${pair%%:*}"; apparch="${pair#*:}"
  out="$base/src/out/${arch}-release"
  name="Antimony-${ver}-${apparch}.AppImage"
  if [ -e "$out/$name" ] || [ -L "$out/$name" ] || [ -e "$out/$name.receipt.json" ] || [ -L "$out/$name.receipt.json" ]; then
    python3 -I -B "$helper" "$base" existing-appimage "$arch"
    needed[$arch]=0
  else
    # Validate metadata and package receipt before downloading packaging tools.
    python3 -I -B "$helper" "$base" deb "$arch" >/dev/null
    needed[$arch]=1
  fi
done
if [ "${needed[arm64]}" = 0 ] && [ "${needed[amd64]}" = 0 ]; then
  health
  echo "stage=both-appimages-verified-no-release"
  exit 0
fi
work="$(mktemp -d "$base/src/out/.antimony-appimage-159.XXXXXXXX")"
[[ "$work" == "$base/src/out/.antimony-appimage-159."* ]] && [ "$(realpath "$work")" = "$work" ] || exit 1
trap 'rc=$?; if [[ "$work" == "$base/src/out/.antimony-appimage-159."* ]] && [ "$(realpath "$work")" = "$work" ]; then if [ "$rc" = 0 ]; then rm -rf -- "$work"; else echo "Retained scoped work directory: $work"; fi; fi; exit "$rc"' EXIT
cd "$work"
fetch() {
  local url="$1" file="$2" hash="$3"
  curl --fail --location --silent --show-error --connect-timeout 20 --max-time 180 --retry 1 --proto '=https' "$url" -o "$file"
  printf '%s  %s\n' "$hash" "$file" | sha256sum -c -
}
fetch https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-aarch64.AppImage appimagetool f0837e7448a0c1e4e650a93bb3e85802546e60654ef287576f46c71c126a9158
fetch https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-aarch64 runtime-aarch64 00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444
fetch https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64 runtime-x86_64 2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d
chmod 0755 appimagetool
APPIMAGE_EXTRACT_AND_RUN=1 ./appimagetool --version
build_one() {
  local debarch="$1" apparch="$2" deb_size="$3" deb_sha="$4" inner_sha="$5" machine="$6"
  local out="$base/src/out/${debarch}-release" deb="$base/src/out/${debarch}-release/antimony-stable_${ver}-1_${debarch}.deb" name="Antimony-${ver}-${apparch}.AppImage"
  local extracted="$work/extracted-$debarch" appdir="$work/Antimony-$debarch.AppDir" result="$work/$name" runtime="$work/runtime-$apparch"
  health
  [ -f "$deb" ] && [ ! -L "$deb" ] && [ "$(realpath "$deb")" = "$deb" ] || exit 1
  [ "$(stat -c %s "$deb")" = "$deb_size" ] && [ "$(sha256sum "$deb" | awk '{print $1}')" = "$deb_sha" ] || { echo "DEB differs from verified receipt"; exit 1; }
  [ "$(dpkg-deb -f "$deb" Package)" = antimony-stable ] && [ "$(dpkg-deb -f "$deb" Version)" = "$ver-1" ] &&
    [ "$(dpkg-deb -f "$deb" Architecture)" = "$debarch" ] || exit 1
  [ ! -e "$out/$name" ] && [ ! -L "$out/$name" ] && [ ! -e "$out/$name.receipt.json" ] || { echo "Output already exists; preserving it"; exit 1; }
  mkdir "$extracted" "$appdir"
  nice -n 10 ionice -c2 -n5 dpkg-deb -x "$deb" "$extracted"
  [ "$(sha256sum "$extracted/opt/antimony/chrome" | awk '{print $1}')" = "$inner_sha" ] || exit 1
  mkdir -p "$appdir/usr/share/applications" "$appdir/usr/share/icons/hicolor/256x256/apps"
  mv "$extracted/opt/antimony" "$appdir/usr/bin"
  if [ -e "$appdir/usr/bin/antimony" ]; then
    [ -f "$appdir/usr/bin/antimony" ] && [ ! -L "$appdir/usr/bin/antimony" ] || exit 1
    head -n 1 "$appdir/usr/bin/antimony" | grep -Eq '^#!.*(sh|bash)' || { echo "Unexpected antimony payload collision"; exit 1; }
    mv "$appdir/usr/bin/antimony" "$appdir/usr/bin/antimony-package-wrapper.sh"
  fi
  mv "$appdir/usr/bin/chrome" "$appdir/usr/bin/antimony"
  ln -s antimony "$appdir/usr/bin/chrome"
  if [ -f "$appdir/usr/bin/chrome-sandbox" ]; then chmod 0755 "$appdir/usr/bin/chrome-sandbox"; fi
  cat > "$appdir/AppRun" <<'EOF_APPRUN'
#!/bin/sh
set -eu
APPDIR="${APPDIR:-$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)}"
export APPDIR
export CHROME_WRAPPER="$APPDIR/AppRun"
export CHROME_DESKTOP=antimony.desktop
export LD_LIBRARY_PATH="$APPDIR/usr/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$APPDIR/usr/bin/antimony" "$@"
EOF_APPRUN
  chmod 0755 "$appdir/AppRun"
  python3 - "$extracted" "$appdir" "$machine" "$inner_sha" <<'PY'
import pathlib,sys,re,struct,hashlib,shutil
ext,app=map(pathlib.Path,sys.argv[1:3]); machine=int(sys.argv[3]); expected=sys.argv[4]
exe=app/"usr/bin/antimony"
with exe.open('rb') as f:
    head=f.read(20); f.seek(0); assert hashlib.file_digest(f,"sha256").hexdigest()==expected
assert head[:6]==b"\x7fELF\x02\x01" and int.from_bytes(head[18:20],"little")==machine
desktop=list((ext/"usr/share/applications").glob("*antimony*.desktop"))
assert len(desktop)==1, [str(x) for x in desktop]
lines=desktop[0].read_text().splitlines()
exe_count=0
for i,line in enumerate(lines):
    if line.startswith("Exec="):
        match=re.match(r'Exec=([^\s]+)(.*)',line)
        assert match and "antimony" in match.group(1), repr(line)
        lines[i]="Exec=antimony"+match.group(2); exe_count+=1
    elif line.startswith("TryExec="): lines[i]="TryExec=antimony"
    elif line.startswith("Icon="): lines[i]="Icon=antimony"
assert exe_count and "Icon=antimony" in lines
text="\n".join(lines)+"\n"
(app/"antimony.desktop").write_text(text)
(app/"usr/share/applications/antimony.desktop").write_text(text)
candidates=[]
for p in (app/"usr/bin").glob("product_logo*.png"):
    with p.open("rb") as f:h=f.read(24)
    if h[:8]==b"\x89PNG\r\n\x1a\n":
        w,hg=struct.unpack(">II",h[16:24])
        if w==hg and 32<=w<=1024:candidates.append((w,str(p)))
if not candidates:
    for p in (ext/"usr/share/icons").rglob("*antimony*.png"):
        if p.is_symlink():continue
        with p.open("rb") as f:h=f.read(24)
        if h[:8]==b"\x89PNG\r\n\x1a\n":
            w,hg=struct.unpack(">II",h[16:24])
            if w==hg and 32<=w<=1024:candidates.append((w,str(p)))
assert candidates,"Missing Antimony icon"
w,icon=max(candidates)
shutil.copyfile(icon,app/"antimony.png")
target=app/f"usr/share/icons/hicolor/{w}x{w}/apps/antimony.png"
target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(icon,target)
(app/".DirIcon").symlink_to("antimony.png")
print("stage=appdir-verified",exe,expected,"icon="+str(w))
PY
  health
  ARCH="$apparch" VERSION="$ver" APPIMAGE_EXTRACT_AND_RUN=1 timeout --kill-after=30s 25m nice -n 10 ionice -c2 -n5 taskset -c 0,1 "$work/appimagetool" --runtime-file "$runtime" --comp zstd "$appdir" "$result"
  local offset
  offset="$(stat -c %s "$runtime")"
  python3 - "$result" "$runtime" "$machine" "$offset" <<'PY'
import pathlib,sys
img,rt=map(pathlib.Path,sys.argv[1:3]); m=int(sys.argv[3]); n=int(sys.argv[4])
with img.open('rb') as f:
    h=f.read(n)
    # appimagetool adds metadata to reserved ELF sections; verify architecture and squashfs at exact runtime size.
    assert h[:6]==b"\x7fELF\x02\x01" and int.from_bytes(h[18:20],"little")==m
    assert h[8:11]==b"AI\x02" and f.read(4)==b"hsqs"
print("stage=appimage-runtime-and-squashfs-verified",img.name,"offset",n)
PY
  unsquashfs -s -o "$offset" "$result"
  [ "$(unsquashfs -no-progress -o "$offset" -cat "$result" usr/bin/antimony | sha256sum | awk '{print $1}')" = "$inner_sha" ] || { echo "AppImage browser payload mismatch"; exit 1; }
  cmp <(unsquashfs -no-progress -o "$offset" -cat "$result" AppRun) "$appdir/AppRun"
  [ "$(sha256sum "$deb" | awk '{print $1}')" = "$deb_sha" ] || exit 1
  health
  chmod 0755 "$result"
  mv -n "$result" "$out/$name"
  [ ! -e "$result" ] || exit 1
  python3 - "$out/$name" "$deb_sha" "$inner_sha" "$runtime" "$machine" <<'PY'
import hashlib,json,pathlib,sys
p=pathlib.Path(sys.argv[1])
def digest(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
r={"name":p.name,"bytes":p.stat().st_size,"sha256":digest(p),"deb_sha256":sys.argv[2],"browser_sha256":sys.argv[3],"runtime_sha256":digest(sys.argv[4]),"elf_machine":int(sys.argv[5]),"structural_verification":True,"browser_launch_tested":False}
receipt=p.with_name(p.name+".receipt.json")
with receipt.open("x") as f:f.write(json.dumps(r,sort_keys=True)+"\n")
print("stage=appimage-verified",json.dumps(r,sort_keys=True),flush=True)
PY
  health
  rm -rf -- "$extracted" "$appdir"
}
for pair in arm64:aarch64:183 amd64:x86_64:62; do
  IFS=: read -r arch apparch machine <<< "$pair"
  if [ "${needed[$arch]}" = 1 ]; then
    info="$(python3 -I -B "$helper" "$base" deb "$arch")"
    read -r deb_size deb_sha inner_sha <<< "$info"
    build_one "$arch" "$apparch" "$deb_size" "$deb_sha" "$inner_sha" "$machine"
  fi
done
health
echo "stage=both-appimages-verified-no-release"
