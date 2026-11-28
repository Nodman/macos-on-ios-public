#!/bin/bash
# Builds the upstream PyroWave Vulkan command-line tools (pyrowave-encode, pyrowave-decode,
# pyrowave-bench) at the pinned commit, for the Steam Deck or any x86-64 Linux.
#
# Tested by its author in an Ubuntu 24.04 container (x86-64): this exact sequence built all
# three tools. Not yet run on a Steam Deck.
#
# SteamOS has no compiler and a read-only root, so on the Deck run this inside a distrobox
# (SteamOS 3.5+ ships distrobox and podman). See phase0/README.md, test 4, for the steps.
#
# Usage: build_pyrowave.sh [WORKDIR]      default WORKDIR: ~/deckwire-phase0/pyrowave-build
#   PYROWAVE_SRC=/path/to/pyrowave       clone from a local checkout instead of GitHub
#
# Result: WORKDIR/build/pyrowave-{encode,decode,bench}. They only link libc/libstdc++ and
# load Vulkan at run time.
set -euo pipefail

COMMIT=a32b05e03d70826b19d4d11ff74fe166ed74371b
URL=https://github.com/Themaister/pyrowave
WORK="${1:-$HOME/deckwire-phase0/pyrowave-build}"
here="$(cd "$(dirname "$0")" && pwd)"
local_src="${PYROWAVE_SRC:-$here/../../../.upstream/pyrowave}"

for tool in git cmake ninja c++ python3; do
	if ! command -v "$tool" >/dev/null 2>&1; then
		echo "error: '$tool' not found." >&2
		echo "In an Ubuntu distrobox: sudo apt-get install -y build-essential cmake ninja-build git python3" >&2
		exit 1
	fi
done

mkdir -p "$(dirname "$WORK")"
if [[ ! -d "$WORK/.git" ]]; then
	if [[ -d "$local_src/.git" ]]; then
		echo "Cloning from local checkout $local_src"
		git clone -q "$local_src" "$WORK"
	else
		echo "Cloning $URL"
		git clone -q "$URL" "$WORK"
	fi
fi
cd "$WORK"
if ! git cat-file -e "$COMMIT^{commit}" 2>/dev/null; then
	git fetch -q "$URL" "$COMMIT"
fi
git -c advice.detachedHead=false checkout -q "$COMMIT"
echo "PyroWave at $(git rev-parse --short HEAD)"

# Granite at the commit upstream pins (checkout_granite.sh), then the extra submodules the
# PYROWAVE_DEVEL build needs (the CLI tools are only built in that mode).
bash ./checkout_granite.sh
for m in spirv-cross shaderc glslang spirv-tools spirv-headers rapidjson stb/stb astc-encoder \
         fossilize meshoptimizer muFFT fsr2 sdl3 pyroenc; do
	if ! git -C Granite submodule update --init --depth 1 "third_party/$m" >/dev/null 2>&1; then
		echo "shallow fetch of $m failed, trying a full fetch"
		git -C Granite submodule update --init "third_party/$m"
	fi
done

# SDL is only linked in, never used by these tools: build it without X11/Wayland so no
# desktop development packages are needed.
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DPYROWAVE_DEVEL=ON \
	-DSDL_X11=OFF -DSDL_WAYLAND=OFF -DSDL_UNIX_CONSOLE_BUILD=ON
ninja -C build pyrowave-encode pyrowave-decode pyrowave-bench

echo
echo "Built:"
ls -l build/pyrowave-encode build/pyrowave-decode build/pyrowave-bench
echo
echo "Bin directory for pwv1_tool.py compare --bin: $WORK/build"
