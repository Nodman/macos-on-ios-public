#!/bin/sh
# CI ONLY. Never part of the patch series, never in a build for a real Mac.
#
# Hosted macOS runners are VMs whose Metal device ("Apple Paravirtual device") reports the Mac2
# GPU family but not Apple7, so upstream PyroWave's device_is_supported() refuses it before any
# shader is compiled. Upstream gates on Apple7 because it guarantees 32-wide SIMD groups; the
# runner's compute pipelines report threadExecutionWidth 32. This lets a Mac2 device through
# the family gate so the encoder can be exercised there. The exact checks stay in place:
# pyrowave_device_create() and pyrowave_encoder_create() still refuse any pipeline whose
# threadExecutionWidth is not 32.
#
#   sh relax-gpu-family.sh <path to pyrowave_common.mm>
set -eu
f=$1
grep -q '\[mtl supportsFamily:MTLGPUFamilyApple7\]' "$f" || {
    echo "relax-gpu-family.sh: no Apple7 family gate in $f; upstream changed, revisit this script" >&2
    exit 1
}
sed 's/if (!\[mtl supportsFamily:MTLGPUFamilyApple7\])/if (![mtl supportsFamily:MTLGPUFamilyApple7] \&\& ![mtl supportsFamily:MTLGPUFamilyMac2]) \/\/ deckwire CI only: paravirtual GPU/' \
    "$f" >"$f.relaxed"
mv "$f.relaxed" "$f"
grep -q 'deckwire CI only: paravirtual GPU' "$f" || {
    echo "relax-gpu-family.sh: the substitution did not apply to $f" >&2
    exit 1
}
echo "relax-gpu-family.sh: $f now also accepts a Mac2-family device (CI only)" >&2
