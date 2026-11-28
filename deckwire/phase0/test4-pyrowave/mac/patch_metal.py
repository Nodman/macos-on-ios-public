#!/usr/bin/env python3
"""Copy upstream PyroWave metal/ to a build directory and apply deckwire's RDO-saving clamp.

Usage: patch_metal.py SRC_METAL_DIR DST_DIR [--unpatched]

The clamp is the one the Mac host ships (deckwire/mac-host/patches/0002, which carries it as
pyrowave-metal-sys local patch 0001): in the generated MSL of analyze_rate_control, inside
shaders/pyrowave_msl.h (the only shader copy the library compiles), insert
    saving = min(saving, 65535u);
right after
    uint saving = shared_rate_cost[gl_SubgroupInvocationID - 1u] - shared_rate_cost[gl_SubgroupInvocationID];
Without it the rate control can overshoot the per-frame byte budget, and the block packer,
which has no bounds check, can then write past the GPU bitstream buffer.

The source tree is never modified. Fails loudly if the anchor is missing or not unique.
Prints the variant name, which build.sh compiles into the bench and records in its output.
"""
import os
import shutil
import sys

ANCHOR = ("uint saving = shared_rate_cost[gl_SubgroupInvocationID - 1u] - "
          "shared_rate_cost[gl_SubgroupInvocationID];")
CLAMP = "saving = min(saving, 65535u);"
COMMENT = [
    "// DECKWIRE PATCH 0001: RDOperation packs saving into 16 bits; clamp the bucket",
    "// accounting to match, else resolve over-credits applied ops and the packed",
    "// bitstream can overshoot the rate target past the buffer's slack.",
]
PATCHED = "patched: RDO saving clamp (mac-host patch 0002)"
UNPATCHED = "UNPATCHED upstream a32b05e"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    unpatched = "--unpatched" in sys.argv[1:]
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
    if unpatched:
        print(UNPATCHED)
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
    print(PATCHED)


if __name__ == "__main__":
    main()
