#!/usr/bin/env bash
# Bring the Chromium working tree to exactly "pin + patch series", strictly and
# with minimal file churn.
#
# Usage: apply_series.sh <src dir> <pinned sha> <evidence dir> <patch>...
#        (patches in application order)
#
# 1. Apply every patch, in order, into a scratch index seeded from the pinned
#    commit (`git apply --cached`), so patch N sees the result of patches 1..N-1.
#    Any patch that fails stops the run and is named. (Passing the whole series
#    to one `git apply --check` call does not chain: a later patch that touches
#    a file an earlier patch changed is checked against the unpatched file and
#    fails, which the old workflow then misread as "already applied".)
# 2. The scratch index yields the expected tree T. For every path the series
#    touches, compare the working tree with T and rewrite only the paths that
#    differ (0 rewrites = already applied, no mtime churn, no ninja rebuild).
# 3. Tracked files outside the series that differ from the pin are reset to the
#    pin (with a warning listing them).
# 4. Verify the working tree now matches T on every touched path.
#
# Exit 1 on any failure; never ignores a failed apply.
set -euo pipefail

src=$1; pin=$2; ev=$3; shift 3
[ "$#" -gt 0 ] || { echo "::error::no patches given"; exit 1; }
mkdir -p "$ev"
cd "$src"

tmp_index=$(mktemp)
trap 'rm -f "$tmp_index" "$tmp_index.lock"' EXIT
gi() { GIT_INDEX_FILE="$tmp_index" git "$@"; }

gi read-tree "$pin"
n=0
for p in "$@"; do
  n=$((n + 1))
  if ! gi apply --cached --whitespace=nowarn "$p" 2>"$ev/patch-error.txt"; then
    cat "$ev/patch-error.txt" >&2
    echo "::error::patch $n/$# $(basename "$p") does not apply on top of the previous patches at $pin"
    exit 1
  fi
done
rm -f "$ev/patch-error.txt"
expected=$(gi write-tree)
echo "expected tree after $# patches: $expected" | tee "$ev/patch-state.txt"

# Paths the series adds, modifies or deletes.
mapfile -t touched < <(git -c core.quotepath=off diff --name-only --no-renames "$pin" "$expected")
printf '%s\n' "${touched[@]}" > "$ev/patch-touched-paths.txt"

blob_of() {  # blob_of <tree> <path> -> "<mode> <sha>" or empty
  git ls-tree "$1" -- "$2" | awk '{print $1, $3}'
}
work_sha() {  # work_sha <path> -> blob sha of the working-tree file, or empty
  if [ -L "$1" ]; then printf '%s' "$(readlink "$1")" | git hash-object --stdin
  elif [ -f "$1" ]; then git hash-object --no-filters -- "$1"
  fi
}
work_mode() {
  if [ -L "$1" ]; then echo 120000
  elif [ -x "$1" ]; then echo 100755
  else echo 100644
  fi
}
mismatched() {  # prints touched paths whose working-tree state differs from the expected tree
  local f want have
  for f in "${touched[@]}"; do
    want=$(blob_of "$expected" "$f")
    if [ -z "$want" ]; then
      { [ -e "$f" ] || [ -L "$f" ]; } && echo "$f"
    else
      have="$(work_mode "$f") $(work_sha "$f")"
      [ "$have" = "$want" ] || echo "$f"
    fi
  done
}

mapfile -t todo < <(mismatched)
foreign=()
for f in "${todo[@]}"; do
  pinned=$(blob_of "$pin" "$f")
  have=""
  { [ -e "$f" ] || [ -L "$f" ]; } && have="$(work_mode "$f") $(work_sha "$f")"
  # Neither the pinned nor the patched content: a local edit about to be overwritten.
  [ "$have" = "$pinned" ] || foreign+=("$f")
done

for f in "${todo[@]}"; do
  want=$(blob_of "$expected" "$f")
  rm -f -- "$f"
  [ -n "$want" ] || continue
  mode=${want% *}; sha=${want#* }
  mkdir -p -- "$(dirname -- "$f")"
  if [ "$mode" = 120000 ]; then
    ln -s -- "$(git cat-file blob "$sha")" "$f"
  else
    git cat-file blob "$sha" > "$f"
    [ "$mode" = 100755 ] && chmod 0755 "$f" || chmod 0644 "$f"
  fi
done

# Tracked files the series does not touch must match the pin.
mapfile -t stray < <(comm -23 <(git -c core.quotepath=off diff --name-only "$pin" | sort) <(printf '%s\n' "${touched[@]}" | sort))
if [ "${#stray[@]}" -gt 0 ]; then
  echo "::warning::resetting ${#stray[@]} tracked file(s) outside the series to $pin: ${stray[*]:0:20}"
  git checkout -q "$pin" -- "${stray[@]}"
fi

mapfile -t left < <(mismatched)
if [ "${#left[@]}" -gt 0 ]; then
  echo "::error::working tree still differs from the expected tree: ${left[*]:0:20}"
  exit 1
fi

{
  echo "patches: $#"
  echo "paths touched by the series: ${#touched[@]}"
  echo "paths rewritten this run: ${#todo[@]}"
  [ "${#todo[@]}" -eq 0 ] && echo "state: series already applied (no files written)"
  [ "${#foreign[@]}" -gt 0 ] && echo "overwrote local edits: ${foreign[*]}"
  echo "tracked files reset outside the series: ${#stray[@]}"
} | tee -a "$ev/patch-state.txt"
if [ "${#foreign[@]}" -gt 0 ]; then
  echo "::warning::overwrote ${#foreign[@]} locally edited file(s) with the patched content: ${foreign[*]:0:20}"
fi
