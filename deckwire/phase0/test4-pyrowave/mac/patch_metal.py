#!/usr/bin/env python3
"""Copy upstream PyroWave metal/ to a build directory and apply deckwire's RDO-saving clamp
(mac-host series patch 2), a guard.

Usage: patch_metal.py SRC_METAL_DIR DST_DIR [--unpatched] [--ci-relax-gpu-family]

The clamp is the one the Mac host ships: mac-host series patch 2 (file
deckwire/mac-host/patches/0002-*), which carries it as pyrowave-metal-sys local patch 0001, the
Metal twin of Punktfunk's Vulkan-side pyrowave-sys patch 0002. In the generated MSL of
analyze_rate_control, inside shaders/pyrowave_msl.h (the only shader copy the library
compiles), it inserts the same three comment lines and
    saving = min(saving, 65535u);
right after
    uint saving = shared_rate_cost[gl_SubgroupInvocationID - 1u] - shared_rate_cost[gl_SubgroupInvocationID];
The result is byte-identical to mac-host patch 2 applied to the same file.

It is a GUARD, not a fix: at the pinned commit (a32b05e) the saving never exceeds 65535, so the
clamp never changes a value (deckwire/mac-host/README.md, "Patch 2 is a guard, not a fix"). It
keeps the Metal and Vulkan rate control identical should upstream change. --unpatched builds
stock upstream for comparison; both builds should produce frames within budget.

--ci-relax-gpu-family is for the hosted CI runner ONLY (a macOS VM whose paravirtual GPU reports
the Mac2 family but not Apple7): in metal/pyrowave_common.mm it lets device_is_supported() also
accept a Mac2-family device. The library's own checks that every compute pipeline really runs
32-wide SIMD groups (what the Apple7 requirement stands for) stay in place. Never use it for
the Phase 0 measurement on the real Mac, which is Apple7 or newer and needs no relaxing.

The source tree is never modified. Fails loudly if an anchor is missing or not unique.
Prints the variant name, which build.sh compiles into the bench and records in its output.
"""
import os
import shutil
import sys

ANCHOR = ("uint saving = shared_rate_cost[gl_SubgroupInvocationID - 1u] - "
          "shared_rate_cost[gl_SubgroupInvocationID];")
CLAMP = "saving = min(saving, 65535u);"
# Exactly the lines mac-host series patch 2 inserts (deckwire/mac-host/patches/0002-*).
COMMENT = [
    "// DECKWIRE PATCH 0001: RDOperation packs saving into 16 bits; clamp the bucket",
    "// accounting to match, as pyrowave-sys patch 0002 does. A guard: at this commit",
    "// the rate cost never rises with quant, so a saving stays far under 65535.",
]
PATCHED = "patched: RDO saving clamp guard (mac-host series patch 2)"
UNPATCHED = "UNPATCHED upstream a32b05e"
FAMILY_ANCHOR = "if (![mtl supportsFamily:MTLGPUFamilyApple7])"
FAMILY_RELAXED = ("if (![mtl supportsFamily:MTLGPUFamilyApple7] && "
                  "![mtl supportsFamily:MTLGPUFamilyMac2]) // DECKWIRE CI ONLY: Mac2 VM")
CI_SUFFIX = " + CI ONLY: GPU family check relaxed to accept Mac2 (hosted VM)"


def replace_once(path, old, new):
    with open(path) as f:
        text = f.read()
    if text.count(old) != 1:
        sys.exit("error: expected %r exactly once in %s, found it %d times" % (old, path, text.count(old)))
    with open(path, "w") as f:
        f.write(text.replace(old, new))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    unpatched = "--unpatched" in sys.argv[1:]
    relax = "--ci-relax-gpu-family" in sys.argv[1:]
    unknown = [a for a in sys.argv[1:] if a.startswith("--") and a not in ("--unpatched", "--ci-relax-gpu-family")]
    if unknown:
        sys.exit("error: unknown option %s" % unknown[0])
    if len(args) != 2:
        sys.exit(__doc__.split("\n\n")[1])
    src, dst = args
    msl_rel = os.path.join("shaders", "pyrowave_msl.h")
    if not os.path.isfile(os.path.join(src, msl_rel)):
        sys.exit("error: %s not found" % os.path.join(src, msl_rel))
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    msl = os.path.join(dst, msl_rel)
    suffix = ""
    if relax:
        replace_once(os.path.join(dst, "pyrowave_common.mm"), FAMILY_ANCHOR, FAMILY_RELAXED)
        suffix = CI_SUFFIX
    if unpatched:
        print(UNPATCHED + suffix)
        return
    with open(msl) as f:
        lines = f.read().split("\n")
    hits = [i for i, line in enumerate(lines) if line.strip() == ANCHOR]
    if len(hits) != 1:
        sys.exit("error: expected the anchor line exactly once in %s, found it %d times. "
                 "Upstream changed: re-check deckwire/mac-host/patches/0002 before building." % (msl, len(hits)))
    if any(line.strip() == CLAMP for line in lines):
        sys.exit("error: %s already contains the clamp; is the source tree already patched?" % msl)
    i = hits[0]
    indent = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
    lines[i + 1:i + 1] = [indent + c for c in COMMENT] + [indent + CLAMP]
    with open(msl, "w") as f:
        f.write("\n".join(lines))
    print(PATCHED + suffix)


if __name__ == "__main__":
    main()
