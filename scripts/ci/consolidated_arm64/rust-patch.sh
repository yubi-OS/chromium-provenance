#!/usr/bin/env bash
set -euo pipefail
umask 077
test "$ACTUAL_RUNNER" = ubuntu
root=$(realpath -e -- /mnt/extended/chromium-build)
test "$root" = /srv/chromium-ci/chromium-build
src="$root/src"
rust="$src/third_party/rust-src"
test "$(realpath -e -- "$rust")" = "$rust"
test "$(findmnt -n -o SOURCE,FSTYPE,UUID -T "$rust")" = '/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd'
test "$(findmnt -n -o FSTYPE -T /dev/shm)" = tmpfs
test "$(git -C "$src" rev-parse HEAD)" = 320e043c27115e490236803d38a3bac84239eff5
test "$(git hash-object --no-filters -- "$src/DEPS")" = 28fd564cb21d0747a8b448ce59fb72045f32912d
boot=$(cat /proc/sys/kernel/random/boot_id)
health() {
  test "$(cat /proc/sys/kernel/random/boot_id)" = "$boot"
  test "$(cat /sys/fs/ext4/mmcblk0p1/errors_count)" = 0
}
health
python3 -I -B -c 'import shutil,sys; assert all(shutil.disk_usage(x).free >= 2*1024**3 for x in sys.argv[1:])' /dev/shm "$root"
printf '%s boot=%s stage=rust-native-patch-preflight\n' "$(date -u +%FT%TZ)" "$boot"
work=$(mktemp -d /dev/shm/rust-patch.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/home"
export HOME="$work/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0
base=96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9
already=937145bcebff9cafefdbad652b7463a8ed04fe1f
fork=41089d07a0a2afc16adfe28a760d94d73d7298a4
commits=(2b90db31f806d8aa5168ed6c0c9a701e6e052eb8 7aa8cbec90eec97dcc24d4fef08c31b936b111ab 2b46ff9a850e100213eb5c593355143e66350aa6 e44056b967f96d3200e184aa7903c81c894749bb)
repo="$work/rust"
git init -q --template= "$repo"
git -C "$repo" config gc.auto 0
git -C "$repo" config fetch.unpackLimit 1
git -C "$repo" config pack.threads 1
fetch() {
  timeout --kill-after=5s 180s python3 -I -B -c 'import os,resource,sys; resource.setrlimit(resource.RLIMIT_FSIZE,(134217728,134217728)); os.execvp(sys.argv[1],sys.argv[1:])' git -C "$repo" -c http.followRedirects=false fetch --depth="$1" --no-tags --recurse-submodules=no "$2" "$3"
  test "$(git -C "$repo" rev-parse --verify 'FETCH_HEAD^{commit}')" = "$3"
}
fetch 1 https://chromium.googlesource.com/external/github.com/rust-lang/rust "$base"
git -C "$repo" -c checkout.workers=1 checkout --detach "$base"
# The Chromium-pinned upstream helper would skip this already-ancestor
# commit; primary full-history compare verified the exact base and ancestor.
printf 'stage=rust-evidence-existing-ancestor base=%s ancestor=%s\n' "$base" "$already"
fetch 5 https://github.com/rust-lang/rust.git "${commits[3]}"
parent="$fork"
for commit in "${commits[@]}"; do
  test "$(git -C "$repo" rev-parse "$commit^")" = "$parent"
  parent="$commit"
  # Exact GetGitMetadataEnv from pinned Chromium build.py.
  date=$(git -C "$repo" log -1 --format=%cI HEAD)
  GIT_AUTHOR_NAME='Dummy Author' GIT_AUTHOR_EMAIL='none@none.com' GIT_COMMITTER_NAME='Dummy Committer' GIT_COMMITTER_EMAIL='none@none.com' GIT_AUTHOR_DATE="$date" GIT_COMMITTER_DATE="$date" \
    git -C "$repo" cherry-pick --keep-redundant-commits --no-gpg-sign "$commit"
  printf 'stage=rust-evidence-cherry-pick source=%s head=%s tree=%s\n' "$commit" "$(git -C "$repo" rev-parse HEAD)" "$(git -C "$repo" rev-parse 'HEAD^{tree}')"
done
test -z "$(git -C "$repo" -c core.preloadIndex=false -c index.threads=1 status --porcelain=v1 --untracked-files=no)"
git -C "$repo" ls-tree -r "$base" | awk '$1=="160000"' > "$work/base-gitlinks"
git -C "$repo" ls-tree -r HEAD | awk '$1=="160000"' > "$work/prepared-gitlinks"
cmp "$work/base-gitlinks" "$work/prepared-gitlinks"
test "$(wc -l < "$work/base-gitlinks")" = 13
printf 'stage=rust-prepared-evidence base=%s head=%s tree=%s base_committer=%s gitlinks=13\n' "$base" "$(git -C "$repo" rev-parse HEAD)" "$(git -C "$repo" rev-parse 'HEAD^{tree}')" "$(git -C "$repo" log -1 --format=%cI "$base")"
cat "$work/base-gitlinks"
prepared=41b321963cf979d564d4bb447d9a09347664659f
test "$(git -C "$repo" rev-parse HEAD)" = "$prepared"
test "$(git -C "$repo" rev-parse HEAD^{tree})" = d4617340246e3c71b77684125731f2152f4d9185
git -C "$repo" diff --name-only "$base" "$prepared" > "$work/paths"
printf '%s\n' compiler/rustc_codegen_llvm/src/back/llvm_backend.rs compiler/rustc_codegen_llvm/src/llvm/ffi.rs compiler/rustc_llvm/llvm-wrapper/PassWrapper.cpp > "$work/expected-paths"
cmp "$work/expected-paths" "$work/paths"
git -C "$repo" diff --binary "$base" "$prepared" > "$work/patch"
printf '%s\n^%s\n' "$prepared" "$base" | git -C "$repo" pack-objects --stdout --revs > "$work/patch.pack"
test "$(stat -c '%s' "$work/patch.pack")" -lt 1048576
test "$(stat -c '%s' "$work/patch")" = 3890
test "$(sha256sum "$work/patch" | cut -d' ' -f1)" = e9ef4df088f6aa7c32b20c47fe86f519d60a871bc1f3efd226ffb424202fb8ed
printf 'stage=rust-patch-payload-evidence patch_bytes=%s pack_bytes=%s patch_sha256=%s\n' "$(stat -c '%s' "$work/patch")" "$(stat -c '%s' "$work/patch.pack")" "$(sha256sum "$work/patch" | cut -d' ' -f1)"
for path in $(cat "$work/paths"); do
  echo "stage=rust-patch-preimage path=$path $(git -C "$repo" ls-tree "$base" -- "$path" | cut -f1)"
  echo "stage=rust-patch-postimage path=$path $(git -C "$repo" ls-tree "$prepared" -- "$path" | cut -f1)"
done
# Only now examine the live staged Rust tree. No broad worktree
# status/reset/checkout: compare exact child HEADs, index, and the three
# changed files before any live object writes.
live() { git -C "$rust" -c core.preloadIndex=false -c index.threads=1 -c pack.threads=1 -c core.hooksPath=/dev/null "$@"; }
test "$(live rev-parse --show-toplevel)" = "$rust"
dev=$(stat -c %d "$rust")
verify_path() {
  local p="$1"
  test "$(realpath -e -- "$p")" = "$p"
  test "$(stat -c %d "$p")" = "$dev"
  test "$(stat -c %u "$p")" = "$(id -u)"
}
verify_path "$rust/.git"
verify_path "$rust/.git/index"
verify_path "$rust/.git/HEAD"
test ! -e "$rust/.git/objects/info/alternates" && test ! -L "$rust/.git/objects/info/alternates"
if live symbolic-ref -q HEAD; then echo "::error::Expected detached Rust HEAD"; exit 1; fi
verify_path "$rust/.git/objects"
test -d "$rust/.git" && test -d "$rust/.git/objects" && test -f "$rust/.git/index"
for pending in index.lock HEAD.lock MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply sequencer; do
  test ! -e "$rust/.git/$pending" && test ! -L "$rust/.git/$pending"
done
verify_path "$rust/.gitmodules"
test "$(live hash-object --no-filters -- .gitmodules)" = bbd05e8b2de2b1f5cef037adeb9adf3ac7dc536f
verify_path "$rust/src/tpde/.gitmodules"
test "$(git -C "$rust/src/tpde" hash-object --no-filters -- .gitmodules)" = d5dc0900c97f85e69456373989cbd3613797cfa1
while read -r child pin; do
  dir="$rust/$child"
  verify_path "$dir"
  test "$(git -C "$dir" rev-parse --show-toplevel)" = "$dir"
  test "$(git -C "$dir" rev-parse HEAD)" = "$pin"
  case "$child" in
    src/tpde/deps/*)
      actual=$(git -C "$rust/src/tpde" ls-tree HEAD -- "${child#src/tpde/}" | cut -f1)
      ;;
    *)
      actual=$(live ls-tree "$base" -- "$child" | cut -f1)
      ;;
  esac
  test "$actual" = "160000 commit $pin"
  printf 'stage=rust-native-child-verified path=%s pin=%s\n' "$child" "$pin"
done <<'CHILDREN'
library/backtrace d902726a1dcdc1e1c66f73d1162181b5423c645b
src/doc/book 1500248d8f230566e4ec9f27fcbb8fe9e2898ab1
src/doc/edition-guide ab8544aeed7b792984366aa122ac19bd47ad9a2f
src/doc/embedded-book 0789b0f29e73ecb91213cac10ad0eec1b9333770
src/doc/nomicon b0bb569883a3e65ab19d4f1adf1b8dbc1629d0a6
src/doc/reference 2dafab96d919d6ab2884488e970bf95610ff83eb
src/doc/rust-by-example dcc14f912bf8790792a2df082eddc82ab2539229
src/gcc 37ea7cd851f04ee6a313c5067c9fde9328f876aa
src/llvm-project f738f3b0ed65c01edcb44a504a77edc12a82c319
src/tools/cargo 31d3246e0e8d3a80d4a90b54aa48ff180adb408b
src/tools/enzyme 2922ff278865782e3ce665876873f6d4316abe7d
src/tools/rustc-perf 208d929efe770996eb02cd3d2712623ea48b7646
src/tpde 9779acf4ada3736e779391da1e4b3369dba08024
src/tpde/deps/args cc2368ca0d8a962862c96c00fe919e1480050f51
src/tpde/deps/disarm 2d13d3f410a52daff1c5d8ef07d623332f372560
src/tpde/deps/doxygen-awesome-css 9760c30014131f4eacb8e96f15f3869c7bc5dd8c
src/tpde/deps/fadec 3994d89500985491b1a7ccc17827a22058b3de49
src/tpde/deps/spdlog 27cb4c76708608465c413f6d0e6b8d99a4d84302
CHILDREN
current=$(live rev-parse HEAD)
test "$current" = "$base" || test "$current" = "$prepared"
live diff-index --cached --quiet "$current" --
while read -r path old new; do
  verify_path "$rust/$path"
  test -f "$rust/$path"
  test "$(stat -c %a "$rust/$path")" = 644
  expected="$old"
  if [ "$current" = "$prepared" ]; then expected="$new"; fi
  test "$(live hash-object --no-filters -- "$path")" = "$expected"
  test "$(live ls-tree "$current" -- "$path" | cut -f1)" = "100644 blob $expected"
done <<'PATCHPATHS'
compiler/rustc_codegen_llvm/src/back/llvm_backend.rs 16465436e239e9341c845e35efa983581cc3902d 8bfc5d6d68284db619dccbb7f6f83145586cd1c4
compiler/rustc_codegen_llvm/src/llvm/ffi.rs 7e6c4869f0b26d351f795ef19284b7e6e63eb280 eb6fcc820a555a443d9061efa3de01fb277c42b5
compiler/rustc_llvm/llvm-wrapper/PassWrapper.cpp f891ef556db4c7014b45d09224fd903f088e75dc 113709afd223acd7be41ca7fbb5e071b646cf3d6
PATCHPATHS
if [ "$current" = "$base" ]; then
  umask 022
  live apply --check "$work/patch"
  health
  # The staged index was copied from tmpfs, so refresh only the three
  # verified preimages by explicit path, never a whole-tree refresh.
  mapfile -t touched < "$work/paths"
  test "${#touched[@]}" = 3
  live update-index -- "${touched[@]}"
  live diff-index --cached --quiet "$base" --
  live apply --index --check "$work/patch"
  health
  # The actual lab write is the 46K measured object pack, three patch
  # paths, the existing Git index, and expected HEAD update only.
  live index-pack --stdin < "$work/patch.pack"
  test "$(live rev-parse "$prepared^{tree}")" = d4617340246e3c71b77684125731f2152f4d9185
  live apply --index "$work/patch"
  test "$(live write-tree)" = d4617340246e3c71b77684125731f2152f4d9185
  live update-ref HEAD "$prepared" "$base"
fi
test "$(live rev-parse HEAD)" = "$prepared"
test "$(live rev-parse HEAD^{tree})" = d4617340246e3c71b77684125731f2152f4d9185
test "$(live hash-object --no-filters -- compiler/rustc_codegen_llvm/src/back/llvm_backend.rs)" = 8bfc5d6d68284db619dccbb7f6f83145586cd1c4
test "$(live hash-object --no-filters -- compiler/rustc_codegen_llvm/src/llvm/ffi.rs)" = eb6fcc820a555a443d9061efa3de01fb277c42b5
test "$(live hash-object --no-filters -- compiler/rustc_llvm/llvm-wrapper/PassWrapper.cpp)" = 113709afd223acd7be41ca7fbb5e071b646cf3d6
for path in $(cat "$work/paths"); do test "$(stat -c %a "$rust/$path")" = 644; done
live diff-index --cached --quiet "$prepared" --
health
printf '%s boot=%s stage=rust-native-patch-placed-and-verified head=%s tree=%s\n' "$(date -u +%FT%TZ)" "$boot" "$prepared" "$(live rev-parse HEAD^{tree})"
