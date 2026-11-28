#!/usr/bin/env bash
# Apply deckwire's Metal PyroWave patch series (mac-host/patches/*.patch) onto a clean checkout
# of the pinned Punktfunk, as commits on a new branch.
#
#   mac-host/apply.sh <punktfunk-checkout> [branch]
#
# The checkout must be at the pin below with no local changes; the default branch name is
# deckwire/pyrowave-metal. To get such a checkout:
#   scripts/fetch-upstream.sh && git clone deckwire/.upstream/punktfunk ~/src/punktfunk
# or clone https://github.com/punktfunk/punktfunk and check out the pin.
set -euo pipefail

PIN=4fb92611eac04de42009196f62ead68315d12347

here="$(cd "$(dirname "$0")" && pwd)"
dest="${1:?usage: $0 <punktfunk-checkout> [branch]}"
branch="${2:-deckwire/pyrowave-metal}"

if ! git -C "$dest" rev-parse --git-dir >/dev/null 2>&1; then
  echo "error: $dest is not a git checkout" >&2
  exit 1
fi
head="$(git -C "$dest" rev-parse HEAD)"
if [ "$head" != "$PIN" ]; then
  echo "error: $dest is at $head, not the pin $PIN" >&2
  echo "       (git -C $dest checkout --detach $PIN)" >&2
  exit 1
fi
if [ -n "$(git -C "$dest" status --porcelain)" ]; then
  echo "error: $dest has local changes; apply onto a clean checkout" >&2
  exit 1
fi
if git -C "$dest" rev-parse -q --verify "refs/heads/$branch" >/dev/null; then
  echo "error: branch $branch already exists in $dest" >&2
  exit 1
fi

shopt -s nullglob
patches=("$here"/patches/*.patch)
if [ "${#patches[@]}" -eq 0 ]; then
  echo "error: no patches in $here/patches" >&2
  exit 1
fi

git -C "$dest" checkout -q -b "$branch"

# `git am` records a committer. Fall back to a neutral identity where none is configured.
identity=()
if [ -z "$(git -C "$dest" config user.email || true)" ]; then
  identity=(-c user.name=deckwire -c user.email=deckwire@localhost)
fi

if ! git -C "$dest" "${identity[@]}" am --quiet --whitespace=nowarn "${patches[@]}"; then
  git -C "$dest" am --abort || true
  git -C "$dest" checkout -q --detach "$PIN"
  git -C "$dest" branch -q -D "$branch"
  echo "error: the series did not apply; $dest is back at the pin" >&2
  exit 1
fi

echo "applied ${#patches[@]} patches onto ${PIN:0:7} as branch $branch in $dest:"
git -C "$dest" log --oneline "$PIN..HEAD"
