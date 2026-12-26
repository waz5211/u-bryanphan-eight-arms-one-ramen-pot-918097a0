#!/usr/bin/env python3
"""Eight Arms, One Ramen Pot.

A focused octopus chef in a headband runs a busy ramen kitchen:
eight arms ladle, strain, lift noodles, pour, sprinkle, check a
ticket and serve two steaming bowls across a warm wooden counter.

Pure standard library. The scene is rasterised by hand at 2x and
box-downsampled to 1024x1024 for smooth edges, then written as a
PNG with a small self-contained encoder (zlib + struct).
"""
import math
import os
import struct
import zlib

W = H = 1024
SS = 2                      # supersampling factor
CW, CH = W * SS, H * SS


def C(hexs):
    """'#rrggbb' -> (r, g, b)"""
    h = hexs.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t + 0.5) for i in range(3))


class Canvas:
    def __init__(self):
        self.px = [bytearray(CW * 3) for _ in range(CH)]

    # -- low level ----------------------------------------------------
    def _span(self, y, x0, x1, col, alpha=1.0):
        """Fill horizontal span on supersampled row y, x in canvas px."""
        if y < 0 or y >= CH:
            return
        x0 = max(0, int(x0)); x1 = min(CW - 1, int(x1))
        if x1 < x0:
            return
        row = self.px[y]
        if alpha >= 0.999:
            row[x0 * 3:(x1 + 1) * 3] = bytes(col) * (x1 - x0 + 1)
        else:
            ia = 1.0 - alpha
            r, g, b = col
            for x in range(x0, x1 + 1):
                i = x * 3
                row[i] = int(row[i] * ia + r * alpha)
                row[i + 1] = int(row[i + 1] * ia + g * alpha)
                row[i + 2] = int(row[i + 2] * ia + b * alpha)

    # -- shapes (coordinates in 1024-space) ---------------------------
    def rect(self, x, y, w, h, col, alpha=1.0):
        for yy in range(int(y * SS), int((y + h) * SS)):
            self._span(yy, x * SS, (x + w) * SS - 1, col, alpha)

    def ellipse(self, cx, cy, rx, ry, col, alpha=1.0):
        if rx <= 0 or ry <= 0:
            return
        y0 = int((cy - ry) * SS); y1 = int((cy + ry) * SS)
        for yy in range(y0, y1 + 1):
            dy = ((yy + 0.5) / SS - cy) / ry
            if abs(dy) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - dy * dy)
            self._span(yy, (cx - dx) * SS, (cx + dx) * SS - 1, col, alpha)

    def circle(self, cx, cy, r, col, alpha=1.0):
        self.ellipse(cx, cy, r, r, col, alpha)

    def rrect(self, x, y, w, h, rad, col, alpha=1.0):
        rad = min(rad, w / 2.0, h / 2.0)
        y0 = int(y * SS); y1 = int((y + h) * SS)
        for yy in range(y0, y1):
            ly = (yy + 0.5) / SS - y
            if ly < rad:
                d = rad - ly
                inset = rad - math.sqrt(max(0.0, rad * rad - d * d))
            elif ly > h - rad:
                d = ly - (h - rad)
                inset = rad - math.sqrt(max(0.0, rad * rad - d * d))
            else:
                inset = 0.0
            self._span(yy, (x + inset) * SS, (x + w - inset) * SS - 1,
                       col, alpha)

    def poly(self, pts, col, alpha=1.0):
        ys = [p[1] for p in pts]
        y0 = int(min(ys) * SS); y1 = int(max(ys) * SS)
        n = len(pts)
        for yy in range(y0, y1 + 1):
            ly = (yy + 0.5) / SS
            xs = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if (yy1 <= ly < yy2) or (yy2 <= ly < yy1):
                    xs.append(x1 + (ly - yy1) / (yy2 - yy1) * (x2 - x1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(yy, xs[i] * SS, xs[i + 1] * SS - 1, col, alpha)

    def line(self, p1, p2, width, col, alpha=1.0):
        """Thick round-capped segment."""
        steps = max(2, int(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 3))
        r = width / 2.0
        for i in range(steps + 1):
            t = i / steps
            self.circle(p1[0] + (p2[0] - p1[0]) * t,
                        p1[1] + (p2[1] - p1[1]) * t, r, col, alpha)

    def curve(self, pts, w0, w1, col, alpha=1.0):
        """Tapered thick stroke through a Catmull-Rom spline."""
        p = [pts[0]] + list(pts) + [pts[-1]]
        samples = []
        for i in range(1, len(p) - 2):
            p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
            seg = max(4, int(math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 4))
            for j in range(seg):
                t = j / seg; t2 = t * t; t3 = t2 * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                           (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                           (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                           (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                           (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                samples.append((x, y))
        samples.append(pts[-1])
        total = max(1, len(samples) - 1)
        for i, (x, y) in enumerate(samples):
            r = (w0 + (w1 - w0) * (i / total)) / 2.0
            self.circle(x, y, r, col, alpha)
        return samples

    def arc(self, cx, cy, rx, ry, a0, a1, width, col, alpha=1.0):
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / 3))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.circle(cx + rx * math.cos(a), cy + ry * math.sin(a),
                        width / 2.0, col, alpha)

    def vgrad(self, x, y, w, h, top, bottom):
        for yy in range(int(y * SS), int((y + h) * SS)):
            t = ((yy + 0.5) / SS - y) / h
            self._span(yy, x * SS, (x + w) * SS - 1, mix(top, bottom, t))

    def glow(self, cx, cy, r, col, strength=0.35, ry=None):
        ry = ry or r
        steps = 26
        for i in range(steps, 0, -1):
            t = i / steps
            self.ellipse(cx, cy, r * t, ry * t, col,
                         strength * (1.0 - t) ** 1.5 + 0.004)

    def shadow(self, cx, cy, rx, ry, alpha=0.30):
        for i in range(6, 0, -1):
            t = i / 6.0
            self.ellipse(cx, cy, rx * (0.7 + 0.3 * t), ry * (0.7 + 0.3 * t),
                         C('#1a0d08'), alpha / 6.0)

    # -- output -------------------------------------------------------
    def downsample(self):
        out = []
        for y in range(H):
            r0 = self.px[y * SS]; r1 = self.px[y * SS + 1]
            row = bytearray(W * 3)
            for x in range(W):
                i = x * 6; o = x * 3
                row[o] = (r0[i] + r0[i + 3] + r1[i] + r1[i + 3]) >> 2
                row[o + 1] = (r0[i + 1] + r0[i + 4] + r1[i + 1] + r1[i + 4]) >> 2
                row[o + 2] = (r0[i + 2] + r0[i + 5] + r1[i + 2] + r1[i + 5]) >> 2
            out.append(bytes(row))
        return out


def write_png(path, rows):
    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    raw = b''.join(b'\x00' + r for r in rows)
    png = (b'\x89PNG\r\n\x1a\n' +
           chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0)) +
           chunk(b'IDAT', zlib.compress(raw, 9)) +
           chunk(b'IEND', b''))
    with open(path, 'wb') as f:
        f.write(png)
    os.chmod(path, 0o644)


# ---------------------------------------------------------------- palette
INK = C('#3a1d16')        # warm dark outline
SKIN = C('#f0643c')       # octopus coral
SKIN_D = C('#c74327')
SKIN_L = C('#ff9a66')
CREAM = C('#fff3dd')
PAPER = C('#fdf6e3')
RED = C('#d92b2b')
INDIGO = C('#27436e')
INDIGO_D = C('#1b2f52')
WOOD = C('#8a5527')
WOOD_D = C('#5f3a1a')
WOOD_L = C('#b57a3e')
BROTH = C('#f7b733')
BROTH_D = C('#e08a1e')
NOODLE = C('#ffe9a8')
GREEN = C('#58a83c')
STEAM = C('#ffffff')


def steam(cv, x, y, h=150, w=16, alpha=0.5, lean=18):
    """A curling wisp of steam rising from (x, y)."""
    for k, (off, a) in enumerate(((0, alpha), (-w * 1.6, alpha * 0.55),
                                  (w * 1.7, alpha * 0.4))):
        pts = []
        for i in range(6):
            t = i / 5.0
            pts.append((x + off + lean * t +
                        math.sin(t * 5.2 + k * 1.7) * 16 * (0.4 + t),
                        y - h * t))
        cv.curve(pts, w * (0.55 + 0.3 * k), w * 2.1, STEAM, a * 0.55)
        cv.curve(pts, w * 0.5, w * 1.15, STEAM, a)


def lantern(cv, cx, cy, r, col, glow_col):
    cv.glow(cx, cy, r * 2.6, glow_col, 0.30)
    cv.line((cx, cy - r - 90), (cx, cy - r * 0.92), 5, INK)
    cv.ellipse(cx, cy, r, r * 0.86, col)
    cv.ellipse(cx - r * 0.22, cy - r * 0.18, r * 0.62, r * 0.55,
               mix(col, C('#ffe9b0'), 0.55), 0.8)
    for t in (-0.62, -0.3, 0.0, 0.3, 0.62):      # ribs
        cv.arc(cx, cy, r * abs(math.cos(t * 1.9)) + 2, r * 0.86,
               -math.pi / 2, math.pi / 2, 3.5, mix(col, INK, 0.35), 0.55)
    for t in (-0.45, 0.0, 0.45):                  # horizontal bands
        yy = cy + t * r * 1.25
        half = r * math.sqrt(max(0.05, 1 - (t * 1.45) ** 2))
        cv.line((cx - half, yy), (cx + half, yy), 3,
                mix(col, INK, 0.3), 0.45)
    cv.rrect(cx - r * 0.34, cy - r * 0.98, r * 0.68, r * 0.2, 5, INK)
    cv.rrect(cx - r * 0.34, cy + r * 0.8, r * 0.68, r * 0.2, 5, INK)
    cv.line((cx, cy + r), (cx, cy + r * 1.35), 4, RED)
    cv.poly([(cx - 9, cy + r * 1.35), (cx + 9, cy + r * 1.35),
             (cx + 5, cy + r * 1.75), (cx - 5, cy + r * 1.75)], RED)


def jar(cv, cx, cy, w, h, col, lid):
    cv.rrect(cx - w / 2, cy - h, w, h, 9, col)
    cv.rrect(cx - w / 2 - 3, cy - h - 12, w + 6, 15, 6, lid)
    cv.rrect(cx - w / 2 + 7, cy - h + 12, w * 0.26, h - 30, 8,
             C('#ffffff'), 0.28)
    cv.circle(cx, cy - h * 0.42, w * 0.2, PAPER, 0.9)
    cv.circle(cx, cy - h * 0.42, w * 0.11, RED, 0.9)


def background(cv):
    cv.vgrad(0, 0, W, H, C('#33182b'), C('#6e3418'))
    cv.glow(512, 430, 560, C('#ffb347'), 0.34, ry=470)
    # vertical wall planks
    for x in range(64, W, 128):
        cv.line((x, 0), (x, 760), 4, C('#000000'), 0.16)
        cv.line((x + 5, 0), (x + 5, 760), 3, C('#ffcf9a'), 0.07)
    # noren valance across the top
    for i in range(6):
        x = i * 172 - 6
        col = INDIGO if i % 2 == 0 else INDIGO_D
        cv.rect(x, 0, 166, 74, col)
        cv.ellipse(x + 83, 74, 83, 20, col)
        cv.circle(x + 83, 38, 21, C('#f4ead2'), 0.92)
        cv.circle(x + 83, 38, 12, col, 0.92)
        cv.circle(x + 83, 38, 5.5, C('#f4ead2'), 0.92)
    cv.rect(0, 0, W, 8, WOOD_D)
    # shelves with jars and stacked bowls, both sides
    for sx, flip in ((118, 1), (906, -1)):
        cv.rrect(sx - 108, 238, 216, 15, 6, WOOD_D)
        cv.rrect(sx - 108, 238, 216, 6, 3, WOOD_L)
        jar(cv, sx - 66 * flip, 238, 44, 66, C('#c94f30'), WOOD_D)
        jar(cv, sx - 8 * flip, 238, 38, 54, C('#e8a13a'), INK)
        jar(cv, sx + 46 * flip, 238, 34, 46, C('#7fa653'), WOOD_D)
        for k in range(3):                        # stacked bowls
            by = 196 - k * 17
            cv.poly([(sx + 74 * flip - 30, by), (sx + 74 * flip + 30, by),
                     (sx + 74 * flip + 17, by + 20),
                     (sx + 74 * flip - 17, by + 20)],
                    C('#f2e7d0') if k % 2 == 0 else C('#3f6ea6'))
    # order-ticket string sagging behind the chef
    pts = [(40 + i * 94, 268 + math.sin(i / 10.0 * math.pi) * 34)
           for i in range(11)]
    cv.curve(pts, 4, 4, INK, 0.85)
    for i, tx in enumerate((96, 212, 330, 668, 786, 900)):
        ty = 268 + math.sin((tx - 40) / 940.0 * math.pi) * 34
        tilt = (-1) ** i * 7
        cv.poly([(tx - 27, ty), (tx + 27, ty + tilt),
                 (tx + 24, ty + 72 + tilt), (tx - 30, ty + 72)], PAPER)
        cv.circle(tx, ty + 3, 6, RED)
        for k in range(3):
            cv.line((tx - 17, ty + 22 + k * 15),
                    (tx + 15 - k * 6, ty + 22 + k * 15 + tilt * 0.4),
                    5, C('#b9a888'))
    lantern(cv, 150, 150, 62, C('#e8452c'), C('#ff9a3c'))
    lantern(cv, 874, 150, 62, C('#f28c28'), C('#ffb347'))
    lantern(cv, 512, 118, 44, C('#e8452c'), C('#ff9a3c'))


def egg(cv, cx, cy, r):
    cv.ellipse(cx, cy, r, r * 0.78, C('#fffaf0'))
    cv.circle(cx, cy, r * 0.52, C('#ff9d1c'))
    cv.circle(cx - r * 0.16, cy - r * 0.18, r * 0.18, C('#ffc95e'))


def naruto(cv, cx, cy, r):
    cv.circle(cx, cy, r, C('#fffaf0'))
    cv.arc(cx, cy, r * 0.62, r * 0.62, 0.4, 5.6, r * 0.34, C('#ff7fa5'))
    cv.circle(cx, cy, r * 0.2, C('#ff7fa5'))


def bowl(cv, cx, cy, rx, body=C('#27436e'), trim=CREAM, toppings=True):
    """A steaming ramen bowl; (cx, cy) is the centre of the rim."""
    ry = rx * 0.34
    depth = rx * 0.78
    cv.shadow(cx, cy + depth + 12, rx * 0.95, rx * 0.2, 0.4)
    # body: sides curving in from the rim to a foot, so the bowl
    # reads as a deep bowl rather than a flat saucer
    cv.poly([(cx - rx, cy), (cx - rx * 0.92, cy + depth * 0.45),
             (cx - rx * 0.62, cy + depth * 0.88),
             (cx - rx * 0.38, cy + depth), (cx + rx * 0.38, cy + depth),
             (cx + rx * 0.62, cy + depth * 0.88),
             (cx + rx * 0.92, cy + depth * 0.45), (cx + rx, cy)], body)
    cv.rrect(cx - rx * 0.36, cy + depth - 4, rx * 0.72, rx * 0.16, 6,
             mix(body, INK, 0.35))
    cv.arc(cx, cy + depth * 0.16, rx * 0.86, depth * 0.66,
           0.25, math.pi - 0.25, rx * 0.07, trim, 0.85)
    cv.arc(cx, cy + depth * 0.3, rx * 0.68, depth * 0.52,
           0.35, math.pi - 0.35, rx * 0.045, trim, 0.55)
    # rim and broth
    cv.ellipse(cx, cy, rx, ry, mix(body, C('#ffffff'), 0.22))
    cv.ellipse(cx, cy, rx * 0.92, ry * 0.86, BROTH)
    cv.ellipse(cx - rx * 0.3, cy - ry * 0.3, rx * 0.45, ry * 0.4,
               C('#ffd166'), 0.75)
    # noodle swirls in the broth
    for k, (ox, oy, rr) in enumerate(((-0.42, 0.1, 0.3), (0.05, 0.34, 0.36),
                                      (0.48, -0.05, 0.26), (-0.08, -0.3, 0.3))):
        cv.arc(cx + ox * rx, cy + oy * ry, rr * rx, rr * ry * 1.5,
               k * 1.3, k * 1.3 + 4.4, rx * 0.055, NOODLE)
    if toppings:
        # nori sheet standing at the back
        cv.poly([(cx + rx * 0.52, cy - ry * 0.5), (cx + rx * 0.92, cy - ry * 1.15),
                 (cx + rx * 0.98, cy - ry * 0.1), (cx + rx * 0.6, cy + ry * 0.45)],
                C('#1e4634'))
        cv.poly([(cx + rx * 0.58, cy - ry * 0.42), (cx + rx * 0.88, cy - ry * 0.98),
                 (cx + rx * 0.92, cy - ry * 0.16), (cx + rx * 0.64, cy + ry * 0.32)],
                C('#2c6147'))
        egg(cv, cx - rx * 0.52, cy + ry * 0.18, rx * 0.21)
        naruto(cv, cx + rx * 0.3, cy + ry * 0.34, rx * 0.15)
        for dx, dy in ((-0.15, -0.35), (0.12, 0.05), (-0.32, 0.42),
                       (0.62, 0.3), (-0.68, -0.2), (0.25, -0.42)):
            cv.circle(cx + dx * rx, cy + dy * ry, rx * 0.045, GREEN)
            cv.circle(cx + dx * rx, cy + dy * ry, rx * 0.02, C('#bfe39a'))
    return cy + depth


def arm(cv, pts, w0=54, w1=30):
    """A tapered tentacle with outline, highlight and suckers."""
    cv.curve(pts, w0 + 11, w1 + 11, INK)
    samples = cv.curve(pts, w0, w1, SKIN)
    hi = [(x - 6, y - 9) for x, y in pts]
    cv.curve(hi, w0 * 0.42, w1 * 0.42, SKIN_L, 0.55)
    n = len(samples)
    for i in range(6, n - 2, 7):
        t = i / max(1, n - 1)
        r = (w0 + (w1 - w0) * t) / 2.0
        x, y = samples[i]
        cv.circle(x, y + r * 0.42, r * 0.34, C('#ffd9c2'), 0.9)
        cv.circle(x, y + r * 0.42, r * 0.17, SKIN_D, 0.55)
    return pts[-1]


def sparkle(cv, cx, cy, r, col=C('#ffd166')):
    cv.poly([(cx, cy - r), (cx + r * 0.24, cy - r * 0.24),
             (cx + r, cy), (cx + r * 0.24, cy + r * 0.24),
             (cx, cy + r), (cx - r * 0.24, cy + r * 0.24),
             (cx - r, cy), (cx - r * 0.24, cy - r * 0.24)], col)


def pot(cv, cx, cy, rx):
    """The one big ramen pot, bubbling on its burner. cy = rim centre."""
    ry = rx * 0.3
    depth = rx * 1.02
    # burner flames
    for i in range(9):
        fx = cx - rx * 0.72 + i * rx * 0.18
        fh = 26 + (14 if i % 2 else 0)
        cv.poly([(fx - 11, cy + depth + 34), (fx, cy + depth + 34 - fh),
                 (fx + 11, cy + depth + 34)], C('#ff8c2e'))
        cv.poly([(fx - 6, cy + depth + 34), (fx, cy + depth + 16 - fh * 0.4),
                 (fx + 6, cy + depth + 34)], C('#ffd166'))
    cv.rrect(cx - rx * 0.95, cy + depth + 30, rx * 1.9, 16, 7, INK)
    cv.shadow(cx, cy + depth + 52, rx, 18, 0.45)
    # straight-ish steel walls so the one big pot reads as a pot
    cv.poly([(cx - rx, cy), (cx + rx, cy),
             (cx + rx * 0.84, cy + depth), (cx - rx * 0.84, cy + depth)],
            C('#4a4f57'))
    cv.ellipse(cx, cy + depth, rx * 0.84, 10, C('#3a3f46'))
    cv.poly([(cx - rx * 0.98, cy + depth * 0.3), (cx - rx * 0.55, cy + depth * 0.3),
             (cx - rx * 0.62, cy + depth * 0.92), (cx - rx * 0.86, cy + depth * 0.92)],
            C('#8b939e'), 0.65)
    cv.arc(cx - rx - 6, cy + depth * 0.34, 26, 34, math.pi * 0.5,
           math.pi * 1.5, 13, INK)
    cv.arc(cx + rx + 6, cy + depth * 0.34, 26, 34, -math.pi * 0.5,
           math.pi * 0.5, 13, INK)
    cv.ellipse(cx, cy, rx, ry, C('#767e89'))
    cv.ellipse(cx, cy, rx * 0.93, ry * 0.86, BROTH_D)
    cv.ellipse(cx, cy - 2, rx * 0.88, ry * 0.78, BROTH)
    for k, (ox, oy, rr) in enumerate(((-0.4, 0.05, 0.34), (0.15, 0.3, 0.4),
                                      (0.5, -0.12, 0.28), (-0.1, -0.32, 0.3))):
        cv.arc(cx + ox * rx, cy + oy * ry, rr * rx, rr * ry * 1.6,
               k * 1.4, k * 1.4 + 4.6, 8, NOODLE)
    for dx, dy, r in ((-0.55, -0.3, 13), (0.35, 0.42, 10), (0.68, 0.25, 8),
                      (-0.2, 0.5, 9)):
        cv.circle(cx + dx * rx, cy + dy * ry, r, C('#ffe3ae'), 0.9)
        cv.circle(cx + dx * rx - 3, cy + dy * ry - 3, r * 0.35, C('#ffffff'))
    egg(cv, cx + rx * 0.55, cy - ry * 0.32, 24)
    naruto(cv, cx - rx * 0.62, cy + ry * 0.3, 17)


def strainer(cv, cx, cy):
    cv.line((cx + 58, cy + 52), (cx + 118, cy + 104), 15, WOOD_D)
    cv.line((cx + 58, cy + 52), (cx + 118, cy + 104), 7, WOOD_L)
    cv.ellipse(cx, cy, 74, 30, C('#9aa3ad'))
    cv.ellipse(cx, cy - 4, 66, 24, NOODLE)
    for k in range(5):
        cv.arc(cx - 34 + k * 17, cy - 8, 17, 10, 0.2, 5.9, 6,
               C('#f5d67a'))
    # wire basket below
    pts = [(cx - 74 + 148 * i / 12.0,
            cy + 62 * math.sin(i / 12.0 * math.pi) ** 0.8) for i in range(13)]
    cv.poly(pts + [(cx + 74, cy), (cx - 74, cy)], C('#6b727c'), 0.92)
    for k in range(-3, 4):
        cv.arc(cx + k * 19, cy + 2, 15, 58 - abs(k) * 7,
               0.15, math.pi - 0.15, 3.5, C('#454b54'), 0.8)
    for k in range(3):
        cv.arc(cx, cy - 6, 72 - k * 9, 26 + k * 15,
               0.2, math.pi - 0.2, 3.5, C('#454b54'), 0.7)
    for dx in (-38, -8, 24, 48):                 # drips
        cv.line((cx + dx, cy + 66), (cx + dx, cy + 92), 5, BROTH, 0.85)
        cv.circle(cx + dx, cy + 98, 6, BROTH, 0.9)


def kettle(cv, cx, cy):
    cv.arc(cx + 6, cy - 58, 52, 44, math.pi, math.pi * 2, 13, INK)
    cv.poly([(cx - 58, cy + 62), (cx - 48, cy - 34), (cx + 48, cy - 34),
             (cx + 62, cy + 62)], C('#2e6f6a'))
    cv.poly([(cx - 50, cy + 58), (cx - 42, cy - 28), (cx - 14, cy - 28),
             (cx - 18, cy + 58)], C('#4b9a92'), 0.8)
    cv.ellipse(cx, cy - 34, 50, 15, C('#245652'))
    cv.circle(cx, cy - 52, 13, INK)
    cv.poly([(cx - 46, cy - 6), (cx - 104, cy + 38), (cx - 92, cy + 58),
             (cx - 44, cy + 30)], C('#2e6f6a'))   # spout, pointing down-left
    cv.ellipse(cx - 98, cy + 48, 13, 9, INK)
    cv.circle(cx + 24, cy + 18, 17, PAPER, 0.9)
    cv.circle(cx + 24, cy + 18, 9, RED, 0.9)
    return (cx - 100, cy + 54)


def octopus(cv):
    # coat + apron (counter will cover the bottom)
    cv.poly([(392, 512), (632, 512), (678, 780), (346, 780)], INDIGO)
    cv.poly([(392, 512), (452, 512), (430, 780), (346, 780)], INDIGO_D)
    cv.poly([(632, 512), (572, 512), (594, 780), (678, 780)], INDIGO_D)
    cv.poly([(438, 528), (586, 528), (622, 780), (402, 780)], CREAM)
    cv.poly([(438, 528), (586, 528), (592, 574), (432, 574)], C('#f3e3c2'))
    cv.line((452, 512), (470, 560), 17, RED)
    cv.line((572, 512), (554, 560), 17, RED)
    cv.rrect(466, 652, 92, 74, 10, C('#f7ead0'))
    cv.rrect(466, 652, 92, 16, 8, RED)
    naruto(cv, 512, 692, 19)
    # head
    cv.ellipse(512, 368, 188, 176, INK)
    cv.ellipse(512, 362, 182, 170, SKIN)
    cv.ellipse(596, 420, 104, 122, SKIN_D, 0.4)
    cv.ellipse(512, 362, 182, 170, SKIN, 0.0)
    cv.ellipse(438, 282, 104, 78, SKIN_L, 0.65)
    for dx, dy, r in ((-118, -64, 17), (-72, -104, 12), (96, -92, 14),
                      (132, -38, 11), (-142, 6, 12), (58, -122, 9)):
        cv.ellipse(512 + dx, 362 + dy, r, r * 0.72, SKIN_D, 0.5)
    # cheeks
    cv.ellipse(382, 470, 40, 24, C('#ff8f7a'), 0.85)
    cv.ellipse(642, 470, 40, 24, C('#ff8f7a'), 0.85)
    for dx in (-14, 0, 14):
        cv.line((382 + dx - 6, 464), (382 + dx + 6, 478), 4, SKIN_D, 0.6)
        cv.line((642 + dx - 6, 464), (642 + dx + 6, 478), 4, SKIN_D, 0.6)
    # determined brows
    cv.line((398, 398), (478, 424), 17, INK)
    cv.line((626, 398), (546, 424), 17, INK)
    # eyes, glancing toward the noodle lift
    for ex in (440, 584):
        cv.ellipse(ex, 452, 37, 43, INK)
        cv.ellipse(ex, 450, 33, 39, C('#ffffff'))
        cv.circle(ex + 11, 460, 18, INK)
        cv.circle(ex + 5, 452, 6.5, C('#ffffff'))
        cv.circle(ex + 17, 468, 3.5, C('#ffffff'), 0.9)
        cv.arc(ex, 446, 34, 40, math.pi * 1.08, math.pi * 1.92, 10, SKIN_D)
    # concentrated little 'o' mouth with a tooth
    cv.ellipse(512, 518, 27, 31, INK)
    cv.ellipse(512, 520, 22, 26, C('#7c2318'))
    cv.ellipse(512, 534, 15, 10, C('#ff8fa3'))
    cv.rrect(497, 496, 30, 15, 5, C('#ffffff'))
    cv.circle(486, 494, 4.5, SKIN_D, 0.8)
    cv.circle(538, 494, 4.5, SKIN_D, 0.8)
    # headband: a clear white hachimaki across the forehead (the
    # previous arc only spanned the left side of the head, leaving
    # the red disc floating), with two narrow ribbon tails knotted
    # at the right side instead of one large paper-like flap.
    cv.poly([(676, 292), (742, 262), (756, 284), (694, 318)], PAPER)
    cv.poly([(742, 262), (756, 284), (732, 292), (720, 274)], RED)
    cv.poly([(680, 318), (748, 322), (744, 348), (686, 342)], C('#f7ead0'))
    cv.poly([(748, 322), (744, 348), (722, 344), (724, 326)], RED)
    top = []
    for i in range(17):
        t = i / 16.0
        x = 342 + 340 * t
        y = 254 + 44 * (2 * t - 1) ** 2
        top.append((x, y))
    cv.poly([(x, y - 5) for x, y in top] +
            [(x, y + 59) for x, y in reversed(top)], INK)
    cv.poly(top + [(x, y + 54) for x, y in reversed(top)], PAPER)
    # soft shading along the lower edge of the band
    cv.poly([(x, y + 40) for x, y in top] +
            [(x, y + 54) for x, y in reversed(top)], C('#ecd9b8'))
    cv.circle(512, 281, 27, RED)
    cv.arc(512, 281, 27, 27, 0, math.pi * 2, 5, C('#a81f1f'))
    cv.circle(503, 272, 7, C('#ff7a6b'))
    cv.circle(678, 314, 19, PAPER)
    cv.arc(678, 314, 17, 17, 0, math.pi * 2, 5, C('#d8c49a'))
    # flying sweat drops: busy!
    for dx, dy, s in ((-216, -96, 15), (-238, -30, 11), (222, -128, 12)):
        x, y = 512 + dx, 362 + dy
        cv.poly([(x, y - s * 1.5), (x + s * 0.8, y + s * 0.5),
                 (x - s * 0.8, y + s * 0.5)], C('#9fdcff'))
        cv.circle(x, y + s * 0.45, s * 0.8, C('#9fdcff'))
        cv.circle(x - s * 0.28, y + s * 0.2, s * 0.26, C('#ffffff'))


def counter(cv):
    # counter top surface
    cv.poly([(0, 736), (1024, 736), (1024, 812), (0, 812)], WOOD_L)
    for i in range(7):
        y = 744 + i * 11
        cv.line((0, y), (1024, y), 3, WOOD, 0.55)
    cv.rect(0, 736, 1024, 7, C('#d99a55'))
    cv.glow(512, 770, 480, C('#ffcf87'), 0.22, ry=90)
    # front face
    cv.vgrad(0, 812, 1024, 212, WOOD, WOOD_D)
    for x in range(86, 1024, 128):
        cv.line((x, 812), (x, 1024), 5, C('#000000'), 0.22)
    cv.rect(0, 812, 1024, 10, WOOD_D)
    # indigo cloth banners on the front
    for bx in (212, 512, 812):
        cv.rrect(bx - 74, 842, 148, 128, 8, INDIGO)
        cv.rrect(bx - 74, 842, 148, 18, 8, INDIGO_D)
        cv.circle(bx, 912, 34, C('#f4ead2'), 0.95)
        cv.circle(bx, 912, 20, INDIGO, 0.95)
        cv.circle(bx, 912, 9, C('#f4ead2'), 0.95)
        cv.line((bx - 74, 970), (bx + 74, 970), 6, RED)


def customers(cv):
    """Two hungry regulars seen from behind at the counter corners."""
    sil = C('#40222e')
    # cat, bottom left, paw raised with chopsticks
    cv.poly([(38, 960), (52, 872), (104, 928)], sil)
    cv.poly([(112, 928), (158, 876), (164, 962)], sil)
    cv.poly([(56, 938), (62, 896), (92, 928)], C('#c97b8a'))
    cv.poly([(122, 928), (148, 900), (150, 940)], C('#c97b8a'))
    cv.circle(102, 1006, 82, sil)
    cv.arc(102, 1006, 82, 82, math.pi * 1.15, math.pi * 1.75, 7,
           C('#ff9a66'), 0.8)
    cv.line((176, 952), (238, 884), 8, WOOD_D)
    cv.line((188, 962), (256, 906), 8, WOOD_D)
    cv.ellipse(178, 956, 30, 38, sil)
    for dx, dy in ((-14, -16), (2, -22), (16, -12)):
        cv.circle(178 + dx, 956 + dy, 7, C('#e8a0ae'))
    cv.ellipse(178, 962, 12, 10, C('#e8a0ae'))
    # rabbit, bottom right
    for ex, tilt in ((896, -16), (956, 16)):
        cv.poly([(ex - 24, 962), (ex + tilt - 15, 842), (ex + tilt + 16, 838),
                 (ex + 24, 962)], sil)
        cv.poly([(ex - 10, 950), (ex + tilt - 6, 866), (ex + tilt + 7, 864),
                 (ex + 10, 950)], C('#c97b8a'))
    cv.circle(926, 1012, 80, sil)
    cv.arc(926, 1012, 80, 80, math.pi * 1.25, math.pi * 1.85, 7,
           C('#ff9a66'), 0.8)
    cv.ellipse(846, 966, 28, 36, sil)
    for dx, dy in ((-12, -14), (3, -20), (15, -10)):
        cv.circle(846 + dx, 966 + dy, 6.5, C('#e8a0ae'))


def scene(cv):
    background(cv)

    # ---- back arms, each with its job (drawn behind the body) ----
    # arm 1 (left): draining noodles in a strainer over the pot
    arm(cv, [(408, 532), (322, 562), (264, 584)], 52, 30)
    strainer(cv, 148, 478)
    # arm 2 (left): ladling broth
    arm(cv, [(402, 596), (362, 548), (338, 516)], 52, 30)
    cv.line((338, 516), (252, 578), 13, WOOD_D)
    cv.line((338, 516), (252, 578), 6, WOOD_L)
    cv.ellipse(240, 590, 40, 24, C('#767e89'))
    cv.ellipse(238, 584, 34, 18, BROTH)
    cv.ellipse(228, 580, 16, 8, C('#ffd166'))
    # arm 3 (left): sprinkling spring onions
    arm(cv, [(388, 656), (306, 668), (274, 692)], 50, 28)
    # arm 5 (right): chopsticks lifting a tall pull of noodles
    arm(cv, [(622, 522), (738, 428), (824, 342)], 52, 30)
    cv.line((792, 378), (888, 272), 10, WOOD_D)
    cv.line((812, 386), (906, 296), 10, WOOD_D)
    cv.line((792, 378), (888, 272), 4, WOOD_L)
    # arm 6 (right): pouring from the kettle
    arm(cv, [(632, 592), (772, 536), (884, 492)], 52, 30)
    spout = kettle(cv, 888, 478)
    # arm 7 (right): checking the next order ticket
    arm(cv, [(640, 658), (768, 652), (846, 630)], 50, 28)

    octopus(cv)
    counter(cv)

    # noodle pull: wavy strands from chopsticks down to the right bowl
    for k in range(9):
        ox = -26 + k * 7
        pts = []
        for i in range(7):
            t = i / 6.0
            pts.append((802 + ox * (1 - t * 0.55) - 72 * t +
                        math.sin(t * 9 + k * 1.3) * 13 * t,
                        382 + 392 * t))
        cv.curve(pts, 6.5, 6.5, C('#f5d67a'))
        cv.curve([(x - 1.5, y) for x, y in pts], 2.6, 2.6, NOODLE)
    cv.ellipse(802, 380, 34, 17, NOODLE)
    for k in range(4):
        cv.arc(802, 378, 30 - k * 6, 14 - k * 2, 0.2, 5.9, 5, C('#f5d67a'))
    # kettle stream arcing into the right bowl
    cv.curve([spout, (772, 620), (752, 706), (742, 766)], 11, 7,
             C('#ffb347'), 0.75)
    cv.curve([spout, (772, 620), (752, 706), (742, 766)], 5, 3,
             C('#ffe3ae'), 0.9)
    # ladle stream into the pot
    cv.curve([(222, 604), (206, 626), (198, 644)], 10, 7, BROTH, 0.85)
    # spring-onion sprinkle falling toward the left bowl
    for i in range(16):
        t = i / 15.0
        x = 272 + math.sin(i * 2.7) * 34 * t + t * 26
        y = 706 + t * 62
        cv.circle(x, y, 6 - t * 1.5, GREEN)
        cv.circle(x, y, 2.6, C('#bfe39a'))

    # ---- front arms serving bowls across the counter ----
    arm(cv, [(408, 744), (348, 818), (310, 860)], 52, 30)   # arm 4
    arm(cv, [(618, 744), (678, 818), (716, 860)], 52, 30)   # arm 8

    pot(cv, 178, 642, 104)
    bowl(cv, 308, 778, 108, body=C('#b23a2e'))
    bowl(cv, 722, 778, 108, body=C('#2e6f6a'))
    bowl(cv, 512, 850, 128, body=INDIGO)
    # chopsticks resting on the hero bowl
    cv.line((452, 822), (596, 772), 9, WOOD_D)
    cv.line((460, 836), (604, 788), 9, WOOD_D)

    # order ticket in arm 7's grip + service bell
    cv.poly([(846, 618), (902, 600), (918, 680), (862, 700)], PAPER)
    cv.poly([(846, 618), (902, 600), (906, 622), (850, 640)], RED)
    for k in range(3):
        cv.line((862, 648 + k * 16), (898 - k * 9, 640 + k * 16),
                6, C('#b9a888'))
    cv.arc(874, 612, 52, 52, -0.5, 0.9, 6, C('#ffd166'), 0.9)
    cv.shadow(926, 806, 44, 12, 0.4)
    cv.ellipse(926, 792, 40, 14, INK)
    cv.ellipse(926, 788, 36, 30, C('#f2b33d'))
    cv.ellipse(912, 776, 15, 11, C('#ffe3ae'))
    cv.circle(926, 756, 9, INK)
    for a in (-0.9, -0.45, 0.0):
        cv.arc(926, 788, 56, 48, math.pi * 1.5 + a - 0.28,
               math.pi * 1.5 + a + 0.28, 6, C('#ffd166'), 0.95)

    # steam everywhere: the kitchen is in full swing
    steam(cv, 178, 628, h=190, w=19, alpha=0.55, lean=-14)
    steam(cv, 148, 452, h=120, w=14, alpha=0.45, lean=-10)
    steam(cv, 308, 756, h=130, w=15, alpha=0.5, lean=12)
    steam(cv, 722, 700, h=110, w=14, alpha=0.42, lean=16)
    steam(cv, 512, 826, h=150, w=17, alpha=0.55, lean=-8)

    customers(cv)
    for cx, cy, r in ((252, 356, 20), (770, 210, 17), (664, 706, 15),
                      (356, 724, 14), (512, 150, 15), (128, 648, 14),
                      (906, 360, 15)):
        sparkle(cv, cx, cy, r)
    cv.glow(512, 470, 520, C('#ffb347'), 0.13, ry=430)


def main():
    cv = Canvas()
    scene(cv)
    out_dir = os.environ.get('MAKEFUN_OUTPUT_DIR', '/output')
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, 'entry.png'), cv.downsample())


if __name__ == '__main__':
    main()
