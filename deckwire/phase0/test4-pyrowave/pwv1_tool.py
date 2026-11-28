#!/usr/bin/env python3
"""PWV1 / y4m helper for the PyroWave round trip (deckwire Phase 0, test 4). No dependencies.

Subcommands
  budget   --mbps 150 --fps 90                 bytes per frame for a bitrate (rounded down to 4)
  inspect  FILE.pwv1 [--budget N] [--deep]      parse a PWV1 file and check its structure
  psnr     REF.y4m TEST.y4m                     per-plane PSNR of TEST against REF
  snapshot FILE.y4m --frame N -o out.png        one frame as a PNG (BT.709 full range -> sRGB)
  compare  --source SRC.y4m --metal DIR --bin DIR
           decode every Metal-encoded file listed in DIR/manifest.json with upstream
           pyrowave-decode, make a Vulkan reference encode of SRC at the same budget with
           upstream pyrowave-encode, decode that too, and compare quality. Linux/Deck only.

Every subcommand takes --json PATH to also write machine-readable results.

The PWV1 container and the bitstream are defined in upstream bitstream/bitstream.md
(PyroWave, MIT, commit a32b05e). `inspect --deep` walks every 32x32 block and checks that
the block's own size field matches the size implied by its code words, quantizer bits,
magnitude planes and sign bits, which catches most packing and packetizing bugs without a
GPU decoder.
"""

import argparse
import json
import math
import os
import struct
import subprocess
import sys
import time
import zlib

try:  # optional, only for speed
    import numpy as _np
except Exception:  # pragma: no cover
    _np = None

DECOMPOSITION_LEVELS = 5
ALIGNMENT = 1 << DECOMPOSITION_LEVELS
MINIMUM_IMAGE_SIZE = 4 << DECOMPOSITION_LEVELS
PWV1_MAGIC = 0x31565750  # "PWV1" little endian
PWV1_HEADER_SIZE = 24


def budget_bytes(mbps, fps):
    """Per-frame byte budget for a bitrate, rounded down to a multiple of 4 (the encoder
    rounds down to whole u32 words anyway)."""
    return int(mbps * 1e6 / 8.0 / fps) & ~3


def popcount(v):
    return bin(v).count("1")


# --------------------------------------------------------------------------
# Block layout (mirrors BlockLayout::init in upstream metal/pyrowave_bitstream.cpp)


def align(v, a):
    return (v + a - 1) & ~(a - 1)


def block_count_32x32(width, height, chroma_420):
    aw = max(align(width, ALIGNMENT), MINIMUM_IMAGE_SIZE)
    ah = max(align(height, ALIGNMENT), MINIMUM_IMAGE_SIZE)
    count = 0
    for level in range(DECOMPOSITION_LEVELS - 1, -1, -1):
        for component in range(3):
            if level == 0 and component != 0 and chroma_420:
                continue
            first_band = 0 if level == DECOMPOSITION_LEVELS - 1 else 1
            for _band in range(first_band, 4):
                lw = max(1, (aw // 2) >> level)
                lh = max(1, (ah // 2) >> level)
                count += ((lw + 31) // 32) * ((lh + 31) // 32)
    return count


# --------------------------------------------------------------------------
# PWV1 parsing


def parse_seq_header(b, off=0):
    a, c = struct.unpack_from("<II", b, off)
    return {
        "width": (a & 0x3FFF) + 1,
        "height": ((a >> 14) & 0x3FFF) + 1,
        "sequence": (a >> 28) & 7,
        "extended": a >> 31,
        "total_blocks": c & 0xFFFFFF,
        "code": (c >> 24) & 3,
        "chroma_resolution": (c >> 26) & 1,  # 0 = 4:2:0, 1 = 4:4:4
        "color_primaries": (c >> 27) & 1,
        "transfer_function": (c >> 28) & 1,
        "ycbcr_transform": (c >> 29) & 1,
        "ycbcr_range": (c >> 30) & 1,       # 0 = full, 1 = limited
        "chroma_siting": (c >> 31) & 1,
    }


def read_pwv1(path):
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < PWV1_HEADER_SIZE:
        raise ValueError("file is shorter than the 24-byte PWV1 header")
    magic, = struct.unpack_from("<I", data, 0)
    if magic != PWV1_MAGIC:
        raise ValueError("bad magic 0x%08x (expected 'PWV1')" % magic)
    hdr = parse_seq_header(data, 4)
    fr_num, fr_den, bit_depth, version = struct.unpack_from("<IIBB", data, 12)
    hdr.update({"frame_rate_num": fr_num, "frame_rate_den": fr_den,
                "reference_bit_depth": bit_depth, "header_version": version})
    frames = []
    off = PWV1_HEADER_SIZE
    while off < len(data):
        if off + 4 > len(data):
            raise ValueError("truncated frame size field at byte %d" % off)
        size, = struct.unpack_from("<I", data, off)
        off += 4
        if off + size > len(data):
            raise ValueError("frame %d claims %d bytes but only %d remain"
                             % (len(frames), size, len(data) - off))
        frames.append(data[off:off + size])
        off += size
    return hdr, frames


def block_implied_size(buf, off, ballot):
    """Bytes a coded 32x32 block needs, from its contents (see bitstream.md)."""
    n = popcount(ballot)
    cw_off = off + 8
    qs_off = cw_off + 2 * n
    p = qs_off + n
    nonzero = 0
    for i in range(n):
        cw, = struct.unpack_from("<H", buf, cw_off + 2 * i)
        q = buf[qs_off + i] & 0xF
        for s in range(8):
            planes = ((cw >> (2 * s)) & 3) + q
            if planes:
                acc = 0
                for k in range(planes):
                    acc |= buf[p + k]
                nonzero += popcount(acc)
                p += planes
    p += (nonzero + 7) // 8
    return p - off


def inspect_frame(buf, block_count, deep):
    """Returns (info, errors) for one PWV1 frame payload."""
    errors = []
    info = {"bytes": len(buf), "blocks": 0, "seq": None, "total_blocks": None}
    off = 0
    seen = set()
    while off + 8 <= len(buf):
        w0, w1 = struct.unpack_from("<HH", buf, off)
        extended = w1 >> 15
        if extended:
            sh = parse_seq_header(buf, off)
            if info["seq"] is not None and sh["sequence"] != info["seq"]:
                errors.append("sequence header %d differs from block sequence %d"
                              % (sh["sequence"], info["seq"]))
            info["seq"] = sh["sequence"]
            info["total_blocks"] = sh["total_blocks"]
            info["width"] = sh["width"]
            info["height"] = sh["height"]
            info["chroma_resolution"] = sh["chroma_resolution"]
            info["ycbcr_range"] = sh["ycbcr_range"]
            if sh["code"] != 0:
                errors.append("unknown extended code %d" % sh["code"])
            off += 8
            continue
        ballot = w0
        payload_words = w1 & 0xFFF
        seq = (w1 >> 12) & 7
        w2, = struct.unpack_from("<I", buf, off + 4)
        block_index = w2 >> 8
        size = payload_words * 4
        if payload_words < 2:
            errors.append("block at byte %d has payload_words %d < 2" % (off, payload_words))
            break
        if off + size > len(buf):
            errors.append("block at byte %d overruns the frame (%d > %d)" % (off, off + size, len(buf)))
            break
        if info["seq"] is None:
            info["seq"] = seq
        elif seq != info["seq"]:
            errors.append("block %d has sequence %d, frame has %d" % (block_index, seq, info["seq"]))
        if block_index >= block_count:
            errors.append("block_index %d out of range (< %d)" % (block_index, block_count))
        if block_index in seen:
            errors.append("duplicate block_index %d" % block_index)
        seen.add(block_index)
        if ballot == 0:
            errors.append("block %d has an empty ballot (should not be transmitted)" % block_index)
        if deep and ballot:
            need = block_implied_size(buf, off, ballot)
            if not (size - 4 < need <= size):
                errors.append("block %d: size field says %d bytes, contents need %d"
                              % (block_index, size, need))
        info["blocks"] += 1
        off += size
    if off != len(buf):
        errors.append("%d trailing bytes not consumed" % (len(buf) - off))
    if info["total_blocks"] is None:
        errors.append("no start-of-frame sequence header")
    elif info["total_blocks"] != info["blocks"]:
        errors.append("sequence header says %d blocks, frame has %d" % (info["total_blocks"], info["blocks"]))
    return info, errors


def cmd_inspect(args):
    hdr, frames = read_pwv1(args.file)
    chroma_420 = hdr["chroma_resolution"] == 0
    bc = block_count_32x32(hdr["width"], hdr["height"], chroma_420)
    print("PWV1 %s: %dx%d %s, %s range, %d/%d fps, bit depth %d, header v%d, %d frames, "
          "%d possible 32x32 blocks"
          % (args.file, hdr["width"], hdr["height"], "4:2:0" if chroma_420 else "4:4:4",
             "full" if hdr["ycbcr_range"] == 0 else "limited", hdr["frame_rate_num"],
             hdr["frame_rate_den"], hdr["reference_bit_depth"], hdr["header_version"],
             len(frames), bc))
    errors = []
    if hdr["header_version"] != 1:
        errors.append("header_version is %d, must be 1" % hdr["header_version"])
    sizes = []
    prev_seq = None
    per_frame = []
    for i, fb in enumerate(frames):
        info, errs = inspect_frame(fb, bc, args.deep)
        for e in errs:
            errors.append("frame %d: %s" % (i, e))
        if info.get("width") not in (None, hdr["width"]) or info.get("height") not in (None, hdr["height"]):
            errors.append("frame %d: dimensions differ from the file header" % i)
        if prev_seq is not None and info["seq"] is not None and info["seq"] != (prev_seq + 1) % 8:
            errors.append("frame %d: sequence %d does not follow %d" % (i, info["seq"], prev_seq))
        prev_seq = info["seq"]
        if args.budget and len(fb) > args.budget:
            errors.append("frame %d: %d bytes exceeds the budget of %d" % (i, len(fb), args.budget))
        sizes.append(len(fb))
        per_frame.append(info)
    if not frames:
        errors.append("no frames")
    summary = {
        "file": args.file, "header": hdr, "frames": len(frames),
        "bytes_min": min(sizes) if sizes else 0, "bytes_max": max(sizes) if sizes else 0,
        "bytes_mean": (sum(sizes) / len(sizes)) if sizes else 0,
        "blocks_mean": (sum(f["blocks"] for f in per_frame) / len(per_frame)) if per_frame else 0,
        "budget": args.budget, "deep": args.deep, "errors": errors,
        "ok": not errors,
    }
    print("frame bytes min/mean/max: %d / %.0f / %d%s; coded blocks per frame (mean): %.0f of %d"
          % (summary["bytes_min"], summary["bytes_mean"], summary["bytes_max"],
             (" (budget %d)" % args.budget) if args.budget else "", summary["blocks_mean"], bc))
    for e in errors[:30]:
        print("ERROR " + e)
    if len(errors) > 30:
        print("... %d more errors" % (len(errors) - 30))
    print("RESULT %s%s" % ("OK" if not errors else "FAIL", " (deep block check)" if args.deep else ""))
    write_json(args.json, summary)
    return 0 if not errors else 1


# --------------------------------------------------------------------------
# y4m


class Y4M(object):
    def __init__(self, path):
        self.f = open(path, "rb")
        line = self.f.readline()
        if not line.startswith(b"YUV4MPEG2 "):
            raise ValueError("%s is not a y4m file" % path)
        self.params = line.decode("ascii", "replace").strip().split()[1:]
        self.width = self.height = 0
        self.chroma = "420"
        self.full_range = False
        self.fps = (0, 0)
        for p in self.params:
            if p[0] == "W":
                self.width = int(p[1:])
            elif p[0] == "H":
                self.height = int(p[1:])
            elif p[0] == "F":
                a, _, b = p[1:].partition(":")
                self.fps = (int(a), int(b or 1))
            elif p[0] == "C":
                self.chroma = p[1:]
            elif p == "XCOLORRANGE=FULL":
                self.full_range = True
        high_depth = self.chroma.startswith("420p") and self.chroma[4:5].isdigit()  # 420p10 etc.; 420paldv is 8-bit
        if not self.chroma.startswith("420") or high_depth:
            raise ValueError("%s: only 8-bit 4:2:0 y4m is supported (got C%s)" % (path, self.chroma))
        self.ysize = self.width * self.height
        self.csize = (self.width // 2) * (self.height // 2)

    def frames(self):
        while True:
            line = self.f.readline()
            if not line:
                return
            if not line.startswith(b"FRAME"):
                raise ValueError("bad frame marker %r" % line[:16])
            y = self.f.read(self.ysize)
            cb = self.f.read(self.csize)
            cr = self.f.read(self.csize)
            if len(cr) != self.csize:
                raise ValueError("truncated frame")
            yield y, cb, cr

    def close(self):
        self.f.close()


def sse(a, b):
    if _np is not None:
        d = _np.frombuffer(a, dtype=_np.uint8).astype(_np.int32) - _np.frombuffer(b, dtype=_np.uint8)
        return int((d * d).sum())
    return sum((x - y) * (x - y) for x, y in zip(a, b))


def psnr_from_mse(mse):
    return 99.0 if mse <= 0 else 10.0 * math.log10(255.0 * 255.0 / mse)


def compute_psnr(ref_path, test_path, max_frames=0):
    ref = Y4M(ref_path)
    test = Y4M(test_path)
    if (ref.width, ref.height) != (test.width, test.height):
        raise ValueError("size mismatch: %dx%d vs %dx%d" % (ref.width, ref.height, test.width, test.height))
    frames = []
    tot = [0, 0, 0]
    n = 0
    for (ry, rcb, rcr), (ty, tcb, tcr) in zip(ref.frames(), test.frames()):
        e = (sse(ry, ty), sse(rcb, tcb), sse(rcr, tcr))
        p = [psnr_from_mse(e[0] / float(ref.ysize)),
             psnr_from_mse(e[1] / float(ref.csize)),
             psnr_from_mse(e[2] / float(ref.csize))]
        frames.append({"y": p[0], "cb": p[1], "cr": p[2], "w": (6 * p[0] + p[1] + p[2]) / 8.0})
        for i in range(3):
            tot[i] += e[i]
        n += 1
        if max_frames and n >= max_frames:
            break
    ref.close()
    test.close()
    if not n:
        raise ValueError("no frames to compare")
    res = {
        "frames": n,
        "mean_y": sum(f["y"] for f in frames) / n,
        "mean_cb": sum(f["cb"] for f in frames) / n,
        "mean_cr": sum(f["cr"] for f in frames) / n,
        "mean_weighted": sum(f["w"] for f in frames) / n,
        "min_y": min(f["y"] for f in frames),
        "min_y_frame": min(range(n), key=lambda i: frames[i]["y"]),
        "global_y": psnr_from_mse(tot[0] / float(ref.ysize * n)),
        "per_frame": frames,
    }
    return res


def cmd_psnr(args):
    r = compute_psnr(args.ref, args.test, args.frames)
    print("PSNR over %d frames: Y %.2f dB, Cb %.2f dB, Cr %.2f dB, weighted (6:1:1) %.2f dB; "
          "worst Y %.2f dB (frame %d)"
          % (r["frames"], r["mean_y"], r["mean_cb"], r["mean_cr"], r["mean_weighted"],
             r["min_y"], r["min_y_frame"]))
    write_json(args.json, r)
    return 0


# --------------------------------------------------------------------------
# PNG snapshot


def write_png(path, width, height, rgb_rows):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(r) for r in rgb_rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 6)))
        f.write(chunk(b"IEND", b""))


def cmd_snapshot(args):
    y4m = Y4M(args.file)
    w, h = y4m.width, y4m.height
    for i, (yp, cb, cr) in enumerate(y4m.frames()):
        if i == args.frame:
            break
    else:
        raise SystemExit("error: %s has fewer than %d frames" % (args.file, args.frame + 1))
    full = y4m.full_range
    rows = []
    cw = w // 2

    def c8(v):
        return 0 if v < 0 else (255 if v > 255 else int(v + 0.5))
    for j in range(h):
        row = bytearray(3 * w)
        crow = (j // 2) * cw
        for x in range(w):
            yy = yp[j * w + x]
            u = cb[crow + x // 2] - 128
            v = cr[crow + x // 2] - 128
            if not full:
                yy = (yy - 16) * 255.0 / 219.0
                u = u * 255.0 / 224.0
                v = v * 255.0 / 224.0
            row[3 * x] = c8(yy + 1.5748 * v)
            row[3 * x + 1] = c8(yy - 0.1873 * u - 0.4681 * v)
            row[3 * x + 2] = c8(yy + 1.8556 * u)
        rows.append(row)
    write_png(args.output, w, h, rows)
    print("wrote %s (frame %d of %s)" % (args.output, args.frame, args.file))
    return 0


# --------------------------------------------------------------------------
# compare (runs upstream Vulkan tools; Linux / Steam Deck)


def run(cmd, log):
    t0 = time.time()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = p.stdout.decode("utf-8", "replace")
    with open(log, "w") as f:
        f.write("$ %s\n%s\nexit code %d, %.1f s\n" % (" ".join(cmd), out, p.returncode, time.time() - t0))
    return p.returncode, out


def y4m_frame_count(path):
    n = 0
    y = Y4M(path)
    try:
        for _ in y.frames():
            n += 1
    except ValueError:
        pass
    y.close()
    return n


def decoded_frame_count(path):
    """Frames in a decoder's output, 0 if it is missing or not a y4m (a decoder that crashed
    can leave an empty or partial file). A crash is a result to record, not a reason to stop."""
    if not os.path.exists(path):
        return 0
    try:
        return y4m_frame_count(path)
    except (SystemExit, ValueError, OSError) as e:
        print("note: %s is unreadable (%s); counted as 0 frames" % (path, e))
        return 0


def cmd_compare(args):
    manifest_path = os.path.join(args.metal, "manifest.json")
    with open(manifest_path) as f:
        manifest = json.load(f)
    enc = os.path.join(args.bin, "pyrowave-encode")
    dec = os.path.join(args.bin, "pyrowave-decode")
    for tool in (enc, dec):
        if not os.access(tool, os.X_OK):
            raise SystemExit("error: %s not found or not executable (run deck/build_pyrowave.sh)" % tool)
    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    src_frames = y4m_frame_count(args.source)
    results = []
    print("source %s: %d frames; manifest lists %d Metal encodes" % (args.source, src_frames, len(manifest["encodes"])))
    for entry in manifest["encodes"]:
        mbps = entry["mbps"]
        budget = entry["budget_bytes"]
        tag = "%gmbps" % mbps
        metal_file = os.path.join(args.metal, entry["file"])
        r = {"mbps": mbps, "budget_bytes": budget, "metal_file": metal_file}
        print("\n== %s Mbit/s at %s fps: budget %d bytes/frame ==" % (mbps, manifest.get("fps"), budget))

        # Metal stream: structure, decode, quality
        ns = argparse.Namespace(file=metal_file, budget=budget, deep=True, json=None)
        r["metal_inspect_ok"] = cmd_inspect(ns) == 0
        metal_dec = os.path.join(out_dir, "metal_%s_decoded.y4m" % tag)
        rc, _ = run([dec, metal_file, metal_dec], os.path.join(out_dir, "metal_%s_decode.log" % tag))
        r["metal_decode_rc"] = rc
        r["metal_decoded_frames"] = decoded_frame_count(metal_dec)
        if rc == 0 and r["metal_decoded_frames"]:
            r["metal_psnr"] = compute_psnr(args.source, metal_dec)
            r["metal_psnr"].pop("per_frame")

        # Vulkan reference encode of the same frames at the same budget
        n_frames = entry.get("frames") or src_frames
        src = args.source
        if n_frames < src_frames:
            src = os.path.join(out_dir, "source_first_%d.y4m" % n_frames)
            truncate_y4m(args.source, src, n_frames)
        vk_file = os.path.join(out_dir, "vulkan_%s.pwv1" % tag)
        rc, _ = run([enc, src, vk_file, str(budget)], os.path.join(out_dir, "vulkan_%s_encode.log" % tag))
        r["vulkan_encode_rc"] = rc
        if rc == 0:
            # Informational: a Vulkan reference frame over budget does not fail the Metal stream
            # (the Mac side carries the RDO-saving clamp guard, mac-host series patch 2).
            ns = argparse.Namespace(file=vk_file, budget=budget, deep=False, json=None)
            print("Vulkan reference stream:")
            r["vulkan_inspect_ok"] = cmd_inspect(ns) == 0
        vk_dec = os.path.join(out_dir, "vulkan_%s_decoded.y4m" % tag)
        rc, _ = run([dec, vk_file, vk_dec], os.path.join(out_dir, "vulkan_%s_decode.log" % tag))
        r["vulkan_decode_rc"] = rc
        if rc == 0 and decoded_frame_count(vk_dec):
            r["vulkan_psnr"] = compute_psnr(src, vk_dec)
            r["vulkan_psnr"].pop("per_frame")

        # Verdict
        reasons = []
        if not r["metal_inspect_ok"]:
            reasons.append("Metal stream failed the structure check")
        if r["metal_decode_rc"] != 0:
            reasons.append("upstream decoder exited with %d on the Metal stream" % r["metal_decode_rc"])
        if r["metal_decoded_frames"] != n_frames:
            reasons.append("decoded %d frames, expected %d" % (r["metal_decoded_frames"], n_frames))
        mp, vp = r.get("metal_psnr"), r.get("vulkan_psnr")
        if mp and vp:
            r["delta_weighted_db"] = mp["mean_weighted"] - vp["mean_weighted"]
            r["delta_min_y_db"] = mp["min_y"] - vp["min_y"]
            if r["delta_weighted_db"] < -args.margin:
                reasons.append("mean weighted PSNR %.2f dB below the Vulkan reference" % -r["delta_weighted_db"])
            if r["delta_min_y_db"] < -2 * args.margin:
                reasons.append("worst-frame Y PSNR %.2f dB below the Vulkan reference" % -r["delta_min_y_db"])
        else:
            reasons.append("no PSNR for %s" % ("Metal" if not mp else "the Vulkan reference"))
        r["pass"] = not reasons
        r["reasons"] = reasons
        results.append(r)

    print("\n%-8s %-10s %-9s %-14s %-14s %-8s %s" % ("Mbit/s", "budget B", "decode", "Metal Y/W dB",
                                                   "Vulkan Y/W dB", "delta W", "verdict"))
    for r in results:
        mp, vp = r.get("metal_psnr"), r.get("vulkan_psnr")
        print("%-8g %-10d %-9s %-14s %-14s %-8s %s" % (
            r["mbps"], r["budget_bytes"], "ok" if r["metal_decode_rc"] == 0 else "FAILED",
            ("%.2f/%.2f" % (mp["mean_y"], mp["mean_weighted"])) if mp else "-",
            ("%.2f/%.2f" % (vp["mean_y"], vp["mean_weighted"])) if vp else "-",
            ("%+.2f" % r["delta_weighted_db"]) if "delta_weighted_db" in r else "-",
            "PASS" if r["pass"] else "FAIL: " + "; ".join(r["reasons"])))
    print("\nNext: look at the PNG snapshots (pwv1_tool.py snapshot ...) before calling this a pass.")
    summary = {"source": args.source, "manifest": manifest, "margin_db": args.margin, "results": results,
               "pass": all(r["pass"] for r in results)}
    write_json(args.json or os.path.join(out_dir, "compare.json"), summary)
    return 0 if summary["pass"] else 1


def truncate_y4m(src, dst, n):
    y = Y4M(src)
    with open(src, "rb") as f:
        header = f.readline()
    with open(dst, "wb") as out:
        out.write(header)
        for i, (a, b, c) in enumerate(y.frames()):
            if i >= n:
                break
            out.write(b"FRAME\n")
            out.write(a)
            out.write(b)
            out.write(c)
    y.close()


def write_json(path, obj):
    if path:
        with open(path, "w") as f:
            json.dump(obj, f, indent=2, sort_keys=True)
        print("wrote %s" % path)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("budget", help="bytes per frame for a bitrate")
    p.add_argument("--mbps", type=float, required=True)
    p.add_argument("--fps", type=float, required=True)

    p = sub.add_parser("inspect", help="check a PWV1 file")
    p.add_argument("file")
    p.add_argument("--budget", type=int, default=0, help="flag frames larger than this many bytes")
    p.add_argument("--deep", action="store_true", help="check every block's internal size")
    p.add_argument("--json")

    p = sub.add_parser("psnr", help="PSNR of TEST against REF (8-bit 4:2:0 y4m)")
    p.add_argument("ref")
    p.add_argument("test")
    p.add_argument("--frames", type=int, default=0, help="stop after this many frames")
    p.add_argument("--json")

    p = sub.add_parser("snapshot", help="write one y4m frame as PNG")
    p.add_argument("file")
    p.add_argument("--frame", type=int, default=0)
    p.add_argument("-o", "--output", required=True)

    p = sub.add_parser("compare", help="Deck: decode Metal streams, make Vulkan references, compare")
    p.add_argument("--source", required=True, help="the y4m the Mac encoded")
    p.add_argument("--metal", required=True, help="directory with manifest.json and the .pwv1 files from the Mac")
    p.add_argument("--bin", required=True, help="directory with upstream pyrowave-encode and pyrowave-decode")
    p.add_argument("--out", default="compare-out", help="output directory (default: compare-out)")
    p.add_argument("--margin", type=float, default=0.5,
                   help="allowed weighted-PSNR shortfall against the Vulkan reference, dB (default 0.5)")
    p.add_argument("--json")

    args = ap.parse_args()
    if args.cmd == "budget":
        b = budget_bytes(args.mbps, args.fps)
        print("%g Mbit/s at %g fps = %d bytes per frame" % (args.mbps, args.fps, b))
        return 0
    if args.cmd == "inspect":
        return cmd_inspect(args)
    if args.cmd == "psnr":
        return cmd_psnr(args)
    if args.cmd == "snapshot":
        return cmd_snapshot(args)
    if args.cmd == "compare":
        return cmd_compare(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, IOError, OSError) as e:
        sys.stderr.write("error: %s\n" % e)
        sys.exit(1)
