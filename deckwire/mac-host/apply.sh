#!/bin/sh
# Apply deckwire's Metal PyroWave patch series (mac-host/patches/*.patch) onto a clean checkout
# of the pinned Punktfunk, as commits on a new branch.
#
#   sh mac-host/apply.sh <punktfunk-checkout> [branch]
#
# The checkout must be at the pin below with no local changes; the default branch name is
# deckwire/pyrowave-metal. If anything fails, the checkout is put back at the pin with no
# branch, so the script can simply be run again. To get such a checkout:
#   scripts/fetch-upstream.sh && git clone .upstream/punktfunk ~/src/punktfunk
# or clone https://github.com/punktfunk/punktfunk and check out the pin.
#
# POSIX sh on purpose: macOS has bash 3.2 and BSD tools. No arrays, no bashisms, git only.
set -eu

PIN=4fb92611eac04de42009196f62ead68315d12347

here=$(cd "$(dirname "$0")" && pwd)
if [ $# -lt 1 ] || [ $# -gt 2 ]; then
  echo "usage: $0 <punktfunk-checkout> [branch]" >&2
  exit 2
fi
dest=$1
branch=${2:-deckwire/pyrowave-metal}

fail() {
  echo "error: $*" >&2
  exit 1
}

git -C "$dest" rev-parse --git-dir >/dev/null 2>&1 || fail "$dest is not a git checkout"
head=$(git -C "$dest" rev-parse HEAD)
[ "$head" = "$PIN" ] || fail "$dest is at $head, not the pin $PIN
       (git -C $dest checkout --detach $PIN)"
[ -z "$(git -C "$dest" status --porcelain)" ] || fail "$dest has local changes; apply onto a clean checkout"
if git -C "$dest" rev-parse -q --verify "refs/heads/$branch" >/dev/null; then
  fail "branch $branch already exists in $dest"
fi

# The patches, in order, as the positional parameters.
set -- "$here"/patches/*.patch
[ -e "$1" ] || fail "no patches in $here/patches"
count=$#

# `git am` records a committer. Use a neutral one where none is configured.
if [ -z "$(git -C "$dest" config user.email || true)" ]; then
  GIT_COMMITTER_NAME=deckwire
  GIT_COMMITTER_EMAIL=deckwire@localhost
  export GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
fi

# From here on, any exit before `done` puts the checkout back at the pin without the branch.
done=no
restore() {
  [ "$done" = yes ] && return
  git -C "$dest" am --abort >/dev/null 2>&1 || true
  git -C "$dest" checkout -q --detach "$PIN" >/dev/null 2>&1 || true
  git -C "$dest" branch -q -D "$branch" >/dev/null 2>&1 || true
  echo "error: the series did not apply; $dest is back at the pin with no $branch branch" >&2
}
trap restore EXIT
trap 'exit 1' HUP INT TERM

git -C "$dest" checkout -q -b "$branch"
git -C "$dest" am --quiet --whitespace=nowarn "$@" || exit 1
done=yes

echo "applied $count patches onto $(git -C "$dest" rev-parse --short "$PIN") as branch $branch in $dest:"
git -C "$dest" log --oneline "$PIN..HEAD"
