#!/bin/bash
# Builds pw_metal_bench on the Mac with clang++ from the Xcode Command Line Tools.
# NOT RUN BY ITS AUTHOR (written without a Mac). Expect first-run fixes.
#
# Copies upstream PyroWave metal/ (MIT, Copyright (c) 2026 Hans-Kristian Arntzen) from the
# pinned read-only checkout into build/, applies the RDO-saving clamp that the Mac host ships
# (deckwire/mac-host/patches/0002) with patch_metal.py, and compiles from that copy with
# upstream's bench hook (-DPYROWAVE_METAL_BENCH_HOOKS) for per-frame GPU time.
#
#   ./build.sh                  patched encoder  -> ./pw_metal_bench
#   UNPATCHED=1 ./build.sh      stock upstream    -> ./pw_metal_bench_unpatched
#   PYROWAVE_DIR=/path/to/pyrowave ./build.sh
# The variant is printed by the bench and recorded in its manifest.json / summary.json.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
PYROWAVE_DIR="${PYROWAVE_DIR:-$here/../../../.upstream/pyrowave}"
src="$PYROWAVE_DIR/metal"

if [[ "$(uname -s)" != "Darwin" ]]; then
	echo "error: this builds a macOS tool; run it on the Mac" >&2
	exit 1
fi
if ! xcrun --find clang++ >/dev/null 2>&1; then
	echo "error: clang++ not found. Install the Xcode Command Line Tools: xcode-select --install" >&2
	exit 1
fi
if [[ ! -f "$src/pyrowave_metal.h" ]]; then
	echo "error: $src/pyrowave_metal.h not found." >&2
	echo "Run deckwire/scripts/fetch-upstream.sh first, or set PYROWAVE_DIR." >&2
	exit 1
fi
if [[ -d "$PYROWAVE_DIR/.git" ]]; then
	echo "PyroWave checkout: $(git -C "$PYROWAVE_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown) (expected a32b05e)"
fi

if [[ "${UNPATCHED:-0}" == "1" ]]; then
	pw="$here/build/pyrowave-metal-unpatched"
	out="$here/pw_metal_bench_unpatched"
	variant="$(python3 "$here/patch_metal.py" "$src" "$pw" --unpatched)"
else
	pw="$here/build/pyrowave-metal-patched"
	out="$here/pw_metal_bench"
	variant="$(python3 "$here/patch_metal.py" "$src" "$pw")"
fi
echo "encoder variant: $variant"

set -x
xcrun clang++ -std=c++17 -O2 -g -fobjc-arc -Wall -Wextra \
	-DPYROWAVE_METAL_BENCH_HOOKS "-DPW_BENCH_ENCODER_VARIANT=\"$variant\"" \
	-I"$pw" \
	"$here/pw_metal_bench.mm" \
	"$pw/pyrowave_common.mm" "$pw/pyrowave_decoder.mm" "$pw/pyrowave_encoder.mm" \
	"$pw/pyrowave_bitstream.cpp" \
	-framework Foundation -framework Metal -framework IOSurface -framework CoreVideo \
	-framework CoreGraphics \
	-o "$out"
set +x
echo "built $out ($variant)"
