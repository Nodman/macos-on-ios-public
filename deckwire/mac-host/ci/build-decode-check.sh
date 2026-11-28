#!/bin/sh
# Build decode_check from upstream PyroWave's metal/ directory at the pin (the full port,
# decoder included) into <out dir>/decode_check. macOS with Xcode or its Command Line Tools.
#
#   sh build-decode-check.sh <pyrowave checkout at the pin> <out dir> [--relax-gpu-family]
#
# --relax-gpu-family applies relax-gpu-family.sh to the copy first (CI on a paravirtual GPU only).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=$1/metal
out=$2
relax=${3:-}
[ -f "$src/pyrowave_decoder.mm" ] || { echo "build-decode-check.sh: no metal/ port in $1" >&2; exit 1; }
mkdir -p "$out/metal"
cp "$src"/*.mm "$src"/*.cpp "$src"/*.hpp "$src"/*.h "$out/metal/"
mkdir -p "$out/metal/shaders"
cp "$src/shaders/pyrowave_msl.h" "$out/metal/shaders/"
[ "$relax" = --relax-gpu-family ] && sh "$here/relax-gpu-family.sh" "$out/metal/pyrowave_common.mm"
set -x
clang++ -std=c++14 -O2 -DNDEBUG -fobjc-arc -x objective-c++ -I "$out/metal" \
    "$out/metal/pyrowave_common.mm" "$out/metal/pyrowave_decoder.mm" "$out/metal/pyrowave_encoder.mm" \
    "$here/decode_check.mm" \
    -x c++ "$out/metal/pyrowave_bitstream.cpp" \
    -framework Metal -framework IOSurface -framework Foundation -framework CoreGraphics \
    -o "$out/decode_check"
