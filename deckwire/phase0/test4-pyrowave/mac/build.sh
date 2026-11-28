#!/bin/bash
# Builds pw_metal_bench on the Mac with clang++ from the Xcode Command Line Tools.
# NOT RUN BY ITS AUTHOR (written without a Mac). Expect first-run fixes.
#
# Compiles the upstream PyroWave Metal sources (MIT, Copyright (c) 2026 Hans-Kristian
# Arntzen) straight from the pinned read-only checkout; nothing is copied or modified.
#
#   ./build.sh                       # uses ../../../.upstream/pyrowave
#   PYROWAVE_DIR=/path/to/pyrowave ./build.sh
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
PYROWAVE_DIR="${PYROWAVE_DIR:-$here/../../../.upstream/pyrowave}"
PW="$PYROWAVE_DIR/metal"

if [[ "$(uname -s)" != "Darwin" ]]; then
	echo "error: this builds a macOS tool; run it on the Mac" >&2
	exit 1
fi
if ! xcrun --find clang++ >/dev/null 2>&1; then
	echo "error: clang++ not found. Install the Xcode Command Line Tools: xcode-select --install" >&2
	exit 1
fi
if [[ ! -f "$PW/pyrowave_metal.h" ]]; then
	echo "error: $PW/pyrowave_metal.h not found." >&2
	echo "Run deckwire/scripts/fetch-upstream.sh first, or set PYROWAVE_DIR." >&2
	exit 1
fi
if [[ -d "$PYROWAVE_DIR/.git" ]]; then
	echo "PyroWave checkout: $(git -C "$PYROWAVE_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown) (expected a32b05e)"
fi

set -x
xcrun clang++ -std=c++17 -O2 -g -fobjc-arc -Wall -Wextra \
	-I"$PW" \
	"$here/pw_metal_bench.mm" \
	"$PW/pyrowave_common.mm" "$PW/pyrowave_decoder.mm" "$PW/pyrowave_encoder.mm" \
	"$PW/pyrowave_bitstream.cpp" \
	-framework Foundation -framework Metal -framework IOSurface -framework CoreVideo \
	-framework CoreGraphics \
	-o "$here/pw_metal_bench"
set +x
echo "built $here/pw_metal_bench"
