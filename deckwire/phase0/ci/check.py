#!/usr/bin/env python3
"""Assertions on the Phase 0 tools' output, for the hosted-runner workflow
(.github/workflows/deckwire-mac-tools.yml). Python 3.9 (the Mac's /usr/bin/python3), stdlib only.

Each subcommand reads a tool's JSON (or text) output, prints what it found and exits 1 with
the reason if the output is wrong. These check that the TOOLS work. Numbers measured on a
hosted VM (refresh rates, capture rates, encoder timings) are printed with a "VM, not
representative" label and are never Phase 0 results.

  check.py probe-list FILE [--virtual-id ID --virtual-mode WxH --virtual-hz HZ] [--no-virtual-id ID]
  check.py probe-vsync FILE [--display ID]
  check.py probe-capture FILE --display ID
  check.py gc FILE
  check.py nettest FILE
  check.py bench DIR [--min-psnr-y DB] [--expect-frames N]
  check.py lid DIR --applied|--no-apply
  check.py compare FILE
"""

import argparse
import glob
import json
import math
import os
import sys

VM = "(VM, not representative)"


def fail(msg):
    print("CHECK FAILED: " + msg)
    sys.exit(1)


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001 - any read or parse error is a failed check
        fail("cannot read %s: %s" % (path, e))


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# --------------------------------------------------------------------------- display_probe

DISPLAY_KEYS = {"id": int, "name": str, "builtin": bool, "main": bool, "active": bool, "asleep": bool,
                "mirrors_display": int, "vendor": str, "model": str, "punktfunk_virtual": bool, "kind": str}


def displays_of(d):
    ds = d.get("displays")
    if not isinstance(ds, list) or not ds:
        fail("no 'displays' list, or it is empty")
    for x in ds:
        for k, t in DISPLAY_KEYS.items():
            if not isinstance(x.get(k), t):
                fail("display %s: key %r missing or not %s" % (x.get("id"), k, t.__name__))
        for k in ("mode_points", "mode_pixels"):
            if not isinstance(x.get(k), str) or "x" not in x[k]:
                fail("display %s: %s missing" % (x["id"], k))
        if not finite(x.get("nominal_hz")):
            fail("display %s: nominal_hz missing" % x["id"])
        if not isinstance(x.get("rates_at_current_size"), list):
            fail("display %s: rates_at_current_size missing" % x["id"])
    return ds


def cmd_probe_list(a):
    d = load(a.file)
    for k in ("tool", "os", "date"):
        if k not in d:
            fail("top-level key %r missing" % k)
    ds = displays_of(d)
    for x in ds:
        print("display %d: %s | %s | %s px | nominal %.2f Hz | NSScreen max fps %s | rates %s %s" % (
            x["id"], x["name"], x["kind"], x["mode_pixels"], x["nominal_hz"], x.get("max_fps"),
            x["rates_at_current_size"], VM))
    if not any(x["main"] for x in ds):
        fail("no display is marked main")
    if a.virtual_id is not None:
        v = [x for x in ds if x["id"] == a.virtual_id]
        if not v:
            fail("virtual display %d not listed" % a.virtual_id)
        v = v[0]
        if not v["punktfunk_virtual"] or v["kind"] != "Punktfunk virtual display":
            fail("display %d not detected as the Punktfunk virtual display (vendor %s model %s)"
                 % (a.virtual_id, v["vendor"], v["model"]))
        if v["builtin"]:
            fail("virtual display reported as built-in")
        if a.virtual_mode and v["mode_pixels"] != a.virtual_mode:
            fail("virtual display mode %s, expected %s" % (v["mode_pixels"], a.virtual_mode))
        if a.virtual_hz and abs(v["nominal_hz"] - a.virtual_hz) > 0.5:
            fail("virtual display nominal %.2f Hz, expected %.2f" % (v["nominal_hz"], a.virtual_hz))
        print("OK: virtual display %d detected as Punktfunk virtual display, %s at %.2f Hz nominal"
              % (a.virtual_id, v["mode_pixels"], v["nominal_hz"]))
    if a.no_virtual_id is not None and any(x["id"] == a.no_virtual_id for x in ds):
        fail("display %d still listed after the helper exited" % a.no_virtual_id)
    if a.no_virtual_id is None and a.virtual_id is None and any(x["punktfunk_virtual"] for x in ds):
        fail("a Punktfunk virtual display is listed but none should exist")
    print("OK: %d display(s), JSON shape as documented" % len(ds))


def stat_ok(s, what):
    if not isinstance(s, dict) or "error" in s:
        fail("%s: %s" % (what, (s or {}).get("error", "missing")))
    for k in ("count", "mean_hz", "interval_median_ms", "interval_p99_ms", "intervals_over_1_5x_median"):
        if k not in s:
            fail("%s: key %r missing" % (what, k))
    if not finite(s["mean_hz"]) or s["mean_hz"] <= 0:
        fail("%s: mean_hz %r is not a positive finite rate" % (what, s["mean_hz"]))


def cmd_probe_vsync(a):
    d = load(a.file)
    displays_of(d)
    vs = d.get("vsync")
    if not isinstance(vs, list) or not vs:
        fail("no 'vsync' results")
    for r in vs:
        if a.display is not None and r.get("id") != a.display:
            continue
        stat_ok(r.get("cadisplaylink"), "display %s CADisplayLink" % r.get("id"))
        stat_ok(r.get("cvdisplaylink"), "display %s CVDisplayLink" % r.get("id"))
        ca, cv = r["cadisplaylink"], r["cvdisplaylink"]
        print("display %s: CADisplayLink %.2f Hz (%d callbacks, median %.3f ms, %d late; asked %s Hz, link frame "
              "%s ms); CVDisplayLink %.2f Hz (nominal %s, actual %s) %s" % (
                  r["id"], ca["mean_hz"], ca["count"], ca["interval_median_ms"],
                  ca["intervals_over_1_5x_median"], ca.get("requested_hz"), ca.get("link_frame_duration_median_ms"),
                  cv["mean_hz"], cv.get("cv_nominal_hz"), cv.get("cv_actual_hz"), VM))
        if a.expect_hz and a.display is not None:
            # What the probe must get right: the link's own rate and the vsync grid of its
            # timestamps. The callback rate (mean_hz) can be lower when the process is not woken
            # for every vsync (seen on the VM for a non-main display); it is printed above.
            link_hz = ca.get("link_hz") or 0
            grid_hz = 1000.0 / ca["interval_p1_ms"] if ca.get("interval_p1_ms") else 0
            if abs(link_hz - a.expect_hz) > a.tolerance or abs(grid_hz - a.expect_hz) > a.tolerance:
                fail("display %s: link rate %.2f Hz, timestamp grid %.2f Hz, on a display running at %.0f Hz"
                     % (r["id"], link_hz, grid_hz, a.expect_hz))
            print("display %s: link rate %.2f Hz and timestamp grid %.2f Hz match the display; callbacks %.2f Hz%s"
                  % (r["id"], link_hz, grid_hz, ca["mean_hz"],
                     " (BELOW the link rate)" if ca.get("callbacks_below_link_rate") else ""))
    if a.display is not None and not any(r.get("id") == a.display for r in vs):
        fail("no vsync result for display %d" % a.display)
    print("OK: vsync measured")


def cmd_probe_capture(a):
    d = load(a.file)
    caps = d.get("capture")
    if not isinstance(caps, list) or not caps:
        fail("no 'capture' results")
    r = [c for c in caps if c.get("id") == a.display]
    if not r:
        fail("no capture result for display %d" % a.display)
    r = r[0]
    if "error" in r and "complete_fps" not in r:
        fail("capture of display %d failed: %s" % (a.display, r["error"]))
    if "stream_error" in r:
        fail("capture stream stopped with an error: %s" % r["stream_error"])
    fps = r.get("complete_fps")
    if not finite(fps) or fps <= 0:
        fail("no complete frames captured (status counts %s)" % r.get("status_counts"))
    print("display %d: %.1f complete frames/s at %s over %.2f s, status counts %s %s" % (
        a.display, fps, r.get("capture_size"), r.get("window_seconds") or 0, r.get("status_counts"), VM))
    if a.max_fps and fps > a.max_fps:
        fail("%.1f complete frames/s is more than the display's %.0f Hz can deliver: the count is wrong"
             % (fps, a.max_fps))
    print("OK: ScreenCaptureKit delivered complete frames")


# --------------------------------------------------------------------------- gc_list

def cmd_gc(a):
    d = load(a.file)
    for k, t in (("controllers", list), ("mice", list), ("keyboard_present", bool), ("events", list),
                 ("listen_seconds", (int, float))):
        if not isinstance(d.get(k), t):
            fail("key %r missing or wrong type" % k)
    print("controllers %d, mice %d, keyboard %s, events %s" % (
        len(d["controllers"]), len(d["mice"]), d["keyboard_present"], d["events"]))
    if d["controllers"]:
        fail("a hosted runner has no game controller, yet %d were listed" % len(d["controllers"]))
    print("OK: zero controllers, reported cleanly")


# --------------------------------------------------------------------------- nettest

def cmd_nettest(a):
    d = load(a.file)
    res = d.get("results")
    if not isinstance(d.get("meta"), dict) or not isinstance(res, list):
        fail("meta/results missing")
    tcp = [r for r in res if r.get("proto") == "tcp"]
    udp = [r for r in res if r.get("proto") == "udp"]
    if len(tcp) != 2 or len({r["dir"] for r in tcp}) != 2:
        fail("expected one TCP test per direction, got %d" % len(tcp))
    if len(udp) != 16:
        fail("expected 16 UDP tests (4 rates x 2 patterns x 2 directions), got %d" % len(udp))
    for r in tcp:
        print("TCP %s: %.0f Mbit/s (loopback %s)" % (r["dir"], r["mbps"], VM))
        if not finite(r.get("mbps")) or r["mbps"] < 500:
            fail("TCP %s over loopback only %.0f Mbit/s" % (r["dir"], r.get("mbps") or 0))
    for r in udp:
        for k in ("sent", "received", "lost", "loss_pct", "jitter_ms", "mbps", "send_errors"):
            if k not in r:
                fail("UDP test %s: key %r missing" % (r.get("test"), k))
        print("UDP %s %-6s %5.0f Mbit/s target: got %.1f, loss %.3f %%, send errors %d, jitter %.3f ms" % (
            r["dir"], r["pattern"], r["target_mbps"], r["mbps"], r["loss_pct"], r["send_errors"], r["jitter_ms"]))
        if r["received"] <= 0:
            fail("UDP test %s received nothing" % r["test"])
        if r["target_mbps"] <= 150 and r["loss_pct"] > 1.0:
            fail("UDP %s %s at %g Mbit/s lost %.2f %% over loopback" % (
                r["dir"], r["pattern"], r["target_mbps"], r["loss_pct"]))
    print("OK: all 18 tests ran over loopback on macOS")


# --------------------------------------------------------------------------- pw_metal_bench

def cmd_bench(a):
    man = load(os.path.join(a.dir, "manifest.json"))
    summ = load(os.path.join(a.dir, "summary.json"))
    print("encoder variant: %s; device: %s; os: %s; GPU busy before: %s %%" % (
        man.get("encoder_variant"), man.get("device"), man.get("os"), man.get("gpu_busy_before_pct")))
    encs = man.get("encodes")
    if not encs:
        fail("manifest lists no encodes")
    for e in encs:
        p = e["metal_selfcheck_psnr"]
        path = os.path.join(a.dir, e["file"])
        print("%5g Mbit/s budget %7d B: %d frames, largest %d B, %d over budget; self-decode PSNR "
              "Y %.2f (worst %.2f) Cb %.2f Cr %.2f dB" % (
                  e["mbps"], e["budget_bytes"], e["frames"], e["max_frame_bytes"], e["over_budget_frames"],
                  p["y"], p["min_y"], p["cb"], p["cr"]))
        if not os.path.isfile(path):
            fail("%s missing" % path)
        if a.expect_frames and e["frames"] != a.expect_frames:
            fail("%s: %d frames, expected %d" % (e["file"], e["frames"], a.expect_frames))
        if e["over_budget_frames"]:
            fail("%s: %d frames over budget" % (e["file"], e["over_budget_frames"]))
        if e["max_frame_bytes"] > e["budget_bytes"] or e["max_frame_bytes"] <= 8:
            fail("%s: largest frame %d B vs budget %d" % (e["file"], e["max_frame_bytes"], e["budget_bytes"]))
        if a.min_psnr_y and (p["y"] < a.min_psnr_y or p["min_y"] < a.min_psnr_y - 3):
            fail("%s: self-decode PSNR Y %.2f (worst %.2f) below %.1f dB" % (e["file"], p["y"], p["min_y"],
                                                                             a.min_psnr_y))
    # More bits must never give a worse picture: a decode or rate-control fault shows up here
    # before any absolute threshold would catch it.
    by_rate = sorted(encs, key=lambda e: e["mbps"])
    for lo, hi in zip(by_rate, by_rate[1:]):
        if hi["metal_selfcheck_psnr"]["y"] + 0.05 < lo["metal_selfcheck_psnr"]["y"]:
            fail("self-decode PSNR Y falls from %.2f dB at %g Mbit/s to %.2f dB at %g Mbit/s" % (
                lo["metal_selfcheck_psnr"]["y"], lo["mbps"], hi["metal_selfcheck_psnr"]["y"], hi["mbps"]))
    runs = summ.get("runs", [])
    for r in runs:
        t, g = r["total_ms"], r["gpu_ms"]
        print("%5g Mbit/s %-5s total ms med %.3f p99 %.3f max %.3f | GPU ms med %.3f | %d over budget "
              "| %.1f s wall  [M1 VM, paravirtual GPU, not representative]" % (
                  r["mbps"], r["mode"], t["median"], t["p99"], t["max"], g["median"] if g["n"] else -1,
                  r["overshoot_frames"], r["wall_s"]))
        if r["overshoot_frames"]:
            fail("%g Mbit/s %s: %d frames over budget" % (r["mbps"], r["mode"], r["overshoot_frames"]))
        if t["n"] <= 0:
            fail("%g Mbit/s %s: no timed frames" % (r["mbps"], r["mode"]))
    if summ.get("pass_report"):
        print("per-pass report: %d lines" % len(summ["pass_report"]))
    print("OK: %d encodes, %d timed runs" % (len(encs), len(runs)))


def block_payload(buf, off, ballot):
    """(bytes the block's contents need, number of sign bits) - the walk of bitstream.md that
    pwv1_tool.block_implied_size does, also returning the sign-bit count."""
    import struct
    from pwv1_tool import popcount
    n = popcount(ballot)
    qs_off = off + 8 + 2 * n
    p = qs_off + n
    signs = 0
    for i in range(n):
        cw, = struct.unpack_from("<H", buf, off + 8 + 2 * i)
        q = buf[qs_off + i] & 0xF
        for s in range(8):
            planes = ((cw >> (2 * s)) & 3) + q
            if planes:
                acc = 0
                for k in range(planes):
                    acc |= buf[p + k]
                signs += popcount(acc)
                p += planes
    return p + (signs + 7) // 8 - off, signs


def frame_blocks(buf):
    """One PWV1 frame as {block_index: canonical block bytes}, sequence header dropped.

    Two encodes of the same picture by the Metal encoder differ in bits no decoder reads: the
    unused high bits of a block's last sign byte (sign bits are packed from bit 0) and the
    padding after it up to the 4-byte boundary carry whatever was in the GPU buffer before
    (seen on the hosted VM: same binary, same input, two runs). Those bits are cleared here,
    so a difference that remains is a difference in what the decoder sees."""
    import struct
    out, off = {}, 0
    while off + 8 <= len(buf):
        ballot, w1 = struct.unpack_from("<HH", buf, off)
        if w1 >> 15:
            off += 8
            continue
        size = (w1 & 0xFFF) * 4
        w2, = struct.unpack_from("<I", buf, off + 4)
        need, signs = block_payload(buf, off, ballot)
        blk = bytearray(buf[off:off + min(need, size)])
        if signs % 8 and blk:
            blk[-1] &= (1 << (signs % 8)) - 1
        out[w2 >> 8] = bytes(blk)
        off += max(size, 8)
    return out


def cmd_same_blocks(a):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "test4-pyrowave"))
    from pwv1_tool import read_pwv1  # noqa: E402 - the run book's own reader
    _, fa = read_pwv1(a.a)
    _, fb = read_pwv1(a.b)
    if len(fa) != len(fb):
        fail("%d frames vs %d" % (len(fa), len(fb)))
    same_bytes = sum(1 for x, y in zip(fa, fb) if x == y)
    diff_blocks = total = 0
    for x, y in zip(fa, fb):
        bx, by = frame_blocks(x), frame_blocks(y)
        total += len(bx)
        diff_blocks += len(set(bx) ^ set(by)) + sum(1 for k in set(bx) & set(by) if bx[k] != by[k])
    print("%s vs %s: %d frames, %d byte-identical; %d of %d coded blocks differ" % (
        os.path.basename(a.a), os.path.basename(a.b), len(fa), same_bytes, diff_blocks, total))
    if diff_blocks:
        fail("the two streams code different blocks")
    print("OK: same coded blocks in every frame (undefined padding bits aside)")


# --------------------------------------------------------------------------- lid script

def cmd_lid(a):
    runs = sorted(glob.glob(os.path.join(a.dir, "*")))
    runs = [r for r in runs if os.path.isdir(r)]
    if not runs:
        fail("no result folder in %s" % a.dir)
    d = runs[-1]
    print("result folder: %s" % d)
    need = ["pmset_before.txt", "RESTORE_COMMANDS.txt", "samples.csv", "summary.txt", "run.log",
            "displays_start.txt", "displays_end.txt", "pmset_log_window.txt"]
    if a.applied:
        need.append("pmset_after.txt")
    for n in need:
        if not os.path.isfile(os.path.join(d, n)):
            fail("%s missing" % n)
    summary = open(os.path.join(d, "summary.txt")).read()
    log = open(os.path.join(d, "run.log")).read()
    print(summary)
    rows = open(os.path.join(d, "samples.csv")).read().strip().splitlines()
    if len(rows) < 3:
        fail("samples.csv has %d sample rows" % (len(rows) - 1))
    if rows[0] != ("time,elapsed_s,lid_closed,power_source,battery_pct,thermal_pressure,"
                   "sleep_assertions,virtual_display_online"):
        fail("samples.csv header changed: %s" % rows[0])
    for r in rows[1:]:
        f = r.split(",")
        if len(f) != 8:
            fail("malformed sample row: %s" % r)
        if f[2] not in ("0", "1", "?"):
            fail("lid_closed column is %r, expected 0, 1 or ?" % f[2])
        if a.expect_virtual and f[7] != a.expect_virtual:
            fail("virtual_display_online is %r in row %s, expected %s" % (f[7], r, a.expect_virtual))
    if a.applied:
        if "applied: pmset -a disablesleep 1 -> SleepDisabled = 1" not in log:
            fail("run.log does not show the setting applied and read back as 1")
        if "restored: SleepDisabled = " not in log:
            fail("run.log does not show the restore")
        if "on disk: SleepDisabled = " not in log:
            fail("run.log does not show the restored value reaching the preferences file")
    elif "applied" in log or os.path.isfile(os.path.join(d, "pmset_after.txt")):
        fail("--no-apply run applied something")
    line = [l for l in summary.splitlines() if l.startswith("SleepDisabled before:")]
    if not line:
        fail("summary has no SleepDisabled line")
    before = line[0].split("before:")[1].split(";")[0].strip()
    after = line[0].split("after:")[1].split()[0].strip()
    if before != after:
        fail("SleepDisabled before %s, after %s" % (before, after))
    print("OK: %s run complete, SleepDisabled %s before and after" % ("applied" if a.applied else "no-apply",
                                                                     before))


# --------------------------------------------------------------------------- cross decode

def cmd_compare(a):
    d = load(a.file)
    for r in d.get("results", []):
        mp, vp = r.get("metal_psnr"), r.get("vulkan_psnr")
        print("%5g Mbit/s: Metal stream decoded by upstream Vulkan: rc %s, %s frames, PSNR %s | Vulkan reference: %s"
              % (r["mbps"], r["metal_decode_rc"], r["metal_decoded_frames"],
                 ("Y %.2f W %.2f min Y %.2f dB" % (mp["mean_y"], mp["mean_weighted"], mp["min_y"])) if mp else "-",
                 ("Y %.2f W %.2f dB" % (vp["mean_y"], vp["mean_weighted"])) if vp else "-"))
        if not r["pass"]:
            print("   FAIL: " + "; ".join(r["reasons"]))
    if not d.get("results"):
        fail("no results")
    if not d.get("pass"):
        fail("cross decode verdict: FAIL")
    print("OK: cross decode PASS at every budget")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("probe-list")
    p.add_argument("file")
    p.add_argument("--virtual-id", type=int)
    p.add_argument("--virtual-mode")
    p.add_argument("--virtual-hz", type=float)
    p.add_argument("--no-virtual-id", type=int)
    p = sub.add_parser("probe-vsync")
    p.add_argument("file")
    p.add_argument("--display", type=int)
    p.add_argument("--expect-hz", type=float, help="with --display: CADisplayLink must measure this rate")
    p.add_argument("--tolerance", type=float, default=3.0)
    p = sub.add_parser("probe-capture")
    p.add_argument("file")
    p.add_argument("--display", type=int, required=True)
    p.add_argument("--max-fps", type=float, help="fail above this rate (the display's refresh, plus slack)")
    p = sub.add_parser("gc")
    p.add_argument("file")
    p = sub.add_parser("nettest")
    p.add_argument("file")
    p = sub.add_parser("bench")
    p.add_argument("dir")
    p.add_argument("--min-psnr-y", type=float, default=0)
    p.add_argument("--expect-frames", type=int, default=0)
    p = sub.add_parser("same-blocks")
    p.add_argument("a")
    p.add_argument("b")
    p = sub.add_parser("lid")
    p.add_argument("dir")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--applied", action="store_true")
    g.add_argument("--no-apply", action="store_true")
    p.add_argument("--expect-virtual", help="value every sample's virtual_display_online must have")
    p = sub.add_parser("compare")
    p.add_argument("file")
    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return 2
    globals()["cmd_" + a.cmd.replace("-", "_")](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
