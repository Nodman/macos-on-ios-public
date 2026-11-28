#!/usr/bin/env python3
"""Deterministic 4:2:0 test clip for the PyroWave round trip (deckwire Phase 0, test 4).

Writes a YUV4MPEG2 (y4m) file, full range BT.709, 8-bit 4:2:0, default 1280x800,
90 frames at 90 fps. The content is built to stress a wavelet intra codec and to look
roughly like the real use (a game with UI on a Mac desktop):

  - title bar and a "document" panel with 1-pixel text-like glyphs, coloured text
    (shows 4:2:0 chroma bleed), a selection bar and hairlines
  - a fine-pattern patch: 1-px checkerboard, line pairs, a hard colour edge
  - a sky gradient that scrolls one row per frame (banding, slow motion)
  - a "game world": multi-octave foliage-like texture panning 6 px per frame,
    sharp-edged moving sprites, a nameplate, and a box of per-frame noise
  - a HUD bar with saturated icons, a cooldown bar and a frame counter

Everything is integer arithmetic (no floats, no libm), so the output is byte-identical
on macOS and Linux with any Python 3.8+. No third-party modules.

Usage:
  python3 gen_frames.py -o clip.y4m                 # default 1280x800, 90 frames
  python3 gen_frames.py -o clip.y4m --frames 30     # shorter
  python3 gen_frames.py --sha256 -o clip.y4m        # also print the file hash

To use a real capture instead (e.g. a WoW screen recording), convert it with ffmpeg:
  ffmpeg -i capture.mov -an -frames:v 180 \\
         -vf "scale=1280:800:flags=lanczos:out_range=full,format=yuv420p" \\
         -color_range pc -f yuv4mpegpipe wow.y4m
  (checked with ffmpeg 6.1: the header gets C420jpeg XCOLORRANGE=FULL)
"""

import argparse
import hashlib
import sys

MASK32 = 0xFFFFFFFF


# --------------------------------------------------------------------------
# Integer helpers


def hash32(x, y, salt):
    """Deterministic 32-bit integer hash of two coordinates and a salt."""
    h = (x * 0x9E3779B1 + y * 0x85EBCA77 + salt * 0xC2B2AE3D + 0x27D4EB2F) & MASK32
    h ^= h >> 15
    h = (h * 0x2C1B3C6D) & MASK32
    h ^= h >> 12
    h = (h * 0x297A2D39) & MASK32
    h ^= h >> 15
    return h


class XorShift32(object):
    def __init__(self, seed):
        self.s = (seed & MASK32) or 1

    def next(self):
        s = self.s
        s ^= (s << 13) & MASK32
        s ^= s >> 17
        s ^= (s << 5) & MASK32
        self.s = s
        return s

    def below(self, n):
        return self.next() % n


def clamp8(v):
    return 0 if v < 0 else (255 if v > 255 else v)


def rgb_to_ycbcr(r, g, b):
    """BT.709 full range, integer fixed point (16-bit fraction), rounded."""
    # Y  =  0.2126 R + 0.7152 G + 0.0722 B
    # Cb = -0.1146 R - 0.3854 G + 0.5000 B + 128
    # Cr =  0.5000 R - 0.4542 G - 0.0458 B + 128
    y = (13933 * r + 46871 * g + 4732 * b + 32768) >> 16
    cb = ((-7509 * r - 25259 * g + 32768 * b + 32768) >> 16) + 128
    cr = ((32768 * r - 29763 * g - 3005 * b + 32768) >> 16) + 128
    return clamp8(y), clamp8(cb), clamp8(cr)


class Planes(object):
    """Full resolution Y plus full resolution Cb/Cr, decimated to 4:2:0 on output."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.y = bytearray(w * h)
        self.cb = bytearray(b"\x80" * (w * h))
        self.cr = bytearray(b"\x80" * (w * h))

    def fill_rgb(self, x0, y0, x1, y1, rgb):
        yy, cb, cr = rgb_to_ycbcr(*rgb)
        w = self.w
        n = x1 - x0
        for row in range(y0, y1):
            o = row * w + x0
            self.y[o:o + n] = bytes((yy,)) * n
            self.cb[o:o + n] = bytes((cb,)) * n
            self.cr[o:o + n] = bytes((cr,)) * n

    def put(self, x, y, ycc):
        o = y * self.w + x
        self.y[o] = ycc[0]
        self.cb[o] = ycc[1]
        self.cr[o] = ycc[2]

    def blit_rows(self, x0, y0, rows_y, rows_cb, rows_cr):
        w = self.w
        for i in range(len(rows_y)):
            o = (y0 + i) * w + x0
            n = len(rows_y[i])
            self.y[o:o + n] = rows_y[i]
            self.cb[o:o + n] = rows_cb[i]
            self.cr[o:o + n] = rows_cr[i]

    def to_420(self):
        """Returns (Y, Cb, Cr) bytes; chroma is the rounded mean of each 2x2 block."""
        w, h = self.w, self.h
        cw, ch = w // 2, h // 2
        out_cb = bytearray(cw * ch)
        out_cr = bytearray(cw * ch)
        for src, dst in ((self.cb, out_cb), (self.cr, out_cr)):
            for j in range(ch):
                r0 = src[2 * j * w:(2 * j + 1) * w]
                r1 = src[(2 * j + 1) * w:(2 * j + 2) * w]
                a = r0[0::2]
                b = r0[1::2]
                c = r1[0::2]
                d = r1[1::2]
                dst[j * cw:(j + 1) * cw] = bytes(
                    (p + q + s + t + 2) >> 2 for p, q, s, t in zip(a, b, c, d))
        return bytes(self.y), bytes(out_cb), bytes(out_cr)


# --------------------------------------------------------------------------
# Glyphs: a 5x7 digit font plus pseudo-letters built from strokes.

DIGITS = {
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    " ": ["00000"] * 7,
    ":": ["00000", "00100", "00000", "00000", "00000", "00100", "00000"],
}


def make_pseudo_glyphs(count, rng):
    """Letter-like 5x7 bitmaps assembled from strokes (no real font needed)."""
    strokes = [
        lambda g: [g[r].__setitem__(0, 1) for r in range(1, 7)],        # left stem
        lambda g: [g[r].__setitem__(4, 1) for r in range(2, 7)],        # right stem
        lambda g: [g[r].__setitem__(2, 1) for r in range(0, 7)],        # middle stem
        lambda g: [g[2].__setitem__(c, 1) for c in range(0, 5)],        # x-height bar
        lambda g: [g[4].__setitem__(c, 1) for c in range(0, 5)],        # middle bar
        lambda g: [g[6].__setitem__(c, 1) for c in range(0, 5)],        # baseline bar
        lambda g: [g[r].__setitem__(r - 2, 1) for r in range(2, 7)],    # diagonal
        lambda g: [g[r].__setitem__(6 - r, 1) for r in range(2, 7)],    # anti-diagonal
        lambda g: [g[0].__setitem__(c, 1) for c in range(1, 4)],        # ascender cap
    ]
    glyphs = []
    for _ in range(count):
        g = [[0] * 5 for _ in range(7)]
        n = 2 + rng.below(2)
        for _ in range(n):
            strokes[rng.below(len(strokes))](g)
        glyphs.append(["".join(str(v) for v in row) for row in g])
    return glyphs


def draw_glyph(p, x, y, bitmap, ycc, scale=1):
    for r, row in enumerate(bitmap):
        for c, bit in enumerate(row):
            if bit == "1":
                for sy in range(scale):
                    for sx in range(scale):
                        p.put(x + c * scale + sx, y + r * scale + sy, ycc)


def draw_text(p, x, y, text, ycc, scale=1):
    for i, ch in enumerate(text):
        draw_glyph(p, x + i * 6 * scale, y, DIGITS.get(ch, DIGITS[" "]), ycc, scale)


def draw_words(p, x0, y, x1, rng, glyphs, ycc, scale=1):
    """A line of pseudo-words from x0 to about x1."""
    x = x0
    pitch = 6 * scale
    while True:
        wl = 2 + rng.below(8)
        if x + wl * pitch > x1:
            break
        for _ in range(wl):
            draw_glyph(p, x, y, glyphs[rng.below(len(glyphs))], ycc, scale)
            x += pitch
        x += pitch


# --------------------------------------------------------------------------
# Precomputed textures


def value_noise_rows(width, height, cell, salt):
    """Periodic-in-x value noise, one octave, as a list of rows of ints 0..255.

    Separable bilinear interpolation with an integer smoothstep: interpolate the
    lattice along x once per lattice row, then blend two such rows per output row.
    """
    gx = width // cell
    gy = height // cell + 2
    lattice = [[hash32(i, j, salt) & 255 for i in range(gx)] for j in range(gy)]
    # smoothstep weights in 0..256 for each sub-cell position
    sw = []
    for t in range(cell):
        u = (t * 256) // cell
        sw.append((u * u * (768 - 2 * u)) >> 16)
    xrows = []
    for j in range(gy):
        lr = lattice[j]
        row = []
        for i in range(gx):
            a = lr[i]
            b = lr[(i + 1) % gx]
            d = b - a
            row.extend(a + ((d * s) >> 8) for s in sw)
        xrows.append(row)
    out = []
    for y in range(height):
        j = y // cell
        s = sw[y % cell]
        r0 = xrows[j]
        r1 = xrows[j + 1]
        out.append([a + (((b - a) * s) >> 8) for a, b in zip(r0, r1)])
    return out


def build_foliage(width, height):
    """Foliage-like texture (Y, Cb, Cr rows at full res), periodic in x."""
    octaves = [(64, 8), (32, 4), (16, 2), (8, 1), (4, 1)]  # (cell, weight)
    total_w = sum(wt for _, wt in octaves)
    acc = [[0] * width for _ in range(height)]
    for idx, (cell, wt) in enumerate(octaves):
        rows = value_noise_rows(width, height, cell, 1000 + idx)
        for y in range(height):
            a = acc[y]
            r = rows[y]
            acc[y] = [p + q * wt for p, q in zip(a, r)]
    ys, cbs, crs = [], [], []
    for y in range(height):
        yrow = bytearray(width)
        cbrow = bytearray(width)
        crrow = bytearray(width)
        a = acc[y]
        for x in range(width):
            v = a[x] // total_w                  # 0..255, smooth
            leaf = clamp8((v - 96) * 3)          # sharpen into leaf/shadow areas
            speck = hash32(x, y, 77) & 31        # fine per-pixel texture
            if leaf < 40:                        # deep shadow / bark
                r, g, b = 25 + speck, 20 + speck, 12 + (speck >> 1)
            else:
                r = 20 + (leaf * 70 >> 8) + speck
                g = 50 + (leaf * 170 >> 8) + speck
                b = 15 + (leaf * 40 >> 8) + (speck >> 1)
            yy, cb, cr = rgb_to_ycbcr(r, g, b)
            yrow[x] = yy
            cbrow[x] = cb
            crrow[x] = cr
        ys.append(bytes(yrow))
        cbs.append(bytes(cbrow))
        crs.append(bytes(crrow))
    return ys, cbs, crs


def build_sky(width, period):
    """Vertical gradient (top blue to horizon orange) with a horizontal ramp.

    Returns `period` rows; row index is a triangle wave so the texture scrolls
    without a seam.
    """
    ys, cbs, crs = [], [], []
    half = period // 2
    for r in range(period):
        t = r if r < half else period - 1 - r            # 0..half-1..0
        tv = (t * 256) // half                            # 0..255
        top = (40, 90, 200)
        bot = (250, 170, 110)
        base = [top[i] + (((bot[i] - top[i]) * tv) >> 8) for i in range(3)]
        yrow = bytearray(width)
        cbrow = bytearray(width)
        crrow = bytearray(width)
        for x in range(width):
            ramp = (x * 40) // width - 20                 # -20..19 brightness ramp
            yy, cb, cr = rgb_to_ycbcr(clamp8(base[0] + ramp), clamp8(base[1] + ramp),
                                      clamp8(base[2] + ramp))
            yrow[x] = yy
            cbrow[x] = cb
            crrow[x] = cr
        ys.append(bytes(yrow))
        cbs.append(bytes(cbrow))
        crs.append(bytes(crrow))
    return ys, cbs, crs


# --------------------------------------------------------------------------
# Frame composition


class Scene(object):
    def __init__(self, w, h):
        if w < 640 or h < 400 or w % 32 or h % 16:
            raise SystemExit("error: size must be at least 640x400, width a multiple of 32, "
                             "height a multiple of 16")
        self.w, self.h = w, h
        s = h / 800.0
        self.title_h = 32
        self.panel_y1 = (int(352 * s) // 2) * 2
        self.hud_y0 = h - 40
        self.world_y0 = self.panel_y1
        self.world_h = self.hud_y0 - self.world_y0
        self.half = w // 2

        rng = XorShift32(0xDEC0DE)
        glyphs = make_pseudo_glyphs(48, rng)

        # Static background: panels and text, drawn once.
        base = Planes(w, h)
        base.fill_rgb(0, 0, w, self.title_h, (38, 40, 46))
        draw_words(base, 12, 12, self.half - 80, rng, glyphs, rgb_to_ycbcr(220, 220, 225))
        # traffic-light buttons, sharp saturated discs approximated by squares
        for i, col in enumerate(((236, 95, 85), (245, 190, 60), (98, 196, 82))):
            base.fill_rgb(w - 80 + i * 22, 10, w - 68 + i * 22, 22, col)

        # Document panel: white, black text, red/blue lines, a selection bar.
        base.fill_rgb(0, self.title_h, self.half, self.panel_y1, (250, 250, 248))
        black = rgb_to_ycbcr(20, 20, 20)
        red = rgb_to_ycbcr(200, 30, 30)
        blue = rgb_to_ycbcr(30, 60, 200)
        white = rgb_to_ycbcr(255, 255, 255)
        y = self.title_h + 10
        draw_words(base, 16, y, self.half - 16, rng, glyphs, black, scale=2)  # heading
        y += 22
        line = 0
        while y + 8 < self.panel_y1 - 6:
            if line % 7 == 3:
                base.fill_rgb(12, y - 2, self.half - 12, y + 9, (40, 100, 220))
                draw_words(base, 16, y, self.half - 16, rng, glyphs, white)
            else:
                col = red if line % 5 == 1 else (blue if line % 5 == 3 else black)
                draw_words(base, 16, y, self.half - 16, rng, glyphs, col)
            if line % 6 == 5:
                base.fill_rgb(12, y + 10, self.half - 12, y + 11, (180, 180, 180))  # hairline
            y += 12
            line += 1
        base.fill_rgb(self.half - 1, self.title_h, self.half, self.panel_y1, (90, 90, 90))

        # Fine-pattern patch in the top right of the sky area.
        px0, py0 = w - 192, self.title_h + 8
        k = rgb_to_ycbcr(0, 0, 0)
        wht = rgb_to_ycbcr(255, 255, 255)
        for yy in range(py0, py0 + 128):
            for xx in range(px0, px0 + 192):
                lx, ly = xx - px0, yy - py0
                if ly < 32:
                    on = (lx + ly) & 1                         # 1-px checkerboard
                elif ly < 64:
                    on = lx & 1                                # vertical line pairs
                elif ly < 96:
                    on = ly & 1                                # horizontal line pairs
                else:
                    on = -1                                    # colour edge below
                if on >= 0:
                    base.put(xx, yy, wht if on else k)
                else:
                    base.put(xx, yy, rgb_to_ycbcr(255, 0, 0) if lx < 96 else rgb_to_ycbcr(0, 0, 255))

        # HUD bar background and icons.
        base.fill_rgb(0, self.hud_y0, w, h, (20, 18, 16))
        icon_cols = [(200, 40, 40), (40, 180, 60), (50, 90, 230), (230, 200, 40),
                     (170, 60, 200), (240, 130, 30), (30, 200, 200), (220, 220, 220)]
        for i in range(12):
            x0 = 200 + i * 40
            base.fill_rgb(x0, self.hud_y0 + 4, x0 + 32, self.hud_y0 + 36, (90, 80, 60))  # frame
            base.fill_rgb(x0 + 2, self.hud_y0 + 6, x0 + 30, self.hud_y0 + 34,
                          icon_cols[i % len(icon_cols)])
        self.base = base

        self.sky = build_sky(w - self.half, 640)
        self.fol_period = 1024
        self.foliage = build_foliage(self.fol_period, self.world_h)

    def frame(self, n):
        w, h = self.w, self.h
        p = Planes(w, h)
        p.y[:] = self.base.y
        p.cb[:] = self.base.cb
        p.cr[:] = self.base.cr

        # Sky: scrolls one row per frame. Leave the fine-pattern patch alone.
        sy, scb, scr = self.sky
        px0, py0 = w - 192, self.title_h + 8
        for row in range(self.title_h, self.panel_y1):
            i = (row + n) % len(sy)
            o = row * w + self.half
            if py0 <= row < py0 + 128:
                n_cols = px0 - self.half
            else:
                n_cols = w - self.half
            p.y[o:o + n_cols] = sy[i][:n_cols]
            p.cb[o:o + n_cols] = scb[i][:n_cols]
            p.cr[o:o + n_cols] = scr[i][:n_cols]

        # Foliage: pans left 6 px per frame.
        fy, fcb, fcr = self.foliage
        per = self.fol_period
        off = (6 * n) % per
        for r in range(self.world_h):
            o = (self.world_y0 + r) * w
            for src, dst in ((fy, p.y), (fcb, p.cb), (fcr, p.cr)):
                row = src[r]
                seg = (row[off:] + row + row)[:w]
                dst[o:o + w] = seg

        # Moving sprites (even coordinates). Triangle waves, integer only.
        def tri(t, period, amp):
            t %= period
            half = period // 2
            return (t * amp) // half if t < half else ((period - t) * amp) // half

        # 1) bouncing "potion" rectangle
        rx = 2 * (tri(n * 7, 2 * (w - 80), w - 80) // 2)
        ry = self.world_y0 + 2 * (tri(n * 5, 2 * (self.world_h - 60), self.world_h - 60) // 2)
        p.fill_rgb(rx, ry, rx + 64, ry + 48, (230, 60, 20))
        p.fill_rgb(rx + 8, ry + 8, rx + 56, ry + 40, (255, 200, 40))
        # 2) a disc "character" with a nameplate
        cx = 160 + 2 * (tri(n * 4, 2 * (w - 320), w - 320) // 2)
        cy = self.world_y0 + self.world_h // 2 + 2 * (tri(n * 3, 120, 60) // 2) - 30
        rad = 40
        body = rgb_to_ycbcr(235, 230, 220)
        rim = rgb_to_ycbcr(60, 30, 20)
        for dy in range(-rad, rad):
            for dx in range(-rad, rad):
                d2 = dx * dx + dy * dy
                if d2 < rad * rad:
                    p.put(cx + dx, cy + dy, body if d2 < (rad - 3) * (rad - 3) else rim)
        p.fill_rgb(cx - 50, cy - rad - 18, cx + 50, cy - rad - 6, (20, 30, 80))
        draw_text(p, cx - 44, cy - rad - 16, "%06d" % (n * 37 % 1000000), rgb_to_ycbcr(255, 255, 255))
        # 3) a box of per-frame noise ("spell effect", worst case for an intra codec)
        nx0, ny0 = w - 300, self.world_y0 + 40
        for yy in range(ny0, ny0 + 96):
            o = yy * w + nx0
            p.y[o:o + 128] = bytes(hash32(xx, yy, n) & 255 for xx in range(nx0, nx0 + 128))
            p.cb[o:o + 128] = bytes(96 + (hash32(xx, yy, n + 5000) & 63) for xx in range(nx0, nx0 + 128))

        # HUD: cooldown bar and frame counter.
        bar = (n * 13) % 400
        p.fill_rgb(w - 440, self.hud_y0 + 14, w - 440 + bar, self.hud_y0 + 26, (60, 160, 255))
        draw_text(p, 16, self.hud_y0 + 10, "%05d" % n, rgb_to_ycbcr(255, 255, 255), scale=3)
        return p.to_420()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("-o", "--output", required=True, help="output .y4m path ('-' for stdout)")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=800)
    ap.add_argument("--frames", type=int, default=90)
    ap.add_argument("--fps", type=int, default=90, help="frame rate written in the header")
    ap.add_argument("--sha256", action="store_true", help="print the SHA-256 of the output")
    args = ap.parse_args()

    scene = Scene(args.width, args.height)
    header = ("YUV4MPEG2 W%d H%d F%d:1 Ip A1:1 C420jpeg XCOLORRANGE=FULL\n"
              % (args.width, args.height, args.fps)).encode("ascii")
    out = sys.stdout.buffer if args.output == "-" else open(args.output, "wb")
    h = hashlib.sha256()
    try:
        out.write(header)
        h.update(header)
        for n in range(args.frames):
            yp, cbp, crp = scene.frame(n)
            for chunk in (b"FRAME\n", yp, cbp, crp):
                out.write(chunk)
                h.update(chunk)
            if args.output != "-" and (n % 10 == 9 or n == args.frames - 1):
                sys.stderr.write("\r%d/%d frames" % (n + 1, args.frames))
                sys.stderr.flush()
    finally:
        if out is not sys.stdout.buffer:
            out.close()
    sys.stderr.write("\n")
    if args.sha256:
        print("sha256 %s  %s" % (h.hexdigest(), args.output))


if __name__ == "__main__":
    main()
