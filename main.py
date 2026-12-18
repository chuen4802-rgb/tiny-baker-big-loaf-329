#!/usr/bin/env python3
"""Tiny Baker, Big Loaf — a one-image entry rendered with pure stdlib.

A small earnest kitchen robot, dusted in flour, proudly hoists a sourdough
loaf far too big for it. The loaf tilts and droops to one side; the robot
leans back, one foot kicked up for balance, beaming anyway.

Rendered at 2x supersampling with hand-rolled span primitives, box
downsampled to 1024x1024, and encoded as PNG with zlib + struct.
No network, no third-party packages.
"""

import math
import os
import struct
import zlib

SS = 2                      # supersampling factor
SIZE = 1024                 # final image edge
W = SIZE * SS               # working canvas edge

# ---------------------------------------------------------------- palette
INK = (94, 58, 38)          # warm brown outline
CREAM = (255, 246, 231)
MINT = (126, 211, 190)
MINT_D = (84, 176, 152)
CORAL = (244, 114, 97)
CORAL_D = (214, 84, 70)
YELLOW = (250, 199, 90)
WHITE = (255, 255, 255)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t + 0.5) for i in range(3))


class Canvas:
    """RGB canvas in 1024-space coordinates, stored at SS resolution."""

    def __init__(self):
        self.px = bytearray(W * W * 3)

    # -- low level -----------------------------------------------------
    def span(self, x0, x1, y, color, alpha=255):
        """Fill one horizontal run (canvas pixels)."""
        if y < 0 or y >= W:
            return
        x0 = max(0, int(x0))
        x1 = min(W - 1, int(x1))
        if x1 < x0:
            return
        base = (y * W + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 255:
            self.px[base:base + n * 3] = bytes(color) * n
        else:
            px = self.px
            ia = 255 - alpha
            r, g, b = color
            for i in range(base, base + n * 3, 3):
                px[i] = (r * alpha + px[i] * ia) // 255
                px[i + 1] = (g * alpha + px[i + 1] * ia) // 255
                px[i + 2] = (b * alpha + px[i + 2] * ia) // 255

    # -- shapes (coordinates in 1024 space) ----------------------------
    def rect(self, x0, y0, x1, y1, color, alpha=255):
        for y in range(int(y0 * SS), int(y1 * SS)):
            self.span(x0 * SS, x1 * SS - 1, y, color, alpha)

    def vgrad(self, x0, y0, x1, y1, top, bottom, steps=36):
        """Vertical gradient, quantised so the PNG stays small."""
        for y in range(int(y0), int(y1)):
            t = round(((y - y0) / max(1.0, y1 - y0)) * steps) / steps
            self.rect(x0, y, x1, y + 1, mix(top, bottom, t))

    def ellipse(self, cx, cy, rx, ry, color, alpha=255,
                outline=None, ow=5.0):
        if outline is not None:
            self.ellipse(cx, cy, rx + ow, ry + ow, outline, alpha)
        y_lo, y_hi = int((cy - ry) * SS), int((cy + ry) * SS)
        for y in range(y_lo, y_hi + 1):
            dy = (y / SS - cy) / ry
            if abs(dy) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self.span((cx - dx) * SS, (cx + dx) * SS, y, color, alpha)

    def ellipse_grad(self, cx, cy, rx, ry, top, bottom,
                     outline=None, ow=5.0, steps=28):
        if outline is not None:
            self.ellipse(cx, cy, rx + ow, ry + ow, outline)
        y_lo, y_hi = int((cy - ry) * SS), int((cy + ry) * SS)
        for y in range(y_lo, y_hi + 1):
            dy = (y / SS - cy) / ry
            if abs(dy) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            t = round(((y / SS - (cy - ry)) / (2 * ry)) * steps) / steps
            self.span((cx - dx) * SS, (cx + dx) * SS, y,
                      mix(top, bottom, t))

    def rrect(self, x0, y0, x1, y1, rad, color, alpha=255,
              outline=None, ow=5.0):
        if outline is not None:
            self.rrect(x0 - ow, y0 - ow, x1 + ow, y1 + ow, rad + ow,
                       outline, alpha)
        for yy in range(int(y0 * SS), int(y1 * SS) + 1):
            y = yy / SS
            inset = 0.0
            if y < y0 + rad:
                d = (y0 + rad - y) / rad
                inset = rad * (1 - math.sqrt(max(0.0, 1 - d * d)))
            elif y > y1 - rad:
                d = (y - (y1 - rad)) / rad
                inset = rad * (1 - math.sqrt(max(0.0, 1 - d * d)))
            self.span((x0 + inset) * SS, (x1 - inset) * SS, yy,
                      color, alpha)

    def polygon(self, pts, color, alpha=255):
        ys = [p[1] for p in pts]
        for yy in range(int(min(ys) * SS), int(max(ys) * SS) + 1):
            y = yy / SS
            xs = []
            for i in range(len(pts)):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % len(pts)]
                if (y_a <= y < y_b) or (y_b <= y < y_a):
                    xs.append(x_a + (y - y_a) * (x_b - x_a) / (y_b - y_a))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(xs[i] * SS, xs[i + 1] * SS, yy, color, alpha)

    def capsule(self, p1, p2, r, color, alpha=255, outline=None, ow=5.0):
        if outline is not None:
            self.capsule(p1, p2, r + ow, outline, alpha)
        dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        steps = max(2, int(dist / max(2.0, r * 0.45)))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(p1[0] + (p2[0] - p1[0]) * t,
                         p1[1] + (p2[1] - p1[1]) * t, r, r, color, alpha)

    def polyline(self, pts, r, color, alpha=255, outline=None, ow=5.0):
        for i in range(len(pts) - 1):
            self.capsule(pts[i], pts[i + 1], r, color, alpha, outline, ow)

    def arc(self, cx, cy, rx, ry, a0, a1, r, color, alpha=255):
        steps = 26
        pts = [(cx + rx * math.cos(a0 + (a1 - a0) * i / steps),
                cy + ry * math.sin(a0 + (a1 - a0) * i / steps))
               for i in range(steps + 1)]
        self.polyline(pts, r, color, alpha)

    def rot_ellipse(self, cx, cy, rx, ry, ang, top, bottom,
                    outline=None, ow=6.0, steps=30):
        """Rotated ellipse with a vertical gradient (the loaf)."""
        if outline is not None:
            self.rot_ellipse(cx, cy, rx + ow, ry + ow, ang,
                             outline, outline)
        ca, sa = math.cos(ang), math.sin(ang)
        ext_x = math.sqrt((rx * ca) ** 2 + (ry * sa) ** 2)
        ext_y = math.sqrt((rx * sa) ** 2 + (ry * ca) ** 2)
        px = self.px
        for yy in range(int((cy - ext_y) * SS), int((cy + ext_y) * SS) + 1):
            y = yy / SS
            t = round(((y - (cy - ext_y)) / (2 * ext_y)) * steps) / steps
            col = mix(top, bottom, t)
            row = yy * W * 3
            run_start = None
            x_lo = int((cx - ext_x) * SS)
            x_hi = int((cx + ext_x) * SS)
            for xx in range(x_lo, x_hi + 2):
                inside = False
                if xx <= x_hi:
                    dx, dy = xx / SS - cx, y - cy
                    u = dx * ca + dy * sa
                    v = -dx * sa + dy * ca
                    inside = (u / rx) ** 2 + (v / ry) ** 2 <= 1.0
                if inside and run_start is None:
                    run_start = xx
                elif not inside and run_start is not None:
                    a = row + max(0, run_start) * 3
                    b = row + min(W, xx) * 3
                    px[a:b] = bytes(col) * ((b - a) // 3)
                    run_start = None

    def heart(self, cx, cy, s, color, alpha=255):
        self.ellipse(cx - 0.42 * s, cy - 0.25 * s, 0.46 * s, 0.46 * s,
                     color, alpha)
        self.ellipse(cx + 0.42 * s, cy - 0.25 * s, 0.46 * s, 0.46 * s,
                     color, alpha)
        self.polygon([(cx - 0.82 * s, cy - 0.05 * s),
                      (cx + 0.82 * s, cy - 0.05 * s),
                      (cx, cy + 0.95 * s)], color, alpha)

    def sparkle(self, cx, cy, s, color, alpha=255):
        pts = []
        for i in range(8):
            ang = i * math.pi / 4
            rad = s if i % 2 == 0 else s * 0.32
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        self.polygon(pts, color, alpha)


# ------------------------------------------------------------------ scene
def draw_background(c):
    c.vgrad(0, 0, SIZE, 812, (255, 241, 216), (250, 211, 170))
    # big soft arch alcove behind the hero, like a stage spotlight
    c.ellipse(500, 520, 415, 470, (255, 249, 233), alpha=190)
    c.ellipse(500, 520, 415, 470, (255, 255, 255), alpha=60)
    # round window, upper right — morning light
    c.ellipse(838, 196, 104, 104, (173, 224, 214), outline=INK, ow=7)
    c.ellipse(838, 196, 88, 88, (199, 238, 228))
    c.ellipse(800, 158, 34, 34, YELLOW)
    c.ellipse(800, 158, 44, 44, YELLOW, alpha=70)
    c.capsule((838, 96), (838, 296), 6, INK)
    c.capsule((738, 196), (938, 196), 6, INK)
    # little shelf with jars, upper left (kept tiny, out of the way)
    c.rrect(56, 300, 236, 318, 8, (176, 116, 72), outline=INK, ow=4)
    c.rrect(78, 238, 128, 300, 10, (244, 203, 160), outline=INK, ow=4)
    c.rrect(78, 238, 128, 258, 8, CORAL)
    c.rrect(146, 254, 196, 300, 10, (190, 226, 214), outline=INK, ow=4)
    c.rrect(146, 254, 196, 272, 8, MINT_D)
    # wall tiles hint above the counter line
    for i in range(9):
        c.rrect(28 + i * 112, 724, 124 + i * 112, 798, 10,
                (252, 226, 192), alpha=110)
    # wooden counter / floor
    c.vgrad(0, 806, SIZE, SIZE, (205, 146, 92), (166, 106, 62))
    c.rect(0, 806, SIZE, 818, (140, 88, 50))
    for x in (150, 380, 620, 860):
        c.capsule((x, 824), (x - 26, 1018), 3, (150, 98, 56), alpha=150)
    c.capsule((0, 918), (SIZE, 918), 3, (150, 98, 56), alpha=110)


def draw_steam(c):
    # wavy steam ribbons curling off the crust
    for (x, y, s, ph) in ((360, 128, 1.0, 0.0), (575, 92, 1.25, 1.4),
                          (730, 150, 0.9, 2.6)):
        pts = []
        for i in range(21):
            t = i / 20
            pts.append((x + 26 * s * math.sin(ph + t * 4.6),
                        y - 78 * s * t))
        c.polyline(pts, 9 * s, WHITE, alpha=165)
        c.polyline(pts, 4.5 * s, WHITE, alpha=190)
    c.heart(470, 96, 21, CORAL, alpha=215)
    c.heart(690, 70, 15, CORAL, alpha=190)
    c.sparkle(212, 210, 22, YELLOW)
    c.sparkle(902, 420, 18, YELLOW)
    c.sparkle(150, 470, 14, YELLOW, alpha=220)
    c.sparkle(880, 640, 13, YELLOW, alpha=200)


def draw_loaf(c):
    ang = math.radians(17)          # long axis sags down to the right
    cx, cy, rx, ry = 558, 322, 305, 168
    # drooping heavy end first, so the main body overlaps its top
    c.ellipse(812, 452, 96, 88, (196, 116, 52), outline=INK, ow=6)
    c.ellipse(812, 430, 78, 66, (222, 148, 74))
    # main crust
    c.rot_ellipse(cx, cy, rx, ry, ang,
                  (240, 178, 96), (196, 116, 52), outline=INK, ow=6)
    # golden top sheen
    c.rot_ellipse(cx - 26, cy - 52, rx * 0.82, ry * 0.62, ang,
                  (250, 205, 128), (240, 178, 96))
    # warm shaded underside where the hands grip (kept close to crust tone
    # so it reads as shading, not a separate layer)
    c.rot_ellipse(cx + 10, cy + 122, rx * 0.72, ry * 0.34, ang,
                  (228, 162, 92), (205, 128, 62))
    # scoring slashes along the top, following the tilt
    ca, sa = math.cos(ang), math.sin(ang)
    for u in (-185, -62, 62, 178):
        bx = cx + u * ca + 62 * sa
        by = cy + u * sa - 62 * ca
        p1 = (bx - 36 * ca + 14 * sa, by - 36 * sa - 14 * ca)
        p2 = (bx + 36 * ca - 14 * sa, by + 36 * sa + 14 * ca)
        c.capsule(p1, p2, 12, (255, 236, 196), alpha=205)
        c.capsule(p1, p2, 5, (255, 248, 224), alpha=220)
    # flour dusting on the crust
    for (x, y, r) in ((392, 218, 30), (520, 252, 24), (648, 300, 26),
                      (452, 268, 17), (716, 352, 18), (330, 262, 16)):
        c.ellipse(x, y, r, r * 0.55, WHITE, alpha=120)
    # a few crumbs escaping the droop
    for (x, y, r) in ((884, 540, 9), (852, 584, 7), (906, 606, 6)):
        c.ellipse(x, y, r, r * 0.8, (222, 148, 74), outline=INK, ow=3)


def draw_robot(c):
    # ground shadow + flour cloud
    c.ellipse(452, 902, 265, 42, (120, 72, 40), alpha=95)
    for (x, y, rx) in ((300, 896, 92), (452, 908, 120), (596, 894, 84)):
        c.ellipse(x, y, rx, 26, WHITE, alpha=150)
    # flour footprints trailing in
    for (x, y) in ((168, 936), (238, 962), (660, 946), (736, 968)):
        c.ellipse(x, y, 26, 13, WHITE, alpha=130)

    # legs: left planted, right kicked up for balance
    c.capsule((386, 806), (372, 862), 30, MINT_D, outline=INK, ow=5)
    c.capsule((486, 796), (566, 822), 30, MINT_D, outline=INK, ow=5)
    c.ellipse(360, 882, 62, 30, CORAL, outline=INK, ow=5)      # flat foot
    c.ellipse(360, 872, 62, 24, CORAL)
    c.ellipse(606, 826, 58, 34, CORAL, outline=INK, ow=5)      # kicked foot
    c.ellipse(606, 816, 58, 26, CORAL)
    c.ellipse(628, 804, 20, 12, WHITE, alpha=150)              # flour on toe

    # body, leaning back under the load
    c.ellipse_grad(428, 742, 148, 128, (255, 250, 240), (240, 224, 200),
                   outline=INK, ow=6)
    c.ellipse(428, 766, 96, 86, (214, 242, 232), outline=MINT_D, ow=4)
    c.heart(428, 736, 26, CORAL)
    for i, col in enumerate((YELLOW, MINT_D, CORAL)):
        c.ellipse(388 + i * 40, 806, 11, 11, col, outline=INK, ow=3)
    # apron strap + flour smears on the belly
    c.arc(428, 700, 108, 74, math.radians(25), math.radians(155), 7, CORAL)
    c.ellipse(356, 796, 30, 16, WHITE, alpha=165)
    c.ellipse(502, 716, 22, 12, WHITE, alpha=150)

    # arms stretched high, hands gripping the loaf's belly
    c.polyline([(306, 712), (202, 548), (318, 418)], 34, MINT,
               outline=INK, ow=5)
    c.polyline([(548, 706), (652, 612), (700, 512)], 34, MINT,
               outline=INK, ow=5)
    # coral oven-mitt hands
    c.ellipse(330, 404, 46, 40, CORAL, outline=INK, ow=5)
    c.ellipse(318, 382, 20, 17, CORAL, outline=INK, ow=4)
    c.ellipse(706, 496, 46, 40, CORAL, outline=INK, ow=5)
    c.ellipse(726, 474, 20, 17, CORAL, outline=INK, ow=4)
    c.ellipse(330, 404, 30, 12, WHITE, alpha=120)   # flour on the mitts
    c.ellipse(706, 496, 30, 12, WHITE, alpha=120)

    # ear knobs
    c.ellipse(252, 592, 34, 44, CORAL, outline=INK, ow=5)
    c.ellipse(252, 592, 17, 26, YELLOW)
    c.ellipse(600, 592, 34, 44, CORAL, outline=INK, ow=5)
    c.ellipse(600, 592, 17, 26, YELLOW)

    # big round head
    c.ellipse_grad(426, 592, 176, 158, (255, 252, 244), (243, 228, 204),
                   outline=INK, ow=6)
    # face screen glow
    c.ellipse(426, 598, 146, 126, (255, 243, 222), alpha=160)

    # chef hat, knocked sideways by the loaf
    c.ellipse(322, 452, 92, 66, WHITE, outline=INK, ow=5)
    c.ellipse(262, 478, 58, 48, WHITE, outline=INK, ow=5)
    c.ellipse(388, 470, 56, 44, WHITE, outline=INK, ow=5)
    c.rrect(258, 486, 398, 528, 16, (255, 255, 255), outline=INK, ow=5)
    c.rect(258, 512, 398, 528, (226, 236, 232))
    c.ellipse(310, 440, 34, 16, (232, 240, 238), alpha=200)

    # eyes gazing up at the bread, shining with pride
    for ex in (356, 496):
        c.ellipse(ex, 592, 34, 44, (52, 38, 34))
        c.ellipse(ex - 4, 574, 13, 17, WHITE)
        c.ellipse(ex + 12, 606, 7, 9, WHITE, alpha=230)
    # raised earnest brows, one higher than the other
    c.arc(356, 548, 40, 26, math.radians(195), math.radians(335), 8, INK)
    c.arc(496, 536, 40, 26, math.radians(205), math.radians(345), 8, INK)
    # flour blob on the nose + dusted cheek (soft tan shadow so the white
    # reads against the cream face)
    c.ellipse(428, 638, 22, 16, (233, 214, 186), alpha=200)
    c.ellipse(426, 632, 20, 15, WHITE, alpha=245)
    c.ellipse(406, 624, 10, 8, WHITE, alpha=245)
    c.ellipse(446, 640, 8, 6, WHITE, alpha=230)
    c.ellipse(306, 648, 34, 20, WHITE, alpha=170)
    c.ellipse(548, 560, 24, 14, WHITE, alpha=150)
    # blush
    c.ellipse(312, 672, 34, 18, (250, 150, 138), alpha=170)
    c.ellipse(540, 672, 34, 18, (250, 150, 138), alpha=170)
    # open cheering smile: a true half-disc, no cover-up patch
    mouth = [(426 + 42 * math.cos(math.radians(a)),
              682 + 38 * math.sin(math.radians(a)))
             for a in range(0, 181, 6)]
    c.polygon(mouth, (122, 52, 44))
    c.ellipse(426, 708, 23, 13, (246, 138, 138))
    c.arc(426, 682, 42, 38, math.radians(2), math.radians(178), 7, INK)
    c.capsule((384, 682), (468, 682), 5, INK)
    # sweat-drop of effort flying off
    c.ellipse(636, 486, 13, 19, (140, 205, 235), outline=INK, ow=3)
    c.polygon([(626, 478), (646, 478), (636, 452)], (140, 205, 235))
    # flour puffs around the feet
    for (x, y, r) in ((272, 858, 26), (640, 884, 22), (500, 902, 18)):
        c.ellipse(x, y, r, r * 0.6, WHITE, alpha=180)


def render():
    c = Canvas()
    draw_background(c)
    draw_robot(c)       # robot first: loaf and hands overlap its head/hat
    draw_loaf(c)
    # redraw the gripping mitts over the crust so the hold reads clearly
    c.ellipse(330, 404, 46, 40, CORAL, outline=INK, ow=5)
    c.ellipse(318, 382, 20, 17, CORAL, outline=INK, ow=4)
    c.ellipse(706, 496, 46, 40, CORAL, outline=INK, ow=5)
    c.ellipse(726, 474, 20, 17, CORAL, outline=INK, ow=4)
    c.ellipse(330, 404, 30, 12, WHITE, alpha=120)
    c.ellipse(706, 496, 30, 12, WHITE, alpha=120)
    draw_steam(c)
    # drifting flour motes in the warm light
    for (x, y, r) in ((196, 620, 6), (806, 700, 5), (712, 330, 5),
                      (150, 780, 7), (888, 820, 6), (560, 150, 5)):
        c.ellipse(x, y, r, r, WHITE, alpha=170)
    return c


# ------------------------------------------------------------------- PNG
def downsample(c):
    """2x2 box filter from the working canvas to 1024x1024 rows."""
    src = c.px
    rows = []
    stride = W * 3
    for y in range(SIZE):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        row = bytearray(SIZE * 3)
        for x in range(SIZE):
            a = r0 + x * 6
            b = r1 + x * 6
            o = x * 3
            row[o] = (src[a] + src[a + 3] + src[b] + src[b + 3]) >> 2
            row[o + 1] = (src[a + 1] + src[a + 4] +
                          src[b + 1] + src[b + 4]) >> 2
            row[o + 2] = (src[a + 2] + src[a + 5] +
                          src[b + 2] + src[b + 5]) >> 2
        rows.append(bytes(row))
    return rows


def png_bytes(rows):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    data = png_bytes(downsample(render()))
    out_dir = "/output"
    try:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, "entry.png")
        with open(path, "wb") as fh:
            fh.write(data)
    except OSError:
        path = os.path.join(os.getcwd(), "entry.png")
        with open(path, "wb") as fh:
            fh.write(data)
    print(f"wrote {path} ({len(data)} bytes, {SIZE}x{SIZE})")


if __name__ == "__main__":
    main()
