# -*- coding: utf-8 -*-
"""npm explainer: supersampled 1080p motion-graphics renderer (PIL only)."""
import argparse
import io
import json
import math
import os
import re
import subprocess
import sys
import time
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 1920, 1080
FPS = 30
S = 2
FADE_IN = 0.20
FADE_OUT = 0.22

# ----------------------------------------------------------------------------- color / font
INK = (243, 247, 255)
MUTED = (148, 165, 190)
DIM = (100, 118, 145)
LINE = (45, 64, 93)
PANEL = (19, 30, 49)
PANEL2 = (15, 25, 41)
TERM = (8, 15, 27)
RED = (255, 110, 110)
RED_DEEP = (203, 56, 55)
GREEN = (116, 227, 162)
NODE_GREEN = (125, 216, 117)
TEAL = (84, 205, 230)
AMBER = (246, 196, 83)
PURPLE = (168, 146, 250)
BLUE = (116, 164, 255)
WHITE = (255, 255, 255)

FONT_DIR = Path(r"C:\Windows\Fonts")
FONT_FILES = {
    "regular": ("msyh.ttc", 0),
    "bold": ("msyhbd.ttc", 0),
    "light": ("msyhl.ttc", 0),
    "mono": ("consola.ttf", 0),
    "monob": ("consolab.ttf", 0),
    "latin": ("segoeui.ttf", 0),
    "latinb": ("seguisb.ttf", 0),
}


@lru_cache(maxsize=None)
def get_font(family: str, size: float):
    fn, idx = FONT_FILES[family]
    return ImageFont.truetype(str(FONT_DIR / fn), max(1, int(round(size * S))), index=idx)


def textw(s: str, size: float, family: str = "regular") -> float:
    return get_font(family, size).getlength(s) / S


def A(color, mul=1.0):
    r, g, b = color[:3]
    a = color[3] if len(color) > 3 else 255
    return (r, g, b, max(0, min(255, int(round(a * mul)))))


def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def smooth(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def ease_out(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_io(x):
    x = clamp(x)
    return 4 * x * x * x if x < 0.5 else 1 - ((1 - x) ** 3) / 2


def prog(t, t0, dur):
    return clamp((t - t0) / max(dur, 1e-6))


def app(t, t0, dur=0.28):
    return ease_out(prog(t, t0, dur))


# ----------------------------------------------------------------------------- canvas
class C:
    """Logical 1920x1080 drawing surface (internally supersampled by S)."""

    def __init__(self, img):
        self.img = img
        self.d = ImageDraw.Draw(img, "RGBA")

    def _box(self, box):
        return tuple(int(round(v * S)) for v in box)

    def rect(self, box, r=0, fill=None, outline=None, width=1.4):
        self.d.rounded_rectangle(self._box(box), radius=int(round(r * S)),
                                 fill=fill, outline=outline, width=max(1, int(round(width * S))))

    def line(self, pts, fill, width=3.0, joint="curve"):
        self.d.line([(int(round(x * S)), int(round(y * S))) for x, y in pts], fill=fill,
                    width=max(1, int(round(width * S))), joint=joint)

    def circle(self, cx, cy, r, fill=None, outline=None, width=1.4):
        self.d.ellipse(self._box([cx - r, cy - r, cx + r, cy + r]), fill=fill, outline=outline,
                       width=max(1, int(round(width * S))))

    def poly(self, pts, fill=None, outline=None):
        self.d.polygon([(int(round(x * S)), int(round(y * S))) for x, y in pts], fill=fill, outline=outline)

    def arc(self, box, start, end, fill, width=3.0):
        self.d.arc(self._box(box), start=start, end=end, fill=fill, width=max(1, int(round(width * S))))

    def text(self, x, y, s, size=32, family="regular", fill=INK, anchor="la", alpha=1.0):
        if alpha <= 0 or not s:
            return
        self.d.text((int(round(x * S)), int(round(y * S))), s, font=get_font(family, size),
                    fill=A(fill, alpha), anchor=anchor)

    def shadow_text(self, x, y, s, size=32, family="bold", fill=INK, anchor="la", alpha=1.0):
        self.text(x + 2, y + 3, s, size, family, (0, 0, 0), anchor, 0.55 * alpha)
        self.text(x, y, s, size, family, fill, anchor, alpha)


def panel(c, box, fill=PANEL, border=LINE, radius=26, shadow=True, width=1.5, alpha=1.0):
    x0, y0, x1, y1 = box
    if shadow:
        for off, a in ((14, 0.35), (8, 0.35), (3, 0.25)):
            c.rect([x0 + 2, y0 + off, x1 + 2, y1 + off], radius, fill=(0, 0, 0, int(120 * a * alpha)))
    c.rect(box, radius, fill=A(fill, alpha), outline=A(border, alpha), width=width)


def chip(c, x, y, text, size=24, fg=INK, bg=(27, 43, 67), border=None, family="bold",
         padx=16, pady=8, alpha=1.0, center=False, radius=None):
    w = textw(text, size, family) + 2 * padx
    h = size * 1.32 + 2 * pady
    if center:
        x = x - w / 2
    c.rect([x, y, x + w, y + h], radius if radius is not None else h / 2,
           fill=A(bg, alpha), outline=A(border, alpha) if border else None, width=1.4)
    c.text(x + w / 2, y + h / 2 - size * 0.04, text, size, family, fg, anchor="mm", alpha=alpha)
    return (x, y, x + w, y + h)


def rich(c, x, y, parts, size=60, family="bold", alpha=1.0):
    cx = x
    for txt, col in parts:
        c.text(cx, y, txt, size, family, col, alpha=alpha)
        cx += textw(txt, size, family)
    return cx


def draw_terminal(c, x, y, w, h, title="终端 · demo", alpha=1.0):
    panel(c, [x, y, x + w, y + h], fill=TERM, border=(36, 54, 82), radius=20, shadow=True, alpha=alpha)
    hh = 54
    c.line([(x + 2, y + hh), (x + w - 2, y + hh)], fill=A((37, 54, 80), alpha), width=1.2)
    for i, col in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        c.circle(x + 30 + i * 25, y + 27, 6.5, fill=A(col, alpha))
    c.text(x + w / 2, y + 27, title, 21, "regular", MUTED, anchor="mm", alpha=alpha)
    return x + 32, y + hh + 24


def arrow(c, p0, p1, color=TEAL, width=4, head=15, alpha=1.0, progress=1.0):
    if progress <= 0 or alpha <= 0:
        return
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    if L < 1:
        return
    ux, uy = dx / L, dy / L
    px, py = -uy, ux
    ex, ey = x0 + dx * progress, y0 + dy * progress
    ln = max(0.0, progress * L - head * 0.8)
    if ln > 0.2:
        c.line([(x0, y0), (x0 + ux * ln, y0 + uy * ln)], fill=A(color, alpha), width=width)
    if progress > 0.06:
        bx, by = ex - ux * head, ey - uy * head
        hw = head * 0.56
        c.poly([(ex, ey), (bx + px * hw, by + py * hw), (bx - px * hw, by - py * hw)], fill=A(color, alpha))


def bezier(p0, p1, p2, p3, n=36):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return pts


def curve_arrow(c, pts, color=TEAL, width=4, head=15, alpha=1.0, progress=1.0):
    if progress <= 0 or alpha <= 0:
        return
    seg = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    total = sum(seg)
    target = total * progress
    acc = 0.0
    out = [pts[0]]
    end_dir = (pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
    for i, sl in enumerate(seg):
        if acc + sl <= target:
            out.append(pts[i + 1]); acc += sl; end_dir = (pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        else:
            frac = (target - acc) / max(sl, 1e-6)
            p = (pts[i][0] + (pts[i + 1][0] - pts[i][0]) * frac, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * frac)
            out.append(p); end_dir = (p[0] - pts[i][0], p[1] - pts[i][1]); break
    if len(out) < 2:
        return
    L = math.hypot(*end_dir)
    ux, uy = end_dir[0] / max(L, 1e-6), end_dir[1] / max(L, 1e-6)
    ex, ey = out[-1]
    line_end = (ex - ux * head * 0.8, ey - uy * head * 0.8)
    out[-1] = line_end
    c.line(out, fill=A(color, alpha), width=width)
    bx, by = ex - ux * head, ey - uy * head
    hw = head * 0.56
    c.poly([(ex, ey), (bx - uy * hw, by + ux * hw), (bx + uy * hw, by - ux * hw)], fill=A(color, alpha))


def dashed(c, x0, y0, x1, y1, color=TEAL, width=3, dash=12, gap=10, alpha=1.0, phase=0.0):
    L = math.hypot(x1 - x0, y1 - y0)
    if L <= 0 or alpha <= 0:
        return
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    s = -phase % (dash + gap)
    while s < L:
        a, b = max(0.0, s), min(L, s + dash)
        if b > a:
            c.line([(x0 + ux * a, y0 + uy * a), (x0 + ux * b, y0 + uy * b)], fill=A(color, alpha), width=width)
        s += dash + gap


def check_mark(c, cx, cy, s, color=GREEN, width=5.5, alpha=1.0):
    c.line([(cx - s * 0.48, cy + s * 0.02), (cx - s * 0.12, cy + s * 0.36), (cx + s * 0.5, cy - s * 0.38)],
           fill=A(color, alpha), width=width)


def cross_mark(c, cx, cy, s, color=RED, width=5.5, alpha=1.0):
    c.line([(cx - s * 0.36, cy - s * 0.36), (cx + s * 0.36, cy + s * 0.36)], fill=A(color, alpha), width=width)
    c.line([(cx + s * 0.36, cy - s * 0.36), (cx - s * 0.36, cy + s * 0.36)], fill=A(color, alpha), width=width)


def lock_icon(c, cx, cy, s, color=AMBER, alpha=1.0):
    c.arc([cx - s * 0.42, cy - s * 0.95, cx + s * 0.42, cy - s * 0.12], 180, 360, A(color, alpha), width=s * 0.14)
    c.rect([cx - s * 0.56, cy - s * 0.45, cx + s * 0.56, cy + s * 0.55], 10, fill=A(color, alpha))
    c.circle(cx, cy + 0.02 * s, s * 0.12, fill=(20, 30, 46))
    c.line([(cx, cy + 0.02 * s), (cx, cy + 0.28 * s)], fill=(20, 30, 46), width=max(2, s * 0.09))


# ----------------------------------------------------------------------------- data
TL = json.loads((ROOT / "timeline.json").read_text(encoding="utf-8"))
SEGS = TL["segments"]
TOTAL = TL["total"]
STARTS = [s["start"] for s in SEGS]


def active_seg(t):
    i = bisect_right(STARTS, t + 1e-6) - 1
    return SEGS[max(0, min(i, len(SEGS) - 1))]


def _norm(s):
    return "".join(ch for ch in s if ch.isalnum())


def cue(seg, needle, frac=0.5):
    target = _norm(needle)
    acc = ""
    pos = []
    for b in seg.get("boundaries", []):
        pos.append((len(acc), b["start"]))
        acc += _norm(b["text"])
    i = acc.find(target)
    if i < 0:
        return seg["dur"] * frac
    v = seg["dur"] * frac
    for p, st in pos:
        if p <= i:
            v = st
        else:
            break
    return v


# ----------------------------------------------------------------------------- background / chrome
def _bg_image():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = xx / W, yy / H
    c0 = np.array([6, 11, 22], dtype=np.float32)
    c1 = np.array([12, 23, 43], dtype=np.float32)
    arr = c0[None, None, :] * (1 - v[..., None]) + c1[None, None, :] * v[..., None]
    glows = [(0.86, 0.12, 0.27, 0.34, (46, 142, 160), 0.22),
             (0.08, 0.95, 0.32, 0.34, (175, 52, 66), 0.15),
             (0.50, 0.48, 0.58, 0.55, (42, 70, 128), 0.14)]
    for cx, cy, sx, sy, col, strength in glows:
        g = np.exp(-(((u - cx) ** 2) / (2 * sx * sx) + ((v - cy) ** 2) / (2 * sy * sy)))
        arr += g[..., None] * np.array(col, dtype=np.float32) * strength
    # soft vignette + darker footer for captions
    vig = 1 - 0.30 * np.clip(((u - 0.5) ** 2 + (v - 0.5) ** 2) * 1.6, 0, 1)
    arr *= vig[..., None]
    footer = np.clip((v - 0.80) / 0.20, 0, 1) ** 1.4 * 0.36
    arr *= (1 - footer[..., None])
    rng = np.random.default_rng(42)
    arr += rng.normal(0, 1.1, (H, W, 1)).astype(np.float32)
    im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    hi = im.resize((W * S, H * S), Image.Resampling.LANCZOS)
    cc = C(hi)
    for gx in range(44, W, 56):
        for gy in range(128, H, 56):
            cc.circle(gx, gy, 1.15, fill=(255, 255, 255, 15))
    return hi


BG = _bg_image()


def draw_chrome(c, seg, t):
    # brand
    c.rect([96, 44, 146, 94], 13, fill=RED_DEEP)
    c.text(121, 69, "npm", 23, "monob", WHITE, anchor="mm")
    c.text(162, 53, "程序员入门", 31, "bold", INK)
    c.text(162 + textw("程序员入门", 31, "bold") + 18, 58, "05 · 运行环境与包管理", 24, "regular", MUTED)
    # chapter
    c.text(1824, 55, seg["chapter"], 26, "bold", (210, 222, 239), anchor="ra")
    c.circle(1824 - textw(seg["chapter"], 26, "bold") - 18, 73, 5.5, fill=AMBER)
    # progress
    x0, x1, y = 96, 1824, 112
    c.line([(x0, y), (x1, y)], fill=(42, 61, 88), width=3)
    px = x0 + (x1 - x0) * clamp(t / TOTAL)
    if px > x0 + 2:
        c.line([(x0, y), (px, y)], fill=(112, 153, 255), width=3)
        c.circle(px, y, 5.5, fill=(180, 210, 255))


_CAP_CACHE = {}


def _tokenize(s):
    return re.findall(r"[A-Za-z0-9_.:/+\-^@]+|.", s)


def caption_layout(text):
    if text in _CAP_CACHE:
        return _CAP_CACHE[text]
    for size in (40, 38, 36, 34, 32, 30):
        maxw = 1700
        lines, cur = [], ""
        for tok in _tokenize(text):
            cand = cur + tok
            if textw(cand, size, "bold") <= maxw or not cur:
                cur = cand
            elif tok in "，。：；？！、）」』.,:;?!)]":
                cur = cand
            else:
                lines.append(cur)
                cur = tok.lstrip()
        if cur:
            lines.append(cur)
        if len(lines) <= 2:
            _CAP_CACHE[text] = (size, lines)
            return size, lines
    _CAP_CACHE[text] = (30, lines)
    return 30, lines


def draw_caption(c, seg, lt):
    dur = seg["dur"]
    if lt > dur + 0.28:
        return
    a = clamp((lt + 0.02) / 0.12) * clamp((dur + 0.28 - lt) / 0.16)
    if a <= 0:
        return
    size, lines = caption_layout(seg["display"])
    lh = size * 1.32
    total_h = lh * len(lines)
    y0 = 1072 - total_h + 4
    # subtle backdrop for readability
    widest = max(textw(l, size, "bold") for l in lines)
    c.rect([W / 2 - widest / 2 - 34, y0 - 12, W / 2 + widest / 2 + 34, y0 + total_h + 4],
           22, fill=(5, 10, 20, int(150 * a)))
    for i, line in enumerate(lines):
        yy = y0 + i * lh + lh / 2
        c.text(W / 2 + 2, yy + 3, line, size, "bold", (0, 0, 0), anchor="mm", alpha=0.6 * a)
        c.text(W / 2, yy, line, size, "bold", (246, 249, 255), anchor="mm", alpha=a)


# ----------------------------------------------------------------------------- reusable pieces
def tile(c, x, y, w, h, name, accent=BLUE, highlight=False, alpha=1.0, fs=15.0):
    if alpha <= 0:
        return
    if highlight:
        c.rect([x, y, x + w, y + h], 9, fill=A((69, 29, 33), alpha), outline=A(RED, alpha), width=2.2)
    else:
        c.rect([x, y, x + w, y + h], 9, fill=A((24, 40, 63), alpha), outline=A((45, 67, 96), alpha), width=1.2)
    c.rect([x + 8, y + 8, x + 8 + max(11, w * 0.25), y + 11], 2.5, fill=A(accent, alpha))
    label = name if len(name) <= 12 else name[:11] + "…"
    c.text(x + w / 2, y + h * 0.60, label, fs, "regular",
           (255, 232, 232) if highlight else (225, 235, 250), anchor="mm", alpha=alpha)


SORTED_PKGS = ["accepts", "body-parser", "bytes", "call-bind-apply-helpers", "call-bound",
               "content-disposition", "content-type", "cookie", "cookie-signature", "debug", "depd",
               "dunder-proto", "ee-first", "encodeurl", "es-define-property", "es-errors",
               "es-object-atoms", "escape-html", "etag", "express", "finalhandler", "forwarded",
               "fresh", "function-bind", "get-intrinsic", "get-proto", "gopd", "has-symbols", "hasown",
               "http-errors", "iconv-lite", "inherits", "ipaddr.js", "is-promise", "math-intrinsics",
               "media-typer", "merge-descriptors", "mime-db", "mime-types", "ms", "negotiator",
               "object-inspect", "on-finished", "once", "parseurl", "path-to-regexp", "proxy-addr",
               "qs", "range-parser", "raw-body", "router", "safer-buffer", "send", "serve-static",
               "setprototypeof", "side-channel", "side-channel-list", "side-channel-map",
               "side-channel-weakmap", "statuses", "toidentifier", "type-is", "unpipe", "vary", "wrappy"]
ACCENTS = [BLUE, TEAL, GREEN, PURPLE, AMBER]


def node_modules_grid(c, gx, gy, gw, gh, lt, burst_t, alpha=1.0, cols=13, show_all=False):
    """65-tile node_modules grid. Before burst_t, one large express card is shown."""
    gap = 4
    tw = (gw - (cols - 1) * gap) / cols
    th = (gh - 4 * gap) / 5
    if not show_all and lt < burst_t:
        # single express card
        bw, bh = 246, 104
        bx, by = gx + gw / 2 - bw / 2, gy + gh / 2 - bh / 2
        a = app(lt, 0.45, 0.35) * alpha
        if a > 0:
            c.rect([bx, by, bx + bw, by + bh], 18, fill=A((60, 27, 33), a), outline=A(RED, a), width=2.4)
            c.text(bx + bw / 2, by + bh / 2 - 2, "express", 44, "monob", (255, 236, 236), anchor="mm", alpha=a)
            c.text(bx + bw / 2, by - 36, "你只装了 1 个", 25, "regular", MUTED, anchor="mm", alpha=a)
        return
    for i, name in enumerate(SORTED_PKGS):
        col, row = i % cols, i // cols
        x = gx + col * (tw + gap)
        y = gy + row * (th + gap)
        if show_all:
            a = alpha
        else:
            appear = burst_t + i * 0.008
            a = alpha * clamp((lt - appear) / 0.14)
        tile(c, x, y, tw, th, name, accent=ACCENTS[i % len(ACCENTS)], highlight=(name == "express"),
             alpha=a, fs=14.5)


def mini_package(c, x, y, w, h, name, color, alpha=1.0, fs=26, sub=None):
    if alpha <= 0:
        return
    c.rect([x, y, x + w, y + h], 16, fill=A((15, 27, 45), alpha), outline=A((48, 72, 102), alpha), width=1.4)
    c.rect([x + 14, y + 14, x + 24, y + h - 14], 4, fill=A(color, alpha))
    c.text(x + 40, y + h / 2 - (7 if sub else 0), name, fs, "monob", INK, anchor="lm", alpha=alpha)
    if sub:
        c.text(x + 40, y + h - 24, sub, 19, "regular", MUTED, anchor="lm", alpha=alpha)


def draw_label(c, x, y, text, color=MUTED, size=23, alpha=1.0, anchor="la"):
    c.text(x, y, text, size, "regular", color, anchor=anchor, alpha=alpha)


def manifest_lines(express=False):
    if express:
        return ["{", '  "name": "demo",', '  "version": "1.0.0",', '  "scripts": {',
                '    "start": "node app.js"', "  },", '  "dependencies": {',
                '    "express": "^5.3.0"', "  }", "}"]
    return ["{", '  "name": "demo",', '  "version": "1.0.0",', '  "scripts": {',
            '    "start": "node app.js"', "  },", '  "dependencies": {}', "}"]


def manifest_card(c, x, y, w, express=False, size=32, lh=46, alpha=1.0, hl=None,
                  badge_text="清单", badge_color=AMBER):
    lines = manifest_lines(express)
    header = 70
    top = y + header + 20
    h = header + 20 + len(lines) * lh + 16
    panel(c, [x, y, x + w, y + h], fill=PANEL, radius=22, alpha=alpha)
    c.line([(x + 2, y + header), (x + w - 2, y + header)], fill=A((37, 54, 80), alpha), width=1.2)
    c.rect([x + 26, y + 18, x + 58, y + 52], 8, fill=A((37, 54, 78), alpha),
           outline=A((75, 99, 130), alpha), width=1.2)
    c.text(x + 42, y + 35, "{}", 17, "mono", AMBER, anchor="mm", alpha=alpha)
    c.text(x + 74, y + 20, "package.json", 28, "mono", INK, alpha=alpha)
    if badge_text:
        bw = textw(badge_text, 22, "bold") + 28
        chip(c, x + w - 22 - bw, y + 17, badge_text, 22, badge_color, (46, 38, 23),
             border=(110, 88, 48), alpha=alpha)
    boxes = []
    for i, line in enumerate(lines):
        yy = top + i * lh
        boxes.append((x + 22, yy, x + w - 22, yy + lh - 4))
        if hl and i in hl:
            col, a = hl[i]
            c.rect([x + 20, yy - 2, x + w - 20, yy + lh - 5], 10, fill=A(col, a * alpha),
                   outline=A(col, min(0.65, a * 2.5) * alpha), width=1.5)
        c.text(x + 32, yy, line, size, "mono", INK, alpha=alpha)
    return {"y": y, "h": h, "top": top, "boxes": boxes, "x": x, "w": w}


def highlight_substr(c, x, y, line, sub, size, color, alpha=1.0, mono=True, family=None):
    i = line.find(sub)
    if i < 0:
        return None
    fam = family or ("mono" if mono else "bold")
    sx = x + textw(line[:i], size, fam)
    sw = textw(sub, size, fam)
    c.rect([sx - 4, y - 2, sx + sw + 4, y + size * 1.36], 8, fill=A(color, 0.13 * alpha),
           outline=A(color, 0.55 * alpha), width=1.5)
    return sx, sw


# ----------------------------------------------------------------------------- scenes 1-5
def scene_hook(c, seg, lt, slot):
    d = seg["dur"]
    t_how = cue(seg, "怎么", 0.57)
    t_65 = cue(seg, "65个", 0.71)
    # left terminal
    tx, ty, tw, th = 88, 176, 760, 376
    px, py = draw_terminal(c, tx, ty, tw, th, "终端 · demo")
    prompt = "PS demo> "
    cmd = "npm install express"
    n = int(len(cmd) * prog(lt, 0.10, max(0.5, cue(seg, "express", 0.4) + 0.25 - 0.10)))
    c.text(px, py + 8, prompt, 40, "mono", GREEN)
    c.text(px + textw(prompt, 40, "mono"), py + 8, cmd[:n], 40, "mono", (233, 243, 255))
    if n < len(cmd) and int(lt * 2.2) % 2 == 0:
        cw = textw(prompt + cmd[:n], 40, "mono")
        c.rect([px + cw + 4, py + 14, px + cw + 18, py + 54], 2, fill=(220, 235, 250))
    if lt >= cue(seg, "express", 0.4) + 0.35:
        a = app(lt, cue(seg, "express", 0.4) + 0.35, 0.3)
        c.text(px, py + 100, "added 65 packages in 4s", 35, "mono", (139, 224, 164), alpha=a)
    # left-bottom question
    qa = app(lt, t_65 - 0.05, 0.4)
    c.rect([88, 610, 848, 806], 24, fill=A((18, 30, 49), qa), outline=A((52, 78, 109), qa), width=1.5)
    c.text(126, 640, "这 65 个包，从哪来？", 48, "bold", INK, alpha=qa)
    c.text(126, 722, "先别记命令，顺着一次安装看一遍。", 28, "regular", MUTED, alpha=qa)
    # right panel
    bx0, by0, bx1, by1 = 900, 150, 1812, 852
    panel(c, [bx0, by0, bx1, by1], radius=28)
    c.text(bx0 + 36, by0 + 26, "node_modules", 36, "monob", INK)
    c.text(bx0 + 36, by0 + 78, "项目里的本地仓库", 23, "regular", MUTED)
    # count
    if lt < t_how:
        num, numcol = "1", MUTED
    elif lt < t_65:
        k = ease_out(prog(lt, t_how, max(0.25, t_65 - t_how)))
        num, numcol = str(int(round(1 + 64 * k))), AMBER
    else:
        num, numcol = "65", AMBER
    c.text(bx1 - 36, by0 + 32, num, 62, "bold", numcol, anchor="ra")
    c.text(bx1 - 36, by0 + 98, "个包", 24, "bold", MUTED, anchor="ra")
    gx, gy, gw, gh = bx0 + 36, by0 + 134, bx1 - bx0 - 72, 310
    node_modules_grid(c, gx, gy, gw, gh, lt, t_how)
    # bottom summary row
    a = app(lt, t_65 + 0.1, 0.35)
    if a > 0:
        y = 738
        c.text(bx0 + 38, y, "1 个 express", 44, "monob", INK, alpha=a)
        ax0 = bx0 + 38 + textw("1 个 express", 44, "monob") + 30
        arrow(c, (ax0, y + 29), (ax0 + 122, y + 29), AMBER, width=5, head=17, alpha=a)
        c.text(ax0 + 148, y, "65 个包", 44, "bold", AMBER, alpha=a)
        c.text(bx1 - 36, y + 12, "还多出 64 个", 27, "regular", MUTED, anchor="ra", alpha=a)


def scene_task(c, seg, lt, slot):
    c.text(110, 146, "你想让程序接住一个网页请求", 62, "bold", INK)
    c.text(114, 232, "浏览器把请求送过来，接下来呢？", 29, "regular", MUTED)
    # browser
    bx, by, bw, bh = 110, 330, 540, 186
    panel(c, [bx, by, bx + bw, by + bh], fill=(16, 27, 44), radius=22)
    for i, col in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        c.circle(bx + 26 + i * 22, by + 24, 5.5, fill=col)
    c.rect([bx + 112, by + 11, bx + bw - 26, by + 40], 14, fill=(25, 39, 60))
    c.text(bx + bw / 2, by + 26, "localhost:3000", 21, "mono", MUTED, anchor="mm")
    c.text(bx + 32, by + 68, "浏览器", 26, "bold", MUTED)
    chip(c, bx + 32, by + 112, "GET", 28, (11, 38, 45), (87, 215, 224), family="monob", padx=16, pady=6)
    c.text(bx + 160, by + 118, "/", 43, "mono", TEAL)
    # app
    ax, aw = 850, 966
    panel(c, [ax, by, ax + aw, by + bh], fill=(16, 27, 44), radius=22)
    c.text(ax + 34, by + 22, "app.js", 31, "mono", INK)
    c.text(ax + 34 + textw("app.js", 31, "mono") + 22, by + 26, "你的程序", 25, "regular", MUTED)
    c.circle(ax + 96, by + 118, 40, fill=(39, 31, 22), outline=AMBER, width=2)
    c.text(ax + 96, by + 116, "?", 56, "bold", AMBER, anchor="mm")
    c.text(ax + 166, by + 88, "请求到了。然后怎么回？", 42, "bold", INK)
    c.text(ax + 166, by + 144, "自己从零写？还是找现成的？", 27, "regular", MUTED)
    arrow(c, (650, 423), (822, 423), TEAL, width=5, head=17, progress=ease_out(prog(lt, 0.3, 0.6)))
    c.text(734, 386, "GET /", 26, "mono", TEAL, anchor="mm")
    # three task cards
    cues = [cue(seg, "服务器", 0.43), cue(seg, "网址", 0.53), cue(seg, "返回", 0.66)]
    cards = [("01", "服务器", "接住请求", TEAL),
             ("02", "网址解析", "看懂它要什么", AMBER),
             ("03", "返回文件", "把结果送回去", PURPLE)]
    for i, ((num, title, desc, col), t0) in enumerate(zip(cards, cues)):
        k = app(lt, t0 - 0.05, 0.38)
        if k <= 0:
            continue
        x = 110 + i * 566
        y = 555 + (1 - k) * 26
        w = 534
        panel(c, [x, y, x + w, y + 284], fill=(18, 30, 49), border=(48, 71, 100), radius=24, alpha=k)
        c.text(x + 30, y + 24, num, 26, "monob", col, alpha=k)
        c.line([(x + 84, y + 40), (x + w - 30, y + 40)], fill=A((46, 68, 97), k), width=1.2)
        c.text(x + 30, y + 68, title, 48, "bold", INK, alpha=k)
        c.text(x + 32, y + 152, desc, 31, "regular", MUTED, alpha=k)
        c.text(x + w - 32, y + 200, "自己写？", 30, "bold", col, anchor="ra", alpha=k)
        c.circle(x + w - 66, y + 220, 34, outline=A(col, 0.6 * k), width=2.5)
        c.text(x + w - 66, y + 218, "?", 42, "bold", col, anchor="mm", alpha=k)
    a = app(lt, cue(seg, "自己写", 0.86), 0.35)
    if a > 0:
        txt = "全都要自己写？"
        ww = textw(txt, 30, "bold") + 32
        chip(c, 1800 - ww, 184, txt, 30, AMBER, (52, 41, 22), border=(115, 89, 42), alpha=a)


def scene_packages(c, seg, lt, slot):
    size = 62
    c.text(110, 148, "别人写好的积木，", size, "bold", INK)
    x = 110 + textw("别人写好的积木，", size, "bold")
    c.text(x, 148, "就叫「包」", size, "bold", AMBER)
    c.text(114, 236, "你只要拿来用，不用从零造一遍。", 29, "regular", MUTED)
    packs = [("express", "接收网页请求", RED, 0.42),
             ("dayjs", "处理日期和时间", BLUE, 1.0),
             ("chalk", "给终端文字上色", AMBER, 1.75),
             ("lodash", "常用工具函数", PURPLE, 2.35)]
    for i, (name, desc, col, t0) in enumerate(packs):
        k = app(lt, t0, 0.4)
        if k <= 0:
            continue
        x0 = 110 + (i % 2) * 880
        y0 = 292 + (i // 2) * 252 + (1 - k) * 20
        w, h = 820, 222
        panel(c, [x0, y0, x0 + w, y0 + h], fill=(18, 30, 49), border=(48, 72, 102), radius=24, alpha=k)
        c.rect([x0 + 28, y0 + 42, x0 + 134, y0 + 148], 22, fill=A((29, 34, 51), k), outline=A(col, k), width=2)
        c.text(x0 + 81, y0 + 95, "包", 46, "bold", col, anchor="mm", alpha=k)
        c.text(x0 + 166, y0 + 46, name, 58, "monob", INK, alpha=k)
        c.text(x0 + 168, y0 + 128, desc, 32, "regular", MUTED, alpha=k)
        c.text(x0 + w - 28, y0 + 26, f"0{i+1}", 23, "monob", A(col, 0.85), alpha=k, anchor="ra")
    # highlight the word 包 after it is named
    t_name = cue(seg, "包", 0.85)
    a = app(lt, t_name, 0.25)
    if a > 0:
        xw = 110 + textw("别人写好的积木，就叫", size, "bold") + 6
        ww = textw("「包」", size, "bold")
        c.rect([xw, 150, xw + ww, 150 + size * 1.42], 16, fill=A(AMBER, 0.10 * a), outline=A(AMBER, 0.55 * a), width=2)
    a2 = app(lt, 0.75, 0.4)
    if a2 > 0:
        txt = "现成的代码  +  用法说明"
        c.text(W / 2, 826, txt, 33, "bold", (205, 219, 238), anchor="mm", alpha=a2)


def scene_where(c, seg, lt, slot):
    c.text(110, 148, "包在哪儿？又怎么到你电脑上？", 62, "bold", INK)
    c.text(114, 236, "一个在远处，一个在眼前。中间还缺一步。", 29, "regular", MUTED)
    ka = app(lt, 0.15, 0.45)
    # left = your computer
    lx, ly, lw, lh = 100, 310, 610, 500
    panel(c, [lx, ly, lx + lw, ly + lh], fill=(17, 28, 46), radius=26, alpha=ka)
    c.text(lx + 32, ly + 26, "你的电脑", 36, "bold", INK, alpha=ka)
    chip(c, lx + lw - 88, ly + 28, "本地", 23, TEAL, (17, 46, 56), border=(43, 105, 117), alpha=ka, center=True)
    # folder
    c.rect([lx + 34, ly + 110, lx + lw - 34, ly + 462], 18, fill=(12, 21, 36), outline=(40, 62, 91), width=1.4)
    c.text(lx + 56, ly + 128, "demo/", 30, "monob", MUTED)
    c.text(lx + 56, ly + 192, "app.js", 30, "monob", INK)
    c.rect([lx + 56, ly + 252, lx + lw - 56, ly + 422], 16, fill=(14, 25, 41), outline=(76, 96, 123), width=1.4)
    for (x0, y0, x1, y1) in [(lx + 56, ly + 252, lx + lw - 56, ly + 252), (lx + 56, ly + 422, lx + lw - 56, ly + 422),
                             (lx + 56, ly + 252, lx + 56, ly + 422), (lx + lw - 56, ly + 252, lx + lw - 56, ly + 422)]:
        dashed(c, x0, y0, x1, y1, color=(86, 108, 138), width=2, dash=9, gap=7)
    c.text(lx + lw / 2, ly + 314, "node_modules", 30, "monob", (140, 157, 183), anchor="mm")
    c.text(lx + lw / 2, ly + 370, "还没有包", 30, "regular", DIM, anchor="mm")
    # right = registry
    rx, ry, rw, rh = 1210, 310, 610, 500
    ka2 = app(lt, 0.4, 0.45)
    panel(c, [rx, ry, rx + rw, ry + rh], fill=(17, 28, 46), radius=26, alpha=ka2)
    c.text(rx + 32, ry + 26, "registry", 36, "monob", INK, alpha=ka2)
    chip(c, rx + 32 + textw("registry", 36, "monob") + 18, ry + 26, "软件源", 23, AMBER, (51, 41, 23),
         border=(112, 88, 44), alpha=ka2)
    c.text(rx + rw - 32, ry + 34, "包的公共仓库", 24, "regular", MUTED, anchor="ra", alpha=ka2)
    names = [("express", RED), ("dayjs", BLUE), ("chalk", AMBER), ("lodash", PURPLE),
             ("debug", TEAL), ("cookie", GREEN), ("qs", BLUE), ("ms", PURPLE)]
    for i, (nm, col) in enumerate(names):
        col_i, row_i = i % 4, i // 4
        x0 = rx + 36 + col_i * 138
        y0 = ry + 118 + row_i * 166
        k = ka2 * (0.55 + 0.45 * app(lt, 0.55 + i * 0.06, 0.25))
        c.rect([x0, y0, x0 + 122, y0 + 132], 16, fill=A((16, 27, 44), k), outline=A((47, 69, 98), k), width=1.3)
        c.rect([x0 + 16, y0 + 18, x0 + 26, y0 + 46], 4, fill=A(col, k))
        c.text(x0 + 62, y0 + 88, nm, 24 if len(nm) < 7 else 20, "monob", (225, 235, 250), anchor="mm", alpha=k)
        c.line([(rx + 26, ry + 114 + row_i * 166 + 152), (rx + rw - 26, ry + 114 + row_i * 166 + 152)],
               fill=A((38, 58, 86), k), width=2)
    # middle: question path
    t_how = cue(seg, "怎么到", 0.72)
    ma = app(lt, cue(seg, "在哪儿", 0.5), 0.35)
    if ma > 0:
        cy = 452
        c.circle(960, cy, 70, fill=(25, 34, 49), outline=A(AMBER, 0.75 * ma), width=2.5)
        pulse = 1 + 0.04 * math.sin(lt * 4.0)
        c.text(960, cy - 2, "?", int(102 * pulse), "bold", AMBER, anchor="mm", alpha=ma)
    if lt > t_how:
        k = app(lt, t_how, 0.35)
        py = 570
        dashed(c, 760, py, 1180, py, color=A(TEAL, 0.8 * k), width=3.5, dash=13, gap=10, phase=lt * 30)
        arrow(c, (800, py), (758, py), TEAL, width=4.5, head=16, alpha=k)
        for j in range(3):
            u = (lt * 0.20 + j / 3) % 1
            x = 1170 - u * 380
            c.circle(x, py, 7, fill=A(TEAL, 0.95 * k * (0.4 + 0.6 * math.sin(math.pi * u))))
        c.text(960, py + 36, "包要跨过这一步", 26, "bold", (191, 208, 228), anchor="ma", alpha=k)


def scene_npm_role(c, seg, lt, slot):
    c.text(110, 148, "npm：你项目的采购员", 62, "bold", INK)
    c.text(114, 236, "包在 registry，项目在本地，中间得有人跑腿。", 29, "regular", MUTED)
    # left and right cards
    ka = app(lt, 0.12, 0.42)
    lx, ly, lw, lh = 100, 400, 390, 292
    panel(c, [lx, ly, lx + lw, ly + lh], fill=(17, 28, 46), radius=24, alpha=ka)
    c.text(lx + 30, ly + 26, "你的项目", 35, "bold", INK, alpha=ka)
    c.text(lx + 30, ly + 88, "demo/", 30, "monob", MUTED, alpha=ka)
    c.text(lx + 30, ly + 138, "app.js", 30, "monob", INK, alpha=ka)
    c.rect([lx + 30, ly + 196, lx + lw - 30, ly + 254], 14, fill=A((14, 24, 40), ka), outline=A((45, 66, 95), ka), width=1.2)
    c.text(lx + lw / 2, ly + 225, "想要一个 express", 24, "regular", (194, 209, 230), anchor="mm", alpha=ka)
    rx, ry, rw, rh = 1430, 400, 390, 292
    panel(c, [rx, ry, rx + rw, ry + rh], fill=(17, 28, 46), radius=24, alpha=ka)
    c.text(rx + 30, ry + 26, "registry", 35, "monob", INK, alpha=ka)
    c.text(rx + 30, ry + 88, "软件源", 26, "regular", MUTED, alpha=ka)
    for i, (nm, col) in enumerate([("express", RED), ("dayjs", BLUE), ("chalk", AMBER), ("lodash", PURPLE)]):
        x0 = rx + 28 + (i % 2) * 172
        y0 = ry + 138 + (i // 2) * 68
        c.rect([x0, y0, x0 + 160, y0 + 54], 12, fill=A((15, 26, 43), ka), outline=A((45, 67, 96), ka), width=1.2)
        c.text(x0 + 16, y0 + 27, nm, 24, "monob", col if nm != "express" else (255, 190, 190), anchor="lm", alpha=ka)
    # npm badge appears
    t_npm = cue(seg, "npm", 0.1)
    k = app(lt, max(0.35, t_npm - 0.15), 0.42)
    if k > 0:
        bw, bh = 400, 260
        bx = 960 - bw / 2
        by = 420
        panel(c, [bx, by, bx + bw, by + bh], fill=(54, 27, 33), border=(190, 62, 63), radius=34, alpha=k)
        c.text(960, by + 108, "npm", 104, "monob", (255, 234, 234), anchor="mm", alpha=k)
        c.text(960, by + 196, "项目采购员", 32, "bold", (255, 212, 212), anchor="mm", alpha=k)
    # node chip
    tn = cue(seg, "Node", 0.38)
    na = app(lt, max(0.1, tn - 0.15), 0.35)
    if na > 0:
        chip(c, 960, 296 + (1 - na) * 8, "Node.js 自带", 28, (10, 29, 20), (52, 97, 56),
             border=(92, 157, 96), center=True, alpha=na)
        c.line([(960, 296 + 54), (960, 420)], fill=A((92, 157, 96), 0.75 * na), width=2.5)
    # arrows
    a1 = app(lt, max(0.5, t_npm + 0.4), 0.4)
    if a1 > 0:
        arrow(c, (500, 515), (744, 515), TEAL, width=5, head=17, alpha=a1, progress=0.2 + 0.8 * a1)
        c.text(622, 480, "我要包", 24, "bold", TEAL, anchor="mm", alpha=a1)
    a2 = app(lt, max(0.9, t_npm + 0.8), 0.45)
    if a2 > 0:
        arrow(c, (1172, 515), (1424, 515), AMBER, width=5, head=17, alpha=a2, progress=0.2 + 0.8 * a2)
        c.text(1298, 480, "去拿包", 24, "bold", AMBER, anchor="mm", alpha=a2)
    # "also a package manager" small annotation
    pa = app(lt, cue(seg, "包管理器", 0.62), 0.35)
    if pa > 0:
        c.text(960, 728, "包管理器  =  管理包的软件", 30, "bold", (201, 217, 237), anchor="mm", alpha=pa)
    ta = app(lt, cue(seg, "采购员", 0.85), 0.35)
    if ta > 0:
        c.circle(886, 843, 5, fill=A(AMBER, ta))
        c.text(960, 844, "对项目来说，它就像采购员", 30, "regular", AMBER, anchor="mm", alpha=ta)


def scene_init(c, seg, lt, slot):
    c.text(110, 148, "先给项目列一张采购清单", 62, "bold", INK)
    c.text(114, 236, "npm init 会给项目建一份 package.json。", 29, "regular", MUTED)
    tx, ty, tw, th = 96, 346, 790, 366
    x, y = draw_terminal(c, tx, ty, tw, th, "终端 · demo")
    prompt = "PS demo> "
    cmd = "npm init -y"
    t0 = cue(seg, "npm", 0.35) - 0.25
    t1 = cue(seg, "init", 0.47) + 0.25
    n = int(len(cmd) * prog(lt, t0, max(0.45, t1 - t0)))
    c.text(x, y + 8, prompt, 44, "mono", GREEN)
    c.text(x + textw(prompt, 44, "mono"), y + 8, cmd[:n], 44, "mono", INK)
    if n < len(cmd) and int(lt * 2.2) % 2 == 0:
        cw = textw(prompt + cmd[:n], 44, "mono")
        c.rect([x + cw + 4, y + 14, x + cw + 17, y + 56], 2, fill=(220, 235, 250))
    if lt >= t1 + 0.12:
        a = app(lt, t1 + 0.12, 0.3)
        c.rect([x, y + 93, x + 690, y + 160], 14, fill=A((18, 38, 31), a),
               outline=A((53, 100, 72), a), width=1.3)
        check_mark(c, x + 34, y + 127, 24, GREEN, width=4, alpha=a)
        c.text(x + 70, y + 108, "已生成 package.json", 31, "regular", (182, 236, 198), alpha=a)
    # generation arrow
    t_file = cue(seg, "package", 0.72) - 0.2
    ka = app(lt, t_file - 0.1, 0.35)
    if ka > 0:
        arrow(c, (900, 458), (992, 458), TEAL, width=4.5, head=16, alpha=ka)
        c.text(944, 428, "生成", 23, "bold", TEAL, anchor="mm", alpha=ka)
        data = manifest_card(c, 1000, 270, 800, express=False, size=29, lh=42,
                             alpha=app(lt, t_file, 0.4))
        # subtle hint that this is the list the rest of the story revolves around
        c.text(1040, data["y"] + data["h"] + 30, "清单 = 项目需要什么 + 怎么启动", 29,
               "regular", (183, 201, 224), alpha=app(lt, t_file + 0.35, 0.4))
    c.text(120, 754, "这张清单，后面还要用很多次。", 27, "regular", MUTED, alpha=app(lt, 1.0, 0.4))


def scene_manifest_intro(c, seg, lt, slot):
    c.text(110, 148, "打开清单，看两个位置", 62, "bold", INK)
    c.text(114, 236, "别被花括号吓到，只找两个关键字。", 29, "regular", MUTED)
    t_deps = cue(seg, "项目", 0.25)
    t_scripts = cue(seg, "启动", 0.58)
    hl = {}
    if lt >= t_deps:
        hl[6] = (AMBER, 0.15)
    if lt >= t_scripts:
        hl[3] = (TEAL, 0.11); hl[4] = (TEAL, 0.11); hl[5] = (TEAL, 0.11)
    data = manifest_card(c, 420, 288, 1060, express=False, size=38, lh=54, hl=hl)
    boxes = data["boxes"]
    # dependencies callout (left)
    a = app(lt, t_deps, 0.35)
    if a > 0:
        cy = (boxes[6][1] + boxes[6][3]) / 2
        c.rect([96, cy - 42, 398, cy + 42], 20, fill=A((48, 39, 22), a),
               outline=A((125, 98, 45), a), width=1.5)
        c.text(122, cy - 20, "项目需要哪些包", 30, "bold", AMBER, alpha=a)
        arrow(c, (396, cy), (418, cy), AMBER, width=3.5, head=12, alpha=a)
    # scripts callout (right)
    a = app(lt, t_scripts, 0.35)
    if a > 0:
        cy = (boxes[4][1] + boxes[4][3]) / 2
        c.rect([1502, cy - 50, 1822, cy + 50], 20, fill=A((15, 43, 50), a),
               outline=A((48, 120, 132), a), width=1.5)
        c.text(1524, cy - 34, "启动时", 28, "bold", TEAL, alpha=a)
        c.text(1524, cy + 4, "执行什么命令", 28, "bold", TEAL, alpha=a)
        arrow(c, (1500, cy), (1482, cy), TEAL, width=3.5, head=12, alpha=a)


def scene_install_cmd(c, seg, lt, slot):
    c.text(110, 148, "第二步：让 npm 去采购", 62, "bold", INK)
    c.text(114, 236, "在终端里，写下你要的包名。", 29, "regular", MUTED)
    tx, ty, tw, th = 120, 348, 1680, 356
    x, y = draw_terminal(c, tx, ty, tw, th, "终端 · demo")
    prompt = "PS demo> "
    cmd = "npm install express"
    split = len("npm install ")
    t0 = cue(seg, "npm", 0.52) - 0.3
    t1 = cue(seg, "express", 0.74) + 0.42
    n = int(len(cmd) * prog(lt, t0, max(0.5, t1 - t0)))
    fs = 48
    c.text(x, y + 12, prompt, fs, "mono", GREEN)
    px = x + textw(prompt, fs, "mono")
    part1 = cmd[:min(n, split)]
    c.text(px, y + 12, part1, fs, "mono", INK)
    if n > split:
        c.text(px + textw(part1, fs, "mono"), y + 12, cmd[split:n], fs, "mono", AMBER)
    if n < len(cmd) and int(lt * 2.4) % 2 == 0:
        cw = textw(prompt + cmd[:n], fs, "mono")
        c.rect([x + cw + 5, y + 20, x + cw + 21, y + 72], 2, fill=(225, 237, 252))
    if n >= len(cmd):
        a = app(lt, t1 - 0.1, 0.3)
        ex = px + textw("npm install ", fs, "mono")
        c.rect([ex - 3, y + 74, ex + textw("express", fs, "mono") + 3, y + 78], 2, fill=A(AMBER, 0.8 * a))
    # "what is npm doing now" strip
    a = app(lt, t1 + 0.05, 0.35)
    if a > 0:
        chip(c, 160, 754, "express", 32, (255, 238, 238), (63, 28, 33), border=(162, 61, 64),
             family="monob", padx=18, pady=10, alpha=a)
        c.text(342, 764, "npm 收到：去 registry，找这个包。", 31, "regular", (190, 208, 230), alpha=a)
        for j in range(3):
            ph = (lt * 1.2 + j * 0.22) % 1
            c.circle(930 + j * 20, 783, 5.5, fill=A(TEAL, a * (0.25 + 0.75 * ph)))


def scene_install_flow(c, seg, lt, slot):
    c.text(110, 148, "npm 的采购路线", 62, "bold", INK)
    c.text(114, 236, "去软件源找到它，再把代码搬进你的项目。", 29, "regular", MUTED)
    t_starts = cue(seg, "立刻", 0.12)
    t_find = cue(seg, "找到", 0.36)
    t_expr = cue(seg, "express", 0.42)
    t_move = cue(seg, "搬进", 0.62) - 0.28
    t_land = cue(seg, "node", 0.75)
    # registry panel
    lx, ly, lw, lh = 90, 300, 480, 390
    panel(c, [lx, ly, lx + lw, ly + lh], fill=(17, 28, 46), radius=24)
    c.text(lx + 28, ly + 20, "registry", 36, "monob", INK)
    chip(c, lx + 28 + textw("registry", 36, "monob") + 14, ly + 21, "软件源", 22, AMBER,
         (51, 41, 23), border=(112, 88, 44), padx=12, pady=6)
    packs = [("express", RED), ("dayjs", BLUE), ("chalk", AMBER), ("lodash", PURPLE)]
    boxes = {}
    for i, (nm, col) in enumerate(packs):
        x0 = lx + 30 + (i % 2) * 220
        y0 = ly + 88 + (i // 2) * 108
        mini_package(c, x0, y0, 205, 92, nm, col, fs=28)
        boxes[nm] = (x0, y0, 205, 92)
    # highlight express in registry while it is being found
    if lt >= t_find:
        bx, by, bw, bh = boxes["express"]
        pulse = 0.55 + 0.45 * math.sin(lt * 5.0) ** 2
        c.rect([bx - 3, by - 3, bx + bw + 3, by + bh + 3], 17, outline=A(AMBER, pulse), width=3)
        c.text(lx + lw / 2, ly + lh - 26, "找到：express", 24, "bold", AMBER, anchor="mm")
    # your project panel
    rx, ry, rw, rh = 1360, 300, 470, 390
    panel(c, [rx, ry, rx + rw, ry + rh], fill=(17, 28, 46), radius=24)
    c.text(rx + 28, ry + 20, "你的项目", 36, "bold", INK)
    c.text(rx + rw - 28, ry + 28, "demo/", 24, "mono", MUTED, anchor="ra")
    nmx, nmy, nmw, nmh = rx + 28, ry + 88, rw - 56, rh - 110
    c.rect([nmx, nmy, nmx + nmw, nmy + nmh], 18, fill=(12, 22, 38), outline=(46, 72, 101), width=1.4)
    c.text(nmx + nmw / 2, nmy + 22, "node_modules", 30, "monob", INK, anchor="ma")
    # destination placeholder
    dx0, dy0, dw, dh = 1480, 501, 230, 76
    if lt < t_land:
        for xa, ya, xb, yb in [(dx0, dy0, dx0 + dw, dy0), (dx0 + dw, dy0, dx0 + dw, dy0 + dh),
                                (dx0 + dw, dy0 + dh, dx0, dy0 + dh), (dx0, dy0 + dh, dx0, dy0)]:
            dashed(c, xa, ya, xb, yb, color=(75, 99, 126), width=2, dash=8, gap=7)
        c.text(dx0 + dw / 2, dy0 + 28, "等待 express", 25, "regular", (126, 145, 172), anchor="ma")
    else:
        c.rect([dx0, dy0, dx0 + dw, dy0 + dh], 16, fill=(62, 28, 33), outline=RED, width=2)
        c.text(dx0 + 22, dy0 + 22, "express", 34, "monob", (255, 232, 232), anchor="lm")
        c.text(dx0 + dw - 20, dy0 + 40, "✓", 26, "bold", GREEN, anchor="mm")
    # npm badge
    bx0, by0, bw0, bh0 = 820, 290, 280, 150
    panel(c, [bx0, by0, bx0 + bw0, by0 + bh0], fill=(54, 27, 33), border=(190, 62, 63), radius=28)
    c.text(bx0 + bw0 / 2, by0 + 56, "npm", 78, "monob", (255, 234, 234), anchor="mm")
    c.text(bx0 + bw0 / 2, by0 + 118, "采购员", 25, "bold", (255, 212, 212), anchor="mm")
    # path
    if lt >= t_starts:
        a = app(lt, t_starts, 0.4)
        py = 540
        dashed(c, 592, py, 1340, py, color=A(TEAL, 0.62 * a), width=3.5, dash=13, gap=10, phase=lt * 30)
        arrow(c, (1340, py), (1352, py), TEAL, width=4, head=14, alpha=a)
        c.text(966, py - 38, "下载代码", 24, "bold", TEAL, anchor="mm", alpha=a)
    # express travelling along the path
    if lt >= t_move and lt < t_land:
        p = ease_io(prog(lt, t_move, max(0.3, t_land - t_move)))
        tw, th = 160, 62
        x_t = 590 + (dx0 + dw / 2 - tw / 2 - 590) * p
        y_t = 540 - th / 2 + 2
        c.rect([x_t, y_t, x_t + tw, y_t + th], 14, fill=(62, 28, 33), outline=RED, width=2)
        c.text(x_t + tw / 2, y_t + th / 2 - 2, "express", 28, "monob", (255, 232, 232), anchor="mm")
        # soft trailing dots
        for j in range(3):
            dd = x_t - 24 - j * 20
            if dd > 600:
                c.circle(dd, 540, 5 - j, fill=A(TEAL, 0.45 - j * 0.1))
    if lt >= t_land + 0.05:
        a = app(lt, t_land + 0.05, 0.3)
        check_mark(c, rx + rw - 46, ry + 38, 25, GREEN, width=4.5, alpha=a)
        c.text(rx + rw / 2, nmy + nmh - 40, "代码已经到本地", 25, "bold", GREEN, anchor="mm", alpha=a)
    # a small anchor text for the takeaway
    a2 = app(lt, t_land + 0.5, 0.35)
    if a2 > 0:
        c.text(960, 760, "registry  (远处)     →     node_modules  (你的项目里)", 28, "bold",
               (186, 203, 226), anchor="mm", alpha=a2)


def scene_surprise(c, seg, lt, slot):
    c.text(110, 148, "等等，怎么是 65 个？", 62, "bold", INK)
    c.text(114, 236, "你只点了一个名字，它却带回一群帮手。", 29, "regular", MUTED)
    t_how = cue(seg, "怎么", 0.68)
    t_65 = cue(seg, "65个", 0.78)
    # left ledger
    la = app(lt, 0.15, 0.4)
    c.text(120, 322, "你点的", 28, "bold", MUTED, alpha=la)
    c.text(116, 352, "1", 164, "bold", INK, alpha=la)
    c.text(230, 420, "个 express", 44, "monob", (225, 234, 248), alpha=la)
    c.line([(120, 562), (770, 562)], fill=A((47, 67, 95), la), width=1.5)
    c.text(120, 588, "实际装了", 28, "bold", MUTED, alpha=la)
    if lt < t_how:
        num = 1
    else:
        k = ease_out(prog(lt, t_how, max(0.3, t_65 - t_how - 0.05)))
        num = int(round(1 + 64 * k))
    c.text(116, 608, str(num), 164, "bold", AMBER if num > 1 else INK, alpha=la)
    c.text(116 + max(110, textw(str(num), 164, "bold")) + 12, 676, "个包", 44, "bold",
           AMBER if num > 1 else MUTED, alpha=la)
    if num >= 65:
        a = app(lt, t_65, 0.35)
        chip(c, 120, 804, "多出 64 个", 29, AMBER, (50, 40, 22), border=(115, 88, 43), alpha=a)
    # right grid panel
    px0, py0, px1, py1 = 840, 286, 1812, 862
    panel(c, [px0, py0, px1, py1], radius=26)
    c.text(px0 + 34, py0 + 24, "node_modules", 36, "monob", INK)
    c.text(px0 + 34, py0 + 76, "同一份安装结果", 23, "regular", MUTED)
    c.text(px1 - 34, py0 + 26, str(num), 62, "bold", AMBER if num > 1 else MUTED, anchor="ra")
    c.text(px1 - 34, py0 + 100, "个包", 24, "bold", MUTED, anchor="ra")
    gx, gy, gw, gh = px0 + 34, py0 + 130, px1 - px0 - 68, 310
    node_modules_grid(c, gx, gy, gw, gh, lt, t_how - 0.15)
    # the punch line
    a = app(lt, t_65 + 0.15, 0.35)
    if a > 0:
        c.text(px0 + 34, py1 - 68, "1 个 express", 36, "monob", INK, alpha=a)
        c.text(px0 + 310, py1 - 68, "→", 36, "bold", MUTED, alpha=a)
        c.text(px0 + 380, py1 - 68, "共 65 个包", 40, "bold", AMBER, alpha=a)


def scene_express_deps(c, seg, lt, slot):
    c.text(110, 148, "打开 express 自己的清单", 62, "bold", INK)
    c.text(114, 236, "它也有依赖。看它自己列的清单。", 29, "regular", MUTED)
    # left package card
    lx, ly, lw, lh = 110, 310, 470, 470
    panel(c, [lx, ly, lx + lw, ly + lh], fill=(42, 24, 30), border=(151, 56, 60), radius=28)
    c.text(lx + 36, ly + 34, "express", 80, "monob", (255, 236, 236))
    c.text(lx + 38, ly + 146, "5.3.0", 40, "mono", (241, 178, 178))
    c.line([(lx + 36, ly + 218), (lx + lw - 36, ly + 218)], fill=(102, 53, 60), width=1.4)
    c.text(lx + 36, ly + 248, "它自己的 package.json", 27, "regular", (235, 193, 193))
    c.text(lx + 36, ly + 296, "dependencies：", 31, "mono", (255, 222, 222))
    a = app(lt, cue(seg, "28", 0.72), 0.3)
    c.text(lx + 36, ly + 352, "还有 28 个包", 47, "bold", AMBER, alpha=0.35 + 0.65 * a)
    c.text(lx + 36, ly + 418, "别人写的包，也要用别的包。", 24, "regular", (203, 172, 178))
    # right dependencies panel
    rx, ry, rw, rh = 650, 280, 1170, 590
    panel(c, [rx, ry, rx + rw, ry + rh], fill=(17, 28, 46), radius=26)
    c.text(rx + 30, ry + 22, "express 的直接依赖", 33, "bold", INK)
    chip(c, rx + rw - 28 - (textw("28 个", 29, "bold") + 34), ry + 20, "28 个", 29, AMBER,
         (50, 40, 22), border=(112, 87, 42), alpha=0.25 + 0.75 * a)
    deps = ["accepts", "body-parser", "content-disposition", "content-type", "cookie",
            "cookie-signature", "debug", "depd", "encodeurl", "escape-html", "etag",
            "finalhandler", "fresh", "http-errors", "merge-descriptors", "mime-types",
            "on-finished", "once", "parseurl", "proxy-addr", "qs", "range-parser",
            "router", "send", "serve-static", "statuses", "type-is", "vary"]
    cols, gapx, gapy = 4, 12, 8
    cw = (rw - 60 - (cols - 1) * gapx) / cols
    ch = 46
    t_chip0 = max(0.7, cue(seg, "清单", 0.22) - 0.15)
    for i, nm in enumerate(deps):
        ci, ri = i % cols, i // cols
        x0 = rx + 30 + ci * (cw + gapx)
        y0 = ry + 83 + ri * (ch + gapy)
        a_chip = clamp((lt - (t_chip0 + i * 0.05)) / 0.18)
        if a_chip <= 0:
            continue
        c.rect([x0, y0, x0 + cw, y0 + ch], 12, fill=A((20, 34, 54), a_chip),
               outline=A((49, 72, 102), a_chip), width=1.2)
        c.text(x0 + 16, y0 + ch / 2 - 2, nm, 23, "mono", (224, 235, 250), anchor="lm", alpha=a_chip)
    # count callout
    c.text(rx + rw / 2, ry + rh + 30, "这 28 个，还只是 express 直接点名的数量。", 28, "regular",
           (196, 211, 231), anchor="mm", alpha=app(lt, t_chip0 + 0.8, 0.35))


def scene_tree(c, seg, lt, slot):
    c.text(110, 148, "你要了 1 个，npm 搬回整棵依赖树", 60, "bold", INK)
    c.text(114, 236, "依赖：一个包还要用到的其他包。", 29, "regular", MUTED)
    # left: npm ls excerpt
    tx, ty, tw, th = 96, 300, 1030, 540
    x, y = draw_terminal(c, tx, ty, tw, th, "依赖树 · npm ls 的节选")
    tree_lines = [
        ("express", 0),
        ("├─ accepts", 1), ("│  ├─ mime-types", 2), ("│  └─ negotiator", 2),
        ("├─ body-parser", 1), ("│  ├─ bytes", 2), ("│  └─ qs", 2),
        ("├─ debug", 1), ("│  └─ ms", 2),
        ("├─ router", 1), ("│  ├─ path-to-regexp", 2), ("│  └─ parseurl", 2),
        ("└─ … 另外 53 个包", 1),
    ]
    for i, (line, _dep) in enumerate(tree_lines):
        t0 = 0.35 + i * 0.17
        a = app(lt, t0, 0.2)
        if a <= 0:
            continue
        yy = y + 4 + i * 29
        cut = 0
        while cut < len(line) and line[cut] in "│├└─ ":
            cut += 1
        if i == 0:
            c.text(x, yy, line, 27, "monob", AMBER, alpha=a)
        else:
            c.text(x, yy, line[:cut], 27, "mono", (88, 112, 139), alpha=a)
            c.text(x + textw(line[:cut], 27, "mono"), yy, line[cut:], 27, "mono", (220, 233, 250), alpha=a)
    # right summary panel
    rx, ry, rw, rh = 1170, 300, 650, 540
    panel(c, [rx, ry, rx + rw, ry + rh], fill=(18, 30, 49), radius=26)
    c.text(rx + 32, ry + 26, "这次安装", 33, "bold", MUTED)
    rows = [("你点的", "1", INK, "个 express"), ("它带来的依赖", "64", TEAL, "个"), ("合计", "65", AMBER, "个包")]
    for i, (label, num, col, unit) in enumerate(rows):
        yy = ry + 94 + i * 118
        a = app(lt, 0.75 + i * 0.5, 0.35)
        c.text(rx + 34, yy + 12, label, 30, "regular", MUTED, alpha=0.45 + 0.55 * a)
        c.text(rx + rw - 34, yy - 6, num, 84, "bold", col, anchor="ra", alpha=0.45 + 0.55 * a)
        c.text(rx + 34, yy + 56, unit, 27, "regular", MUTED, alpha=0.45 + 0.55 * a)
        if i < 2:
            c.line([(rx + 30, yy + 96), (rx + rw - 30, yy + 96)], fill=(44, 64, 93), width=1.3)
    a = app(lt, cue(seg, "整棵", 0.65), 0.35)
    if a > 0:
        c.text(rx + rw / 2, ry + rh + 30, "一棵树，不是 65 次手动下载。", 28, "bold", (191, 208, 230),
               anchor="mm", alpha=a)


def scene_manifest_deps(c, seg, lt, slot):
    c.text(110, 148, "清单也跟着更新了", 62, "bold", INK)
    c.text(114, 236, "npm install 不只把代码搬回来，还把它写进了清单。", 29, "regular", MUTED)
    t_deps = cue(seg, "dependencies", 0.42)
    t_expr = cue(seg, "express", 0.85)
    hl = {}
    if lt >= t_deps - 0.05:
        hl[6] = (AMBER, 0.12); hl[7] = (AMBER, 0.12); hl[8] = (AMBER, 0.12)
    if lt >= t_expr - 0.05:
        hl[7] = (AMBER, 0.25)
    data = manifest_card(c, 420, 284, 1060, express=True, size=34, lh=48, hl=hl,
                         badge_text="已更新", badge_color=GREEN)
    boxes = data["boxes"]
    a = app(lt, t_deps, 0.3)
    if a > 0:
        cy = (boxes[6][1] + boxes[8][3]) / 2
        c.text(404, cy - 28, "依赖", 30, "bold", AMBER, anchor="ra", alpha=a)
        c.text(404, cy + 16, "dependencies", 22, "mono", AMBER, anchor="ra", alpha=a)
    a = app(lt, t_expr, 0.3)
    if a > 0:
        cy = (boxes[7][1] + boxes[7][3]) / 2
        chip(c, 1490, cy - 30, "我要 express", 28, (51, 40, 22), AMBER, border=(115, 88, 43), alpha=a)
        arrow(c, (1484, cy), (1512, cy), AMBER, width=3.5, head=12, alpha=a)


def scene_semver(c, seg, lt, slot):
    c.text(110, 148, "版本号前面的 ^ 是什么意思？", 62, "bold", INK)
    c.text(114, 236, "它不是钉死 5.3.0，而是划了一个版本范围。", 29, "regular", MUTED)
    # code strip
    panel(c, [330, 270, 1590, 408], fill=(15, 26, 43), radius=22)
    fs = 56
    x0, y0 = 382, 296
    prefix, caret, rest = '"express": "', "^", '5.3.0"'
    t_caret = cue(seg, "小尖号", 0.18)
    a = app(lt, t_caret, 0.3)
    cx = x0 + textw(prefix, fs, "mono")
    cw = textw(caret, fs, "mono")
    if a > 0:
        c.rect([cx - 6, y0 - 6, cx + cw + 6, y0 + fs * 1.34], 12, fill=A(AMBER, 0.15 * a),
               outline=A(AMBER, 0.68 * a), width=2)
    c.text(x0, y0, prefix, fs, "mono", INK)
    c.text(cx, y0, caret, fs, "monob", AMBER)
    c.text(cx + cw, y0, rest, fs, "mono", INK)
    c.text(1580, 286, "package.json", 22, "mono", MUTED, anchor="ra")
    # number line 5.0.0 .. 6.5.0
    bx0, bx1, by = 250, 1670, 586
    bh = 46

    def xmap(v):
        return bx0 + (v - 5.0) / 1.5 * (bx1 - bx0)

    x53, x60 = xmap(5.3), xmap(6.0)
    c.rect([bx0, by, bx1, by + bh], 23, fill=(27, 40, 59), outline=(51, 74, 104), width=1.4)
    # dead zones
    c.rect([bx0, by, x53 - 2, by + bh], 23, fill=(70, 39, 43))
    c.rect([x60 + 2, by, bx1, by + bh], 23, fill=(70, 39, 43))
    t53 = cue(seg, "5.3.0", 0.33)
    tbelow = cue(seg, "以下", 0.66)
    taccept = cue(seg, "接受", 0.85)
    p = ease_io(prog(lt, t53, max(0.3, tbelow - t53)))
    wfill = (x60 - x53) * p
    if wfill > 1:
        c.rect([x53, by, x53 + wfill, by + bh], 23, fill=(31, 88, 64), outline=(96, 214, 146), width=1.6)
        clip_to = min(x53 + wfill - 18, x60 - 120)
        if clip_to > x53 + 30:
            c.text((x53 + x60) / 2, by + bh / 2 - 2, "会接受的范围", 26, "bold", (204, 246, 222),
                   anchor="mm", alpha=clamp(p * 2))
    # ticks and labels
    tick_a = app(lt, 0.4, 0.4)
    for xv, label, tcue in ((x53, "5.3.0", t53), (x60, "6.0.0", cue(seg, "6.0.0", 0.54))):
        c.line([(xv, by - 16), (xv, by + bh + 16)], fill=A(INK, 0.85 * tick_a), width=3)
        hot = app(lt, tcue - 0.08, 0.25)
        c.text(xv, by - 72, label, 46, "monob", A(INK, 0.84) if hot <= 0 else INK, anchor="ma")
        c.poly([(xv, by - 10), (xv - 9, by - 25), (xv + 9, by - 25)], fill=A(INK, 0.85 * tick_a))
    c.text((bx0 + x53) / 2, by + bh + 30, "太旧，不升", 26, "bold", (206, 142, 147), anchor="ma", alpha=tick_a)
    c.text((x60 + bx1) / 2, by + bh + 30, "跨大版本，不升", 26, "bold", (206, 142, 147), anchor="ma", alpha=tick_a)
    aacc = app(lt, taccept, 0.35)
    if aacc > 0:
        c.text((x53 + x60) / 2, by + bh + 30, "5.x 里的新版本，可以接受", 28, "bold", GREEN, anchor="ma", alpha=aacc)
        c.text(960, 746, "5.3.0 ≤ 版本 < 6.0.0", 42, "monob", INK, anchor="mm", alpha=aacc)
    c.text(960, 810, "^ 只管版本范围；真正锁死到某个版本的人，是后面的 lock 文件。", 26,
           "regular", MUTED, anchor="mm", alpha=app(lt, taccept + 0.45, 0.35))


def scene_version_drift(c, seg, lt, slot):
    c.text(110, 148, "范围一宽，就有变数", 62, "bold", INK)
    c.text(114, 236, "同样写着 ^5.3.0，下次安装可能选到更新的版本。", 29, "regular", MUTED)
    # code strip
    panel(c, [560, 282, 1360, 372], fill=(15, 26, 43), radius=20)
    fs = 40
    full_prefix, full_caret, full_rest = '"express": "', "^", '5.3.0"'
    tw = textw(full_prefix + full_caret + full_rest, fs, "mono")
    x0 = 960 - tw / 2
    c.text(x0, 296, full_prefix, fs, "mono", INK)
    c.text(x0 + textw(full_prefix, fs, "mono"), 296, full_caret, fs, "monob", AMBER)
    c.text(x0 + textw(full_prefix + full_caret, fs, "mono"), 296, full_rest, fs, "mono", INK)
    # cards
    t_today = cue(seg, "今天", 0.27)
    t_week = cue(seg, "下周会", 0.62)
    t_new = cue(seg, "5.4.0", 0.79)
    ka = app(lt, t_today - 0.08, 0.42)
    if ka > 0:
        x, y, w, h = 180, 430, 680, 330
        panel(c, [x, y, x + w, y + h], fill=(17, 30, 48), border=(51, 97, 78), radius=26, alpha=ka)
        c.text(x + 32, y + 24, "今天", 30, "bold", GREEN, alpha=ka)
        c.text(x + w - 32, y + 30, "已经装好", 24, "regular", MUTED, anchor="ra", alpha=ka)
        c.text(x + 32, y + 96, "5.3.0", 104, "bold", INK, alpha=ka)
        c.text(x + 32, y + 228, "express @ 5.3.0", 30, "mono", (190, 207, 228), alpha=ka)
        c.circle(x + w - 70, y + h - 64, 27, fill=A((22, 62, 44), ka), outline=A(GREEN, ka), width=2)
        check_mark(c, x + w - 70, y + h - 64, 25, GREEN, width=4.5, alpha=ka)
    kb = app(lt, t_week - 0.08, 0.42)
    if kb > 0:
        x, y, w, h = 1060, 430, 680, 330
        panel(c, [x, y, x + w, y + h], fill=(20, 30, 45), border=(119, 91, 43), radius=26, alpha=kb)
        c.text(x + 32, y + 24, "下周", 30, "bold", AMBER, alpha=kb)
        c.text(x + w - 32, y + 30, "重新安装", 24, "regular", MUTED, anchor="ra", alpha=kb)
        c.text(x + 32, y + 96, "5.4.0", 104, "bold", (255, 220, 135), alpha=kb)
        c.text(x + 32, y + 228, "会不会选到它？", 31, "regular", (226, 208, 168), alpha=kb)
        pulse = 0.75 + 0.25 * math.sin(lt * 4.2) ** 2
        c.text(x + w - 78, y + h - 64, "?", 78, "bold", AMBER, anchor="mm", alpha=kb * pulse)
    # middle arrow and question
    if lt >= t_week:
        a = app(lt, t_week + 0.1, 0.35)
        arrow(c, (874, 574), (1046, 574), AMBER, width=5, head=17, alpha=a)
        c.text(960, 520, "?", 76, "bold", AMBER, anchor="mm", alpha=a)
        c.text(960, 600, "npm install", 21, "mono", MUTED, anchor="ma", alpha=a)
    a2 = app(lt, t_new + 0.1, 0.4)
    if a2 > 0:
        c.text(960, 810, "没有锁文件，结果就可能变。", 33, "bold", (219, 227, 243), anchor="mm", alpha=a2)


def scene_lockfile(c, seg, lt, slot):
    c.text(110, 148, "再记一份精确的收货单", 62, "bold", INK)
    c.text(114, 236, "package-lock.json：把这一次装到的每个包都写明确。", 29, "regular", MUTED)
    x, y, w, h = 240, 274, 1230, 560
    panel(c, [x, y, x + w, y + h], fill=PANEL, radius=24)
    lock_icon(c, x + 52, y + 43, 26, AMBER)
    c.text(x + 90, y + 22, "package-lock.json", 37, "monob", INK)
    chip(c, x + w - 28 - (textw("锁文件", 23, "bold") + 32), y + 22, "锁文件", 23, AMBER,
         (51, 41, 23), border=(112, 88, 44))
    c.line([(x + 2, y + 88), (x + w - 2, y + 88)], fill=(37, 55, 82), width=1.2)
    code = ['"node_modules/express": {',
            '  "version": "5.3.0",',
            '  "resolved": "https://…/express-5.3.0.tgz",',
            '  "integrity": "sha512-qCqy1xSoaugxOD4IVHb1ZWdkv…",',
            '}']
    fs, lh = 31, 57
    top = y + 112
    t_ver = cue(seg, "确切", 0.69)
    t_int = cue(seg, "内容", 0.82)
    hl1 = app(lt, t_ver, 0.3)
    hl2 = app(lt, t_int, 0.3)
    if hl1 > 0:
        c.rect([x + 24, top + lh - 5, x + w - 24, top + 2 * lh - 4], 10, fill=A(AMBER, 0.13 * hl1),
               outline=A(AMBER, 0.6 * hl1), width=1.5)
    if hl2 > 0:
        c.rect([x + 24, top + 3 * lh - 5, x + w - 24, top + 4 * lh - 4], 10, fill=A(PURPLE, 0.13 * hl2),
               outline=A(PURPLE, 0.6 * hl2), width=1.5)
    for i, line in enumerate(code):
        c.text(x + 32, top + i * lh, line, fs, "mono", INK)
    # right-hand callouts
    if hl1 > 0:
        cy = top + 1.5 * lh - 2
        c.rect([1500, cy - 48, 1824, cy + 48], 20, fill=A((48, 39, 22), hl1), outline=A((125, 98, 45), hl1), width=1.5)
        c.text(1524, cy - 30, "确切版本", 31, "bold", AMBER, alpha=hl1)
        c.text(1524, cy + 8, "5.3.0，不会漂", 24, "regular", (224, 206, 170), alpha=hl1)
        arrow(c, (1500, cy), (1478, cy), AMBER, width=3.5, head=12, alpha=hl1)
    if hl2 > 0:
        cy = top + 3.5 * lh - 2
        c.rect([1500, cy - 48, 1824, cy + 48], 20, fill=A((36, 30, 56), hl2), outline=A((104, 89, 162), hl2), width=1.5)
        c.text(1524, cy - 30, "内容校验值", 31, "bold", PURPLE, alpha=hl2)
        c.text(1524, cy + 8, "文件内容的一枚指纹", 23, "regular", (207, 197, 231), alpha=hl2)
        arrow(c, (1500, cy), (1478, cy), PURPLE, width=3.5, head=12, alpha=hl2)
    # footer
    fy = y + 440
    c.line([(x + 24, fy), (x + w - 24, fy)], fill=(39, 57, 84), width=1.2)
    c.text(x + 32, fy + 22, "65 个包", 44, "bold", AMBER)
    c.text(x + 236, fy + 32, "每个都记着 version · resolved · integrity", 27, "mono", (190, 208, 231))
    c.text(x + w - 32, fy + 32, "锁住结果", 26, "bold", PURPLE, anchor="ra")


def scene_restore(c, seg, lt, slot):
    c.text(110, 148, "删掉 node_modules，还能原样装回吗？", 60, "bold", INK)
    c.text(114, 236, "能。靠 package.json 和 package-lock.json 两份文件。", 29, "regular", MUTED)
    # left file list
    lx, ly, lw, lh = 96, 300, 620, 540
    panel(c, [lx, ly, lx + lw, ly + lh], fill=(17, 28, 46), radius=24)
    c.text(lx + 30, ly + 20, "demo/", 38, "monob", INK)
    chip(c, lx + lw - 34 - (textw("项目文件夹", 22, "bold") + 30), ly + 22, "项目文件夹", 22, TEAL,
         (17, 46, 56), border=(43, 105, 117), padx=15, pady=7)
    t_del = cue(seg, "删掉", 0.25)
    t_run = cue(seg, "运行", 0.43)
    rows = [("package.json", "清单：项目要什么", AMBER, "{}"),
            ("package-lock.json", "收货单：确切版本", PURPLE, "{}"),
            ("node_modules/", "下载来的 65 个包", TEAL, "grid")]
    for i, (nm, desc, col, icon) in enumerate(rows):
        ry0 = ly + 100 + i * 122
        c.rect([lx + 24, ry0, lx + lw - 24, ry0 + 98], 16, fill=(13, 24, 40), outline=(44, 66, 95), width=1.3)
        c.rect([lx + 42, ry0 + 20, lx + 100, ry0 + 78], 12, fill=(23, 39, 60), outline=(54, 78, 108), width=1.2)
        if icon == "grid":
            for r in range(2):
                for cidx in range(2):
                    c.rect([lx + 57 + cidx * 13, ry0 + 35 + r * 13, lx + 66 + cidx * 13, ry0 + 44 + r * 13],
                           2, fill=col)
        else:
            c.text(lx + 71, ry0 + 48, "{}", 24, "mono", col, anchor="mm")
        struck = (i == 2 and lt >= t_del)
        namecol = (123, 140, 162) if struck else INK
        c.text(lx + 118, ry0 + 16, nm, 29, "monob" if i == 2 else "mono", namecol)
        if struck:
            c.line([(lx + 116, ry0 + 33), (lx + 118 + textw(nm, 29, "mono"), ry0 + 33)],
                   fill=(189, 105, 105), width=2.4)
        c.text(lx + 118, ry0 + 58, desc, 23, "regular", MUTED if not struck else (130, 136, 150))
        if i == 2:
            if struck:
                a = app(lt, t_del, 0.25)
                c.rect([lx + lw - 152, ry0 + 30, lx + lw - 44, ry0 + 72], 21, fill=A((53, 28, 34), a),
                       outline=A((150, 60, 64), a), width=1.3)
                c.text(lx + lw - 98, ry0 + 50, "已删除", 24, "bold", (255, 172, 172), anchor="mm", alpha=a)
    # center arrow
    a = app(lt, t_run - 0.12, 0.35)
    if a > 0:
        chip(c, 832, 488, "npm install", 26, AMBER, (49, 39, 22), border=(112, 87, 43),
             family="monob", center=True, alpha=a)
        arrow(c, (736, 620), (932, 620), TEAL, width=4.5, head=16, alpha=a,
              progress=0.25 + 0.75 * ease_out(prog(lt, t_run - 0.12, 0.8)))
        c.text(834, 648, "照着清单，重新装回", 22, "regular", (189, 208, 230), anchor="ma", alpha=a)
    # right restored grid
    rx, ry, rw, rh = 940, 300, 890, 540
    panel(c, [rx, ry, rx + rw, ry + rh], fill=(17, 28, 46), radius=24)
    c.text(rx + 32, ry + 20, "node_modules", 36, "monob", INK)
    c.text(rx + 32, ry + 72, "本地仓库 · 可以重建", 23, "regular", MUTED)
    gx, gy, gw, gh = rx + 32, ry + 124, rw - 64, 310
    if lt < t_run:
        for xa, ya, xb, yb in [(gx, gy, gx + gw, gy), (gx + gw, gy, gx + gw, gy + gh),
                                (gx + gw, gy + gh, gx, gy + gh), (gx, gy + gh, gx, gy)]:
            dashed(c, xa, ya, xb, yb, color=(73, 97, 125), width=2.4, dash=14, gap=11)
        c.text(rx + rw / 2, gy + 140, "等待 npm install", 32, "regular", (120, 139, 166), anchor="mm")
    else:
        node_modules_grid(c, gx, gy, gw, gh, lt, t_run, cols=13)
        cnt = min(65, int((lt - t_run) / 0.008) + 1)
        c.text(rx + rw - 32, ry + 26, str(cnt), 60, "bold", AMBER if cnt >= 65 else MUTED, anchor="ra")
        c.text(rx + rw - 32, ry + 96, "个包", 24, "bold", MUTED, anchor="ra")
        if cnt >= 65:
            af = app(lt, t_run + 65 * 0.008 + 0.12, 0.3)
            check_mark(c, rx + 56, ry + rh - 44, 27, GREEN, width=4.5, alpha=af)
            c.text(rx + 86, ry + rh - 61, "原样装回：65 个包", 29, "bold", GREEN, alpha=af)
    # bottom caption
    c.text(930, 880, "清单 + 锁文件 = 可重复的安装结果", 30, "bold", (199, 217, 238), anchor="mm")


def scene_gitignore(c, seg, lt, slot):
    c.text(110, 148, "什么该进 Git，什么不该进？", 62, "bold", INK)
    c.text(114, 236, "版本库里放配置和凭据；下载来的代码，可以重装。", 29, "regular", MUTED)
    t_node = cue(seg, "node modules", 0.08)
    t_no = cue(seg, "不进 Git", 0.28)
    t_pkg = cue(seg, "package.json", 0.4)
    t_lock = cue(seg, "lock", 0.64)
    rows = [("node_modules/", "下载来的 65 个包", "不进 Git", RED, "cross", t_no),
            ("package.json", "你的清单", "要进 Git", GREEN, "check", t_pkg),
            ("package-lock.json", "精确的收货单", "要进 Git", GREEN, "check", t_lock)]
    for i, (nm, desc, status, col, icon, tc) in enumerate(rows):
        y0 = 310 + i * 140
        x0 = 96
        w = 1010
        active = (i == 0 and lt >= t_node) or (i > 0 and lt >= tc)
        if active:
            c.rect([x0, y0, x0 + w, y0 + 118], 22, fill=(19, 31, 51), outline=A(col, 0.55), width=1.7)
        else:
            panel(c, [x0, y0, x0 + w, y0 + 118], fill=(17, 28, 46), radius=22)
        c.rect([x0 + 26, y0 + 28, x0 + 88, y0 + 90], 14, fill=(23, 39, 60), outline=(52, 77, 106), width=1.2)
        if i == 0:
            for rr in range(2):
                for cc in range(2):
                    c.rect([x0 + 43 + cc * 15, y0 + 45 + rr * 15, x0 + 54 + cc * 15, y0 + 56 + rr * 15],
                           3, fill=col if active else TEAL)
        else:
            c.text(x0 + 57, y0 + 59, "{}", 24, "mono", col if active else MUTED, anchor="mm")
        c.text(x0 + 108, y0 + 22, nm, 31, "monob", INK)
        c.text(x0 + 108, y0 + 70, desc, 24, "regular", MUTED)
        a = app(lt, tc, 0.3)
        if a > 0:
            label = status
            tw = textw(label, 27, "bold")
            bw = tw + 66
            bx = x0 + w - 26 - bw
            c.rect([bx, y0 + 33, bx + bw, y0 + 85], 26, fill=A((50, 28, 35) if icon == "cross" else (22, 52, 40), a),
                   outline=A(col, 0.8 * a), width=1.5)
            if icon == "cross":
                cross_mark(c, bx + 28, y0 + 59, 17, col, width=4.5, alpha=a)
            else:
                check_mark(c, bx + 28, y0 + 59, 21, col, width=4.5, alpha=a)
            c.text(bx + 48, y0 + 59, label, 27, "bold", col, anchor="lm", alpha=a)
    # right .gitignore card
    gx, gy, gw, gh = 1140, 310, 680, 398
    panel(c, [gx, gy, gx + gw, gy + gh], fill=(18, 30, 49), radius=24)
    c.text(gx + 30, gy + 22, ".gitignore", 40, "monob", INK)
    c.text(gx + gw - 30, gy + 30, "Git 忽略名单", 23, "regular", MUTED, anchor="ra")
    a = app(lt, t_no - 0.05, 0.35)
    c.rect([gx + 28, gy + 96, gx + gw - 28, gy + 174], 16, fill=(13, 23, 39), outline=A(RED, 0.55 * a), width=1.5)
    c.text(gx + 50, gy + 108, "node_modules/", 44, "monob", (255, 213, 213))
    c.text(gx + 30, gy + 198, "写进这一行，Git 就会忽略它。", 28, "regular", (199, 214, 233))
    c.text(gx + 30, gy + 246, "别人克隆项目后，再运行 npm install，", 25, "regular", MUTED)
    c.text(gx + 30, gy + 284, "就能从清单和锁文件，把包装回来。", 25, "regular", MUTED)
    c.circle(gx + 34, gy + 350, 5, fill=GREEN)
    c.text(gx + 48, gy + 336, "package.json、package-lock.json：跟踪它们。", 25, "bold", GREEN)
    c.text(960, 790, "能重装的代码，不必塞进版本库。", 30, "bold", (202, 219, 239), anchor="mm")


def scene_scripts(c, seg, lt, slot):
    c.text(110, 148, "装完，还要能跑起来", 62, "bold", INK)
    c.text(114, 236, "package.json 的 scripts：给一条命令起个名字。", 29, "regular", MUTED)
    t_scripts = cue(seg, "scripts", 0.54)
    t_name = cue(seg, "名字", 0.82)
    hl = {}
    if lt >= t_scripts:
        for i in (3, 4, 5):
            hl[i] = (TEAL, 0.11)
    if lt >= t_name:
        hl[4] = (TEAL, 0.22)
    data = manifest_card(c, 420, 280, 1060, express=True, size=34, lh=48, hl=hl, badge_text="命令能放这")
    boxes = data["boxes"]
    a = app(lt, t_scripts, 0.35)
    if a > 0:
        cy = (boxes[3][1] + boxes[5][3]) / 2
        c.text(404, cy - 28, "scripts", 30, "monob", TEAL, anchor="ra", alpha=a)
        c.text(404, cy + 16, "命令别名", 24, "regular", TEAL, anchor="ra", alpha=a)
    a = app(lt, t_name, 0.35)
    if a > 0:
        cy = (boxes[4][1] + boxes[4][3]) / 2
        chip(c, 1676, cy - 30, "给命令起名字", 29, TEAL, (15, 43, 50), border=(48, 120, 132),
             center=True, alpha=a)
        arrow(c, (1508, cy), (1484, cy), TEAL, width=3.5, head=12, alpha=a)
    c.text(960, 850, "这里写的每个名字，之后都能用 npm run 来执行。", 28, "regular", (193, 211, 233),
           anchor="mm", alpha=app(lt, t_scripts + 0.5, 0.4))


def scene_run(c, seg, lt, slot):
    c.text(110, 148, "start，背后是哪条命令？", 62, "bold", INK)
    c.text(114, 236, "scripts 里的名字，npm run 会替你执行。", 29, "regular", MUTED)
    lx, ly, lw, lh = 96, 300, 690, 432
    panel(c, [lx, ly, lx + lw, ly + lh], fill=PANEL, radius=24)
    c.text(lx + 30, ly + 22, "package.json", 30, "mono", INK)
    c.text(lx + lw - 30, ly + 28, "scripts", 24, "mono", MUTED, anchor="ra")
    c.line([(lx + 2, ly + 70), (lx + lw - 2, ly + 70)], fill=(37, 55, 82), width=1.2)
    code = ['"scripts": {', '  "start": "node app.js"', '}']
    fs = 37
    top = ly + 94
    for i, line in enumerate(code):
        c.text(lx + 32, top + i * 62, line, fs, "mono", INK)
    t_start = cue(seg, "start", 0.08)
    t_node = cue(seg, "node", 0.27)
    a = app(lt, t_start, 0.28)
    if a > 0:
        highlight_substr(c, lx + 32, top + 62, code[1], '"start"', fs, AMBER, alpha=a)
        c.text(lx + 32, ly + lh - 88, "start = 名字", 29, "bold", AMBER, alpha=a)
    a = app(lt, t_node, 0.28)
    if a > 0:
        highlight_substr(c, lx + 32, top + 62, code[1], '"node app.js"', fs, GREEN, alpha=a)
        c.text(lx + 250, ly + lh - 88, "→  node app.js = 真正执行的命令", 27, "bold", GREEN, alpha=a)
    # terminal
    rx, ry, rw, rh = 820, 300, 1004, 432
    x, y = draw_terminal(c, rx, ry, rw, rh, "终端 · demo")
    prompt = "PS demo> "
    cmd = "npm run start"
    t0 = cue(seg, "敲下", 0.5) - 0.1
    t1 = cue(seg, "start", 0.64) + 0.25
    n = int(len(cmd) * prog(lt, t0, max(0.5, t1 - t0)))
    c.text(x, y + 8, prompt, 38, "mono", GREEN)
    c.text(x + textw(prompt, 38, "mono"), y + 8, cmd[:n], 38, "mono", INK)
    if n >= len(cmd):
        c.text(x + textw(prompt, 38, "mono") + textw("npm run ", 38, "mono") + 2, y + 56, "", 1, "mono", INK)
    t_out = cue(seg, "执行", 0.79) - 0.75
    if lt >= t_out:
        a = app(lt, t_out, 0.3)
        c.text(x, y + 68, "> demo@1.0.0 start", 27, "mono", MUTED, alpha=a)
        c.text(x, y + 108, "> node app.js", 27, "mono", (200, 216, 236), alpha=a)
    t_url = t_out + 0.65
    if lt >= t_url:
        a = app(lt, t_url, 0.3)
        c.text(x, y + 162, "http://localhost:3000", 30, "monob", GREEN, alpha=a)
        c.circle(x + textw("http://localhost:3000", 30, "monob") + 20, y + 180, 4.5, fill=A(GREEN, a))


def scene_result(c, seg, lt, slot):
    c.text(110, 148, "小服务跑起来了", 62, "bold", INK)
    c.text(114, 236, "从浏览器，到你的程序，再到一句回应。", 29, "regular", MUTED)
    bx, by, bw, bh = 190, 286, 1540, 580
    panel(c, [bx, by, bx + bw, by + bh], fill=(13, 23, 39), radius=24)
    for i, col in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        c.circle(bx + 32 + i * 24, by + 38, 7, fill=col)
    # tab
    c.rect([bx + 120, by + 15, bx + 420, by + 62], 15, fill=(22, 36, 56))
    c.text(bx + 142, by + 25, "localhost:3000", 24, "mono", (218, 232, 249))
    # url bar
    ux0, ux1 = bx + 260, bx + bw - 260
    c.rect([ux0, by + 15, ux1, by + 62], 23, fill=(9, 17, 30), outline=(42, 61, 88), width=1.2)
    t_url = cue(seg, "localhost", 0.23)
    if lt >= t_url:
        c.text((ux0 + ux1) / 2, by + 38, "localhost:3000", 26, "mono", INK, anchor="mm")
        c.circle(ux0 + 28, by + 38, 7, fill=(68, 178, 130))
    else:
        c.text((ux0 + ux1) / 2, by + 38, "about:blank", 25, "mono", MUTED, anchor="mm")
    # loading bar
    t_see = cue(seg, "看到", 0.46)
    if t_url <= lt < t_see + 0.25:
        pbar = clamp((lt - t_url) / max(0.3, t_see - t_url))
        c.line([(bx + 20, by + 80), (bx + bw - 20, by + 80)], fill=(24, 39, 60), width=3)
        c.line([(bx + 20, by + 80), (bx + 20 + (bw - 40) * pbar, by + 80)], fill=TEAL, width=3)
    pg = app(lt, t_see, 0.45)
    px, py, pw, ph = bx + 16, by + 92, bw - 32, bh - 110
    if pg > 0:
        c.rect([px, py, px + pw, py + ph], 16, fill=(244, 247, 253, int(255 * pg)))
        c.text(px + 36, py + 28, "GET /", 25, "monob", (79, 101, 129), alpha=pg)
        chip(c, px + pw - 162, py + 26, "200 OK", 25, (22, 100, 66), (223, 248, 235),
             border=(170, 219, 198), alpha=pg)
        c.text(px + pw / 2, py + 200, "你好，npm！", 118, "bold", (17, 34, 57), anchor="mm", alpha=pg)
        c.line([(px + pw / 2 - 140, py + 296), (px + pw / 2 + 140, py + 296)], fill=(201, 216, 234), width=1.5)
        c.text(px + pw / 2, py + 328, "来自你的第一个 Express 服务", 31, "regular", (68, 88, 114), anchor="mm", alpha=pg)
        c.text(px + 36, py + ph - 40, "node app.js 正在运行", 22, "mono", (103, 124, 148), alpha=pg)
        c.circle(px + pw - 48, py + ph - 31, 6, fill=(58, 190, 119))
    else:
        dots = "." * (1 + int(lt * 2.4) % 3)
        c.text(bx + bw / 2, by + 340, "正在加载" + dots, 36, "regular", MUTED, anchor="mm")


def scene_summary(c, seg, lt, slot):
    c.text(110, 148, "现在再看那 65 个包", 60, "bold", INK)
    c.text(114, 236, "npm 不神秘：只是一条流水线。", 29, "regular", MUTED)
    cards = [
        ("01", "清单", "package.json", "我要什么，写在清单里", AMBER, "依赖写在这里"),
        ("02", "采购", "npm → registry", "照着清单，去软件源找包", RED, "采购员 npm"),
        ("03", "落地", "node_modules", "把代码放进你的项目", TEAL, "65 个包都在这"),
        ("04", "锁定", "package-lock.json", "记下这次的确切版本", PURPLE, "version + integrity"),
    ]
    cues = [cue(seg, "package.json", 0.37), cue(seg, "registry", 0.54),
            cue(seg, "node_modules", 0.68), cue(seg, "lock", 0.8)]
    x0, y0, cw, ch, gap = 115, 300, 400, 408, 30
    for i, (num, tag, title, desc, col, foot) in enumerate(cards):
        x = x0 + i * (cw + gap)
        a_active = app(lt, cues[i] - 0.05, 0.32)
        # base card
        panel(c, [x, y0, x + cw, y0 + ch], fill=(17, 28, 46), border=(44, 65, 94), radius=26)
        if a_active > 0:
            c.rect([x, y0, x + cw, y0 + ch], 26, outline=A(col, 0.9 * a_active), width=3)
            c.rect([x + 24, y0 + 24, x + 24 + 130 * a_active, y0 + 29], 2.5, fill=A(col, a_active))
        c.text(x + 26, y0 + 24, num, 28, "monob", col)
        chip(c, x + cw - 28 - (textw(tag, 23, "bold") + 30), y0 + 20, tag, 23, col,
             (33, 34, 44), border=(70, 80, 100), alpha=0.78 + 0.22 * a_active)
        if i == 1:
            c.text(x + cw / 2, y0 + 120, "npm", 56, "monob", (255, 181, 176), anchor="mm")
            c.text(x + cw / 2, y0 + 186, "→ registry", 32, "mono", (224, 232, 246), anchor="mm")
        else:
            fsize = 30 if len(title) > 14 else 35
            c.text(x + cw / 2, y0 + 156, title, fsize, "monob", INK, anchor="mm")
        c.text(x + cw / 2, y0 + 254, desc, 26, "regular", (202, 216, 235), anchor="mm")
        c.text(x + cw / 2, y0 + ch - 58, foot, 22, "mono" if i in (0, 3) else "bold",
               col if a_active > 0.4 else MUTED, anchor="mm", alpha=0.6 + 0.4 * a_active)
    # base arrows then active arrow overlays
    for i in range(3):
        xa = x0 + (i + 1) * cw + i * gap
        ya = y0 + 220
        arrow(c, (xa + 4, ya), (xa + gap - 4, ya), LINE, width=4, head=13)
        a_arrow = app(lt, cues[i] + 0.15, 0.35)
        if a_arrow > 0:
            arrow(c, (xa + 4, ya), (xa + gap - 4, ya), cards[i][4], width=4.5, head=13, alpha=a_arrow)
    a = app(lt, 1.0, 0.4)
    if a > 0:
        c.text(960, 790, "npm  =  Node.js 自带的包管理器", 36, "bold", (224, 234, 248), anchor="mm", alpha=a)
        c.line([(640, 830), (1280, 830)], fill=A((50, 72, 102), 0.7 * a), width=1.4)


def scene_outro(c, seg, lt, slot):
    # command panel
    px, py, pw, ph = 390, 196, 1140, 140
    panel(c, [px, py, px + pw, py + ph], fill=TERM, border=(44, 63, 91), radius=24)
    prompt, cmd = "PS demo> ", "npm install"
    fs = 44
    total_w = textw(prompt + cmd, fs, "mono")
    sx = px + (pw - total_w) / 2
    full_w = textw(prompt, fs, "mono")
    c.text(sx, py + 41, prompt, fs, "mono", GREEN)
    c.text(sx + full_w, py + 41, cmd, fs, "mono", INK)
    if int(lt * 2.0) % 2 == 0:
        c.rect([sx + full_w + textw(cmd, fs, "mono") + 8, py + 49,
                sx + full_w + textw(cmd, fs, "mono") + 24, py + 98], 2, fill=(220, 235, 250))
    cards = [("一张清单", "package.json", AMBER, cue(seg, "清单", 0.54)),
             ("一趟采购", "npm → registry", TEAL, cue(seg, "采购", 0.66)),
             ("一份精确的收货单", "package-lock.json", PURPLE, cue(seg, "收货单", 0.85))]
    x0, y0, cw, ch, gap = 150, 430, 520, 318, 30
    for i, (title, sub, col, tc) in enumerate(cards):
        a = app(lt, tc - 0.08, 0.4)
        if a <= 0:
            continue
        x = x0 + i * (cw + gap)
        y = y0 + (1 - a) * 24
        panel(c, [x, y, x + cw, y + ch], fill=(17, 29, 47), border=(50, 71, 100), radius=28, alpha=a)
        c.rect([x + 22, y + 22, x + cw - 22, y + 28], 3, fill=A(col, a))
        c.text(x + 30, y + 48, f"0{i+1}", 26, "monob", col, alpha=a)
        c.text(x + cw / 2, y + 148, title, 50, "bold", INK, anchor="mm", alpha=a)
        c.text(x + cw / 2, y + 232, sub, 31, "mono", col, anchor="mm", alpha=a)
        c.circle(x + 44, y + ch - 44, 6, fill=A(col, 0.85 * a))
    # closing signature, appears after the narration ends
    a = app(lt, seg["dur"] + 0.15, 0.5)
    if a > 0:
        c.line([(650, 796), (1270, 796)], fill=A((54, 77, 106), 0.8 * a), width=1.4)
        c.text(960, 832, "npm · 项目的采购员", 44, "bold", (233, 241, 252), anchor="mm", alpha=a)
        c.text(960, 878, "Node.js 自带  ·  包管理器", 25, "regular", MUTED, anchor="mm", alpha=a)


SCENES = {
    "hook": scene_hook,
    "task": scene_task,
    "packages": scene_packages,
    "where": scene_where,
    "npm_role": scene_npm_role,
    "init": scene_init,
    "manifest_intro": scene_manifest_intro,
    "install_cmd": scene_install_cmd,
    "install_flow": scene_install_flow,
    "surprise": scene_surprise,
    "express_deps": scene_express_deps,
    "tree": scene_tree,
    "manifest_deps": scene_manifest_deps,
    "semver": scene_semver,
    "version_drift": scene_version_drift,
    "lockfile": scene_lockfile,
    "restore": scene_restore,
    "gitignore": scene_gitignore,
    "scripts": scene_scripts,
    "run": scene_run,
    "result": scene_result,
    "summary": scene_summary,
    "outro": scene_outro,
}


# ----------------------------------------------------------------------------- frame composition
def render_frame(f):
    t = f / FPS
    seg = active_seg(t)
    lt = t - seg["start"]
    slot = seg["slot"]
    img = BG.copy()
    cc = C(img)
    fn = SCENES.get(seg["kind"])
    if fn is not None:
        fn(cc, seg, lt, slot)
    # soft fade between slides (only the scene layer fades; chrome stays)
    alpha = min(smooth(clamp(lt / FADE_IN)), smooth(clamp((slot - lt) / FADE_OUT)))
    if alpha < 0.999:
        img = Image.blend(BG, img, max(0.0, alpha))
    cc = C(img)
    draw_chrome(cc, seg, t)
    draw_caption(cc, seg, lt)
    # final fade
    if t > TOTAL - 0.45:
        k = clamp((TOTAL - t) / 0.45)
        img = Image.blend(BG, img, k)
    out = img.resize((W, H), Image.Resampling.LANCZOS)
    return out


def frame_jpeg_bytes(f):
    im = render_frame(f)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=95, subsampling=0, optimize=False)
    return buf.getvalue()


def cmd_preview(times):
    outdir = ROOT / "preview"
    outdir.mkdir(exist_ok=True)
    for ts in times:
        t = float(ts)
        f = int(round(t * FPS))
        im = render_frame(f)
        p = outdir / f"t{t:06.2f}.png"
        im.save(p)
        seg = active_seg(t)
        print(f"{p} seg={seg['id']} lt={t - seg['start']:.2f}")


FFMPEG = ROOT / "tools" / "node_modules" / "@ffmpeg-installer" / "win32-x64" / "ffmpeg.exe"
FRAMES_DIR = ROOT / "frames"
WORKER_LOGS = ROOT / "render_logs"


def render_chunk(start, end):
    FRAMES_DIR.mkdir(exist_ok=True)
    for f in range(start, end):
        p = FRAMES_DIR / f"f_{f:06d}.jpg"
        if p.exists() and p.stat().st_size > 1000:
            continue
        im = render_frame(f)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=95, subsampling=0, optimize=False)
        p.write_bytes(buf.getvalue())
        if (f - start) % 30 == 0:
            print(f"chunk {start}-{end}: {f}", flush=True)


def render_all(workers=8):
    total_frames = int(math.ceil(TOTAL * FPS))
    silent = ROOT / "video_silent.mp4"
    FRAMES_DIR.mkdir(exist_ok=True)
    WORKER_LOGS.mkdir(exist_ok=True)
    chunk = 120
    tasks = [(a, min(a + chunk, total_frames)) for a in range(0, total_frames, chunk)]
    print(f"render {total_frames} frames with {workers} workers, {len(tasks)} chunks", flush=True)
    t0 = time.time()
    pending = list(tasks)
    running = {}
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        while pending or running:
            while pending and len(running) < workers:
                a, b = pending.pop(0)
                lf = open(WORKER_LOGS / f"chunk_{a:06d}.log", "wb")
                p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "chunk", str(a), str(b)],
                                     cwd=str(ROOT), stdout=lf, stderr=subprocess.STDOUT, env=env)
                running[p.pid] = (p, lf, a, b)
            time.sleep(0.4)
            for pid in list(running):
                p, lf, a, b = running[pid]
                rc = p.poll()
                if rc is None:
                    continue
                lf.close()
                del running[pid]
                if rc != 0:
                    for other, olf, _, _ in running.values():
                        other.kill(); olf.close()
                    tail = (WORKER_LOGS / f"chunk_{a:06d}.log").read_text(encoding="utf-8", errors="replace")[-1500:]
                    raise RuntimeError(f"worker chunk {a}-{b} failed rc={rc}: {tail}")
                done = sum(1 for _ in FRAMES_DIR.glob("f_*.jpg"))
                print(f"chunk {a}-{b} done  {done}/{total_frames}  {time.time()-t0:.0f}s", flush=True)
    except Exception:
        for p, lf, _, _ in running.values():
            p.kill(); lf.close()
        raise
    missing = [f for f in range(total_frames) if not (FRAMES_DIR / f"f_{f:06d}.jpg").exists()]
    if missing:
        raise RuntimeError(f"missing {len(missing)} frames: {missing[:10]}")
    print(f"all frames done in {time.time()-t0:.1f}s; encoding...", flush=True)
    log = ROOT / "render_ffmpeg.log"
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-framerate", str(FPS),
           "-start_number", "0", "-i", "frames/f_%06d.jpg", "-c:v", "libx264", "-preset", "fast",
           "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", silent.name]
    with open(log, "wb") as lf:
        r = subprocess.run(cmd, cwd=str(ROOT), stdout=lf, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + log.read_text(encoding="utf-8", errors="replace")[-2000:])
    print(f"silent video done in {time.time()-t0:.1f}s", flush=True)
    return silent


def mux_final(silent=None):
    silent = silent or (ROOT / "video_silent.mp4")
    final = ROOT / "npm-explainer.mp4"
    # Single-pass loudnorm lands at -18.4 LUFS for this voice; +2.4 dB brings it to about -16 LUFS
    # while keeping true peak around -2 dBFS.
    filt = ("[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,volume=2.4dB,aresample=48000[a]")
    cmd = [str(FFMPEG), "-y", "-hide_banner", "-loglevel", "error", "-i", silent.name,
           "-i", "narration.wav", "-filter_complex", filt, "-map", "0:v:0", "-map", "[a]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "-t", f"{TOTAL:.3f}", final.name]
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("mux failed: " + (r.stderr or "")[-2000:])
    print("muxed", final, flush=True)
    return final


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["preview", "render", "frames", "mux", "chunk"])
    ap.add_argument("values", nargs="*")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    if args.mode == "preview":
        vals = args.values
        if not vals:
            vals = []
            for s in SEGS:
                vals += [f"{s['start'] + s['dur'] * 0.45:.2f}", f"{s['start'] + s['dur'] * 0.92:.2f}"]
        cmd_preview(vals)
    elif args.mode == "frames":
        for ts in args.values:
            f = int(ts)
            render_frame(f).save(ROOT / "preview" / f"f{f:06d}.png")
    elif args.mode == "render":
        render_all(args.workers)
        mux_final()
    elif args.mode == "mux":
        mux_final()
    elif args.mode == "chunk":
        render_chunk(int(args.values[0]), int(args.values[1]))


if __name__ == "__main__":
    main()
