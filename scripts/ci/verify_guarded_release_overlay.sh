#!/usr/bin/env bash
# Verify only the approved overlay postimages using scratch Git metadata.
# No checkout files are rewritten, deleted, or restored.
# Usage: apply_series.sh <src dir> <pinned sha> <evidence dir> <patch>...
set -euo pipefail

src=$1; pin=$2; ev=$3; shift 3
[ "$#" -gt 0 ] || { echo "::error::no patches given"; exit 1; }
mkdir -p "$ev"
ev=$(realpath -e -- "$ev")
cd "$src"
[ "$(git rev-parse --verify HEAD)" = "$pin" ] || { echo "::error::HEAD differs from pinned checkout"; exit 1; }
objects=$(git rev-parse --path-format=absolute --git-path objects)
[ "$objects" = "$(pwd -P)/.git/objects" ] && [ -d "$objects" ] && [ ! -L "$objects" ] || {
  echo "::error::unexpected Git object directory"; exit 1;
}
scratch=$(mktemp -d /dev/shm/chromium-overlay-verify.XXXXXXXX)
pending=
cleanup() {
  if [ -n "$pending" ]; then rm -f -- "$pending/value"; rmdir -- "$pending" 2>/dev/null || true; fi
  rm -rf -- "$scratch"
}
trap cleanup EXIT
mkdir "$scratch/objects"
gi() {
  GIT_INDEX_FILE="$scratch/index" GIT_OBJECT_DIRECTORY="$scratch/objects" \
    GIT_ALTERNATE_OBJECT_DIRECTORIES="$objects" GIT_OPTIONAL_LOCKS=0 \
    git --literal-pathspecs -c core.splitIndex=false "$@"
}

gi read-tree "$pin"
n=0
for p in "$@"; do
  n=$((n + 1))
  if ! gi apply --cached --whitespace=nowarn "$p" 2>"$ev/patch-error.txt"; then
    cat "$ev/patch-error.txt" >&2
    echo "::error::patch $n/$# $(basename "$p") would not apply at $pin"
    exit 1
  fi
done
expected=$(gi write-tree)
printf 'expected tree after %s patches: %s\n' "$#" "$expected" | tee "$ev/patch-state.txt"
gi diff --no-ext-diff --name-only -z --no-renames "$pin" "$expected" -- > "$scratch/touched"
mapfile -d '' -t touched < "$scratch/touched"
[ "${#touched[@]}" -le 256 ] || { echo "::error::overlay path count exceeds review bound"; exit 1; }
printf '%s\n' "${touched[@]}" > "$ev/patch-touched-paths.txt"

blob_of() { gi ls-tree "$1" -- "$2" | awk '$2=="blob" {print $1, $3}'; }

safe_parents() {
  local value=$1 next=
  local -a pieces
  IFS=/ read -r -a pieces <<< "$value"
  for part in "${pieces[@]}"; do
    [ -n "$part" ] && [ "$part" != . ] && [ "$part" != .. ] && [ "$part" != .git ] || return 1
    if [ -n "$next" ]; then next="$next/$part"; else next="$part"; fi
    if [ "$next" = "$value" ]; then break; fi
    [ ! -L "$next" ] || return 1
    if [ -e "$next" ] && [ ! -d "$next" ]; then return 1; fi
  done
}
state() {
  local f=$1 mode sha
  safe_parents "$f" || return 1
  if [ -L "$f" ]; then
    mode=120000
    # Keep the raw link bytes, including a possible trailing newline.
    sha=$(readlink -n -- "$f" | git hash-object --stdin) || return 1
  elif [ -f "$f" ]; then
    [ "$(stat -c %s -- "$f")" -le 33554432 ] || return 1
    if [ -x "$f" ]; then mode=100755; else mode=100644; fi
    sha=$(git hash-object --no-filters -- "$f") || return 1
  elif [ -e "$f" ]; then
    return 1
  else
    return 0
  fi
  printf '%s %s' "$mode" "$sha"
}

test "$#" = 42
test "$expected" = 499a4c36f2d7f6984b7dab568d1bfc47448907a9
test "${#touched[@]}" = 132
for f in "${touched[@]}"; do
  [[ "$f" =~ ^[a-zA-Z0-9_./+-]+$ && "$f" != /* ]] || { echo "::error::unsupported overlay path"; exit 1; }
  want=$(blob_of "$expected" "$f")
  have=$(state "$f") || { echo "::error::unexpected overlay path type: $f"; exit 1; }
  if [ "$have" != "$want" ]; then
    echo "::error::overlay postimage differs: $f"
    exit 1
  fi
done
printf 'stage=guarded-overlay-verify-only tree=%s patches=42 paths=132\n' "$expected"

