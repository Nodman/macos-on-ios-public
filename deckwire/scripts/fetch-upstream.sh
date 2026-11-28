#!/usr/bin/env bash
# Clone every pinned upstream from upstream.lock into deckwire/.upstream/<name> at the pinned commit.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
dest="$here/.upstream"
mkdir -p "$dest"
grep -v '^\s*#' "$here/upstream.lock" | while read -r name url commit _; do
  [ -n "${name:-}" ] || continue
  dir="$dest/$name"
  if [ ! -d "$dir/.git" ]; then
    git init -q "$dir"
    git -C "$dir" remote add origin "$url"
  fi
  if [ "$(git -C "$dir" rev-parse -q --verify HEAD 2>/dev/null || true)" != "$commit" ]; then
    git -C "$dir" fetch -q --depth 1 origin "$commit"
    git -C "$dir" checkout -q --detach FETCH_HEAD
  fi
  echo "$name @ $(git -C "$dir" rev-parse --short HEAD)"
done
