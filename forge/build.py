#!/usr/bin/env python3
"""
KAGENOCH · forge
================
Builds the whole profile — every SVG in assets/ and README.md — from forge/identity.yml.

    python forge/build.py            uses the last GitHub sync in forge/data/github.json (or "awaiting sync")
    python forge/build.py --sample   ACTA with clearly labelled SAMPLE data (local previews only)
    python forge/build.py --live     fetch contributions, languages and repositories from the GitHub
                                     GraphQL API (needs GITHUB_TOKEN; .github/workflows/forge.yml runs it daily)

All text is converted to vector paths with the fonts in forge/fonts (SIL Open Font License 1.1),
so the SVGs look identical in every browser and need no web fonts.
Requirements: Python 3.9+, fonttools, PyYAML. Optional: uharfbuzz (kerning for the display font).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import random
import re
import sys
import time
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

try:
    import uharfbuzz as hb  # optional: proper kerning
except ImportError:  # pragma: no cover
    hb = None

ROOT = Path(__file__).resolve().parent.parent
FORGE = ROOT / "forge"
ASSETS = ROOT / "assets"
EXTRAS = ROOT / "extras"
DATA_FILE = FORGE / "data" / "github.json"
README = ROOT / "README.md"

# ── palette: graphite, bone and brass ───────────────────────────────────────
BG, BG2, BG3 = "#0A0D11", "#0E1217", "#141A21"
GRID1, GRID2 = "#10161C", "#171E27"
LINE, LINE2, LINE3 = "#2A323C", "#1D242C", "#3A444F"
BONE, ASH, DIM = "#E9E3D6", "#A0A8B2", "#7A8490"
BRASS, BRASS2, BRASS3 = "#C9A86A", "#8F7748", "#5A4C31"
GOLD = "#E4C78F"
EMBER, PAPER = "#A33A2E", "#F2E6D4"
LEVELS = [BG3, "#4A3F2A", "#7A6540", "#B08F57", GOLD]          # contribution levels 0..4
LANG_COLORS = [BRASS, "#9AA3AD", "#6B7580", "#4A535E", "#353D47", "#262D36"]
WEEKDAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

FONT_FILES = {
    "d": "Cinzel-700.ttf",            # display
    "t": "Cinzel-600.ttf",            # titles
    "m": "JetBrainsMono-400.ttf",     # mono
    "mm": "JetBrainsMono-500.ttf",    # mono medium
    "mb": "JetBrainsMono-700.ttf",    # mono bold
    "s": "NotoSerifJP-900-seal.ttf",  # seal glyph
}
WARN: set[str] = set()
REDUCED_MOTION = "@media (prefers-reduced-motion: reduce){*{animation:none!important}}"


def n(v: float, nd: int = 2) -> str:
    """Compact number formatting for SVG attributes."""
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def roman(i: int) -> str:
    out = ""
    for val, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                     (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while i >= val:
            out, i = out + sym, i - val
    return out


# ── fonts: shaping + glyph outlines ─────────────────────────────────────────
class Font:
    _cache: dict[str, "Font"] = {}

    def __init__(self, key: str):
        self.key = key
        path = FORGE / "fonts" / FONT_FILES[key]
        tt = TTFont(str(path))
        self.upm = tt["head"].unitsPerEm
        self.gs = tt.getGlyphSet()
        self.cmap = tt.getBestCmap()
        self.order = tt.getGlyphOrder()
        self.hmtx = tt["hmtx"].metrics
        self.paths: dict[str, str] = {}
        self.hb = hb.Font(hb.Face(hb.Blob.from_file_path(str(path)))) if hb else None

    @classmethod
    def get(cls, key: str) -> "Font":
        if key not in cls._cache:
            cls._cache[key] = Font(key)
        return cls._cache[key]

    def shape(self, text: str):
        """[(glyph_name, x_offset, x_advance, y_offset)] in font units."""
        if self.hb is not None:
            buf = hb.Buffer()
            buf.add_str(text)
            buf.guess_segment_properties()
            hb.shape(self.hb, buf, {"kern": True, "liga": False, "clig": False, "calt": False})
            res = [(self.order[i.codepoint], p.x_offset, p.x_advance, p.y_offset)
                   for i, p in zip(buf.glyph_infos, buf.glyph_positions)]
        else:
            res = []
            for ch in text:
                gn = self.cmap.get(ord(ch), ".notdef")
                res.append((gn, 0, self.hmtx[gn][0], 0))
        if any(g[0] == ".notdef" for g in res):
            missing = "".join(ch for ch in text if not ch.isspace() and ord(ch) not in self.cmap)
            WARN.add(f"font '{FONT_FILES[self.key]}' has no glyph for {missing!r}")
        return res

    def path(self, gn: str) -> str:
        if gn not in self.paths:
            pen = SVGPathPen(self.gs, ntos=lambda v: "%d" % round(v))
            self.gs[gn].draw(TransformPen(pen, (1, 0, 0, -1, 0, 0)))  # y-up → y-down
            self.paths[gn] = pen.getCommands()
        return self.paths[gn]


def tw(text: str, fk: str, size: float, track: float = 0.0) -> float:
    """Rendered width in px."""
    f = Font.get(fk)
    g = f.shape(text)
    return sum(a for _, _, a, _ in g) * size / f.upm + track * max(len(g) - 1, 0)


def wrap(text: str, width: float, size: float, fk: str = "m") -> list[str]:
    """Word-wrap for the monospaced font."""
    maxc = max(1, int(width // tw("0", fk, size)))
    lines, cur = [], ""
    for word in text.split():
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= maxc:
            cur += " " + word
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


# ── SVG document with a per-file glyph atlas ────────────────────────────────
class Doc:
    def __init__(self, w: float, h: float, title: str, desc: str = ""):
        self.w, self.h, self.title, self.desc = w, h, title, desc
        self.defs: list[str] = []
        self.parts: list[str] = []
        self.css: list[str] = []
        self._css_keys: set[str] = set()
        self._gids: dict[tuple[str, str], str] = {}
        self._uid = 0

    def uid(self, prefix: str) -> str:
        self._uid += 1
        return f"{prefix}{self._uid}"

    def style(self, key: str, css: str) -> None:
        if key not in self._css_keys:
            self._css_keys.add(key)
            self.css.append(css)

    def gid(self, f: Font, gn: str) -> str:
        k = (f.key, gn)
        if k not in self._gids:
            gid = f"{f.key}{len(self._gids)}"
            self._gids[k] = gid
            self.defs.append(f'<path id="{gid}" d="{f.path(gn)}"/>')
        return self._gids[k]

    def text(self, s: str, x: float, y: float, fk: str, size: float, fill: str | None = None,
             track: float = 0.0, anchor: str = "start", cls: str | None = None,
             opacity: float | None = None) -> str:
        if not s:
            return ""
        f = Font.get(fk)
        glyphs = f.shape(s)
        sc = size / f.upm
        tu = track / sc
        total = sum(a for _, _, a, _ in glyphs) + tu * (len(glyphs) - 1)
        if anchor == "middle":
            x -= total * sc / 2
        elif anchor == "end":
            x -= total * sc
        uses, cx = [], 0.0
        for gn, xo, adv, yo in glyphs:
            if f.path(gn):
                u = f'<use href="#{self.gid(f, gn)}" x="{round(cx + xo)}"'
                uses.append(u + (f' y="{-yo}"/>' if yo else "/>"))
            cx += adv + tu
        a = f' fill="{fill}"' if fill else ""
        if cls:
            a += f' class="{cls}"'
        if opacity is not None:
            a += f' opacity="{opacity}"'
        return f'<g transform="translate({n(x)} {n(y)}) scale({n(sc, 5)})"{a}>{"".join(uses)}</g>'

    def add(self, *parts: str) -> None:
        self.parts.extend(p for p in parts if p)

    def render(self) -> str:
        css = "".join(self.css)
        style = f"<style>{css}{REDUCED_MOTION}</style>" if css else ""
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{n(self.w)}" height="{n(self.h)}" '
                f'viewBox="0 0 {n(self.w)} {n(self.h)}" role="img" aria-labelledby="t d">'
                f'<title id="t">{escape(self.title)}</title><desc id="d">{escape(self.desc)}</desc>'
                f'{style}<defs>{"".join(self.defs)}</defs>{"".join(self.parts)}</svg>\n')


# ── primitives ──────────────────────────────────────────────────────────────
def grid_defs(d: Doc, pid: str, x0: float, y0: float, minor: int = 12, major: int = 60) -> None:
    m = "".join(f"M{i + .5} 0V{major}M0 {i + .5}H{major}" for i in range(minor, major, minor))
    d.defs.append(
        f'<pattern id="{pid}" x="{n(x0)}" y="{n(y0)}" width="{major}" height="{major}" patternUnits="userSpaceOnUse">'
        f'<path d="{m}" fill="none" stroke="{GRID1}"/>'
        f'<path d="M.5 0V{major}M0 .5H{major}" fill="none" stroke="{GRID2}"/></pattern>')


def crosshair(x: float, y: float, r: float = 4.5, arm: float = 8, c: str = LINE3) -> str:
    return (f'<g fill="none" stroke="{c}"><circle cx="{n(x)}" cy="{n(y)}" r="{n(r)}"/>'
            f'<path d="M{n(x - arm)} {n(y)}H{n(x + arm)}M{n(x)} {n(y - arm)}V{n(y + arm)}"/></g>')


def panel(d: Doc, x: float, y: float, w: float, h: float, *, rx: float = 12, inset: float = 12,
          grid: bool = True, corners: bool = True, minor: int = 12, major: int = 60):
    """Outer card + drafting grid + inner rule + CAD crosshairs. Returns the inner box."""
    d.add(f'<rect x="{n(x + .5)}" y="{n(y + .5)}" width="{n(w - 1)}" height="{n(h - 1)}" rx="{n(rx)}" '
          f'fill="{BG}" stroke="{LINE}"/>')
    ix, iy, iw, ih = x + inset, y + inset, w - 2 * inset, h - 2 * inset
    if grid:
        pid = d.uid("grid")
        grid_defs(d, pid, ix, iy, minor, major)
        d.add(f'<rect x="{n(ix)}" y="{n(iy)}" width="{n(iw)}" height="{n(ih)}" fill="url(#{pid})"/>')
    d.add(f'<rect x="{n(ix + .5)}" y="{n(iy + .5)}" width="{n(iw - 1)}" height="{n(ih - 1)}" fill="none" stroke="{LINE2}"/>')
    if corners:
        d.add(*(crosshair(cx, cy) for cx, cy in ((ix, iy), (ix + iw, iy), (ix, iy + ih), (ix + iw, iy + ih))))
    return ix, iy, iw, ih


def hrule(x1: float, x2: float, y: float, c: str = LINE) -> str:
    return f'<path d="M{n(x1)} {n(y + .5)}H{n(x2)}" stroke="{c}"/>'


def diamond(x: float, y: float, s: float, fill: str = "none", stroke: str | None = None, sw: float = 1) -> str:
    st = f' stroke="{stroke}" stroke-width="{n(sw)}"' if stroke else ""
    return (f'<path d="M{n(x)} {n(y - s)}L{n(x + s)} {n(y)}L{n(x)} {n(y + s)}L{n(x - s)} {n(y)}Z" '
            f'fill="{fill}"{st}/>')


def led(d: Doc, x: float, y: float, c: str = BRASS, r: float = 3.2) -> str:
    d.style("led", ".led{animation:led 2.6s ease-in-out infinite}@keyframes led{50%{opacity:.35}}")
    return (f'<g class="led"><circle cx="{n(x)}" cy="{n(y)}" r="{n(r * 2.3)}" fill="{c}" opacity=".16"/>'
            f'<circle cx="{n(x)}" cy="{n(y)}" r="{n(r)}" fill="{c}"/></g>')


def chip_w(label: str, size: float, primary: bool) -> float:
    return tw(label, "mm" if primary else "m", size) + 22 + (13 if primary else 0)


def chip(d: Doc, x: float, y: float, label: str, size: float = 12.5, primary: bool = False):
    h = round(size * 2.1)
    w = chip_w(label, size, primary)
    s = (f'<rect x="{n(x + .5)}" y="{n(y + .5)}" width="{n(w - 1)}" height="{h - 1}" rx="3" '
         f'fill="{BG2}" stroke="{BRASS2 if primary else LINE}"/>')
    lead = 0
    if primary:
        s += diamond(x + 12, y + h / 2, 3, fill=BRASS)
        lead = 13
    s += d.text(label, x + 11 + lead, y + h / 2 + size * 0.36, "mm" if primary else "m", size,
                BONE if primary else ASH)
    return s, w


# ── original line icons (32×32 design box) ──────────────────────────────────
def _neural(c, a):
    layers = [[(6, 10), (6, 22)], [(16, 5), (16, 16), (16, 27)], [(26, 11), (26, 21)]]
    s = "".join(f'<path d="M{p[0]} {p[1]}L{q[0]} {q[1]}" opacity=".5"/>'
                for l1, l2 in zip(layers, layers[1:]) for p in l1 for q in l2)
    for li, layer in enumerate(layers):
        for j, (px, py) in enumerate(layer):
            s += f'<circle cx="{px}" cy="{py}" r="2.6" fill="{BG}" stroke="{a if (li, j) == (1, 1) else c}"/>'
    return s


def _server(c, a):
    s = ""
    for i, y in enumerate((4, 12.5, 21)):
        s += (f'<rect x="4" y="{y}" width="24" height="7" rx="1.6"/>'
              f'<circle cx="8.5" cy="{y + 3.5}" r="1.15" fill="{a if i == 0 else c}" stroke="none"/>'
              f'<path d="M14 {y + 3.5}H24" opacity=".55"/>')
    return s


def _window(c, a):
    return ('<rect x="3" y="5" width="26" height="22" rx="2"/><path d="M3 10.5H29"/>'
            f'<circle cx="6.5" cy="7.8" r="1" fill="{a}" stroke="none"/><circle cx="9.6" cy="7.8" r="1" fill="{c}" stroke="none"/>'
            '<rect x="6.5" y="14" width="8.5" height="9.5" rx="1"/><path d="M18.5 15H26M18.5 18.8H26M18.5 22.6H23"/>')


def _cube(c, a):
    return ('<path d="M16 4L27 10L16 16L5 10Z"/><path d="M5 10V22L16 28L27 22V10"/><path d="M16 16V28"/>'
            f'<path d="M10.5 13V20.5M21.5 13V20.5" stroke="{a}" opacity=".9"/>')


def _news(c, a):
    return ('<rect x="4" y="4" width="17" height="23" rx="1.5"/><path d="M7.5 9H17.5M7.5 13H17.5M7.5 17H12.5"/>'
            f'<circle cx="21" cy="20" r="6" fill="{BG}"/><path d="M25.3 24.3L29 28"/>'
            f'<path d="M18.2 20.2L20.3 22.3L23.9 18.2" stroke="{a}"/>')


def _leaf(c, a):
    return ('<path d="M16 29C7 24 5 14 9 5C17 6 25 10 26 19C26.5 25 21.5 29 16 29Z"/>'
            '<path d="M16 29L11.5 11M13.6 19.2L20.2 16M12.5 15L8.8 12.6M15 23.6L21.6 22.2" opacity=".75"/>'
            f'<path d="M2 17H30" stroke="{a}" stroke-dasharray="1.6 2.4"/>')


def _pin(c, a):
    return (f'<circle cx="16" cy="22" r="3.5" stroke="{a}"/><circle cx="16" cy="22" r="7" stroke="{a}" opacity=".55"/>'
            f'<circle cx="16" cy="22" r="10.5" stroke="{a}" opacity=".28"/>'
            f'<path d="M16 22C16 22 9.8 15.6 9.8 10.4A6.2 6.2 0 0 1 22.2 10.4C22.2 15.6 16 22 16 22Z" fill="{BG}"/>'
            '<circle cx="16" cy="10.4" r="2.1"/>')


def _cart(c, a):
    return ('<path d="M3 6H7L10.5 20H24.5L28 10H8.3"/><circle cx="12.5" cy="25" r="2"/><circle cx="22.5" cy="25" r="2"/>'
            f'<path d="M13.5 15H23.5" stroke="{a}"/>')


def _mail(c, a):
    return f'<rect x="4" y="8" width="24" height="17" rx="2"/><path d="M4.8 9L16 18L27.2 9" stroke="{a}"/>'


def _card(c, a):
    return ('<rect x="3.5" y="7" width="25" height="18" rx="2"/><circle cx="11" cy="14" r="3"/>'
            '<path d="M6.5 22C7.2 19 9 17.6 11 17.6S14.8 19 15.5 22"/>'
            f'<path d="M19 13H25M19 17H25M19 21H23" stroke="{a}"/>')


def _globe(c, a):
    return ('<circle cx="16" cy="16" r="11"/><ellipse cx="16" cy="16" rx="4.8" ry="11"/>'
            f'<path d="M5 16H27M7 10H25M7 22H25" opacity=".7"/><circle cx="16" cy="16" r="1.5" fill="{a}" stroke="none"/>')


def _doc(c, a):
    return (f'<path d="M8 4H19L25 10V28H8Z"/><path d="M19 4V10H25"/>'
            f'<path d="M11.5 15H21.5M11.5 19H21.5M11.5 23H17" stroke="{a}"/>')


def _lock(c, a):
    return ('<rect x="7" y="14" width="18" height="13" rx="2"/><path d="M11 14V10.5A5 5 0 0 1 21 10.5V14"/>'
            f'<circle cx="16" cy="20.5" r="1.7" fill="{a}" stroke="none"/>')


def _arrow(c, a):
    return '<path d="M9 23L23 9M12.5 9H23V19.5"/>'


def _eye(c, a):
    return ('<path d="M3.5 16C7 10 11.2 7.2 16 7.2S25 10 28.5 16C25 22 20.8 24.8 16 24.8S7 22 3.5 16Z"/>'
            f'<circle cx="16" cy="16" r="4.8"/><circle cx="16" cy="16" r="1.7" fill="{a}" stroke="none"/>'
            f'<path d="M3 7V3H7M25 3H29V7M29 25V29H25M7 29H3V25" stroke="{a}"/>')


def _chat(c, a):
    return ('<path d="M5 6H27V21H14L8 26V21H5Z"/>'
            f'<path d="M9.5 11.5H22.5M9.5 15.5H18" stroke="{a}"/>')


def _chart(c, a):
    return ('<path d="M4 4V28H28"/><rect x="8" y="17" width="4" height="8"/><rect x="15" y="11" width="4" height="14"/>'
            f'<rect x="22" y="14" width="4" height="11"/><path d="M8 12L15 7L22 10L28 5" stroke="{a}"/>')


ICONS = {"neural": _neural, "server": _server, "window": _window, "cube": _cube, "news": _news, "leaf": _leaf,
         "pin": _pin, "cart": _cart, "mail": _mail, "card": _card, "globe": _globe, "doc": _doc,
         "lock": _lock, "arrow": _arrow, "eye": _eye, "chat": _chat, "chart": _chart}


def icon(kind: str, x: float, y: float, s: float = 32, c: str = ASH, a: str = BRASS, sw: float = 1.4) -> str:
    if kind not in ICONS:
        WARN.add(f"unknown icon '{kind}' — using 'doc' (available: {', '.join(sorted(ICONS))})")
        kind = "doc"
    k = s / 32
    return (f'<g transform="translate({n(x)} {n(y)}) scale({n(k, 4)})" fill="none" stroke="{c}" '
            f'stroke-width="{n(sw / k, 3)}" stroke-linecap="round" stroke-linejoin="round">{ICONS[kind](c, a)}</g>')


# ── the sigil (original emblem) ─────────────────────────────────────────────
def _pt(r: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return r * math.sin(a), -r * math.cos(a)


def ring_text(d: Doc, items: list[str], r: float, size: float, fill: str) -> str:
    """Text set around a circle (reads clockwise over the top), separated by diamonds."""
    f = Font.get("t")
    sc = size / f.upm
    seq = []
    for it in items:
        seq += [("g", gn, adv * sc) for gn, _, adv, _ in f.shape(it)]
        seq.append(("sep", None, size * 1.6))
    circ = 2 * math.pi * r
    extra = (circ - sum(w for *_, w in seq)) / len(seq)
    out, pos = [], 0.0
    for kind, gn, w in seq:
        slot = w + extra
        ang = (pos + slot / 2) / circ * 360
        if kind == "g" and f.path(gn):
            out.append(f'<use href="#{d.gid(f, gn)}" transform="rotate({n(ang, 3)}) '
                       f'translate({n(-w / 2, 3)} {n(-r, 3)}) scale({n(sc, 5)})"/>')
        elif kind == "sep":
            rr, s = r + size * 0.36, size * 0.2
            out.append(f'<path transform="rotate({n(ang, 3)})" d="M0 {n(-rr - s)}L{n(s)} {n(-rr)}L0 {n(-rr + s)}'
                       f'L{n(-s)} {n(-rr)}Z" fill="{BRASS}"/>')
        pos += slot
    return (f'<g class="sg-ins" fill="{fill}"><circle r="{n(r + size)}" fill="none"/>' + "".join(out) + "</g>")


def sigil(d: Doc, cx: float, cy: float, R: float, *, inscription: bool = True, detail: bool = True,
          anim: bool = True, items: list[str] | None = None) -> None:
    """Halo + drafting dial + inscription + K-monogram: a blade that is also a scribe's nib,
    with circuit-trace arms and a brass core."""
    k = R / 120.0

    def sw(px: float) -> str:  # stroke width in local units, never thinner than ~0.9px on screen
        return n(max(px * k, 0.9) / k, 3)

    if anim:
        d.style("sigil",
                ".sg-dial{animation:sgspin 150s linear infinite;transform-box:fill-box;transform-origin:center}"
                ".sg-ins{animation:sgspin 240s linear infinite reverse;transform-box:fill-box;transform-origin:center}"
                ".sg-core{animation:sgpulse 3.6s ease-in-out infinite;transform-box:fill-box;transform-origin:center}"
                "@keyframes sgspin{to{transform:rotate(360deg)}}"
                "@keyframes sgpulse{0%,100%{opacity:.30;transform:scale(1)}50%{opacity:.06;transform:scale(1.7)}}")
    disc = d.uid("disc")
    d.defs.append(f'<radialGradient id="{disc}"><stop offset="0" stop-color="#18202A"/>'
                  f'<stop offset="1" stop-color="{BG}"/></radialGradient>')
    P = [f'<circle r="117" fill="{BG}" stroke="{LINE}" stroke-width="{sw(1)}"/>']
    if detail:
        ticks = []
        for i in range(72):
            r1, r2 = (100, 113) if i % 6 == 0 else (105.5, 110.5)
            (x1, y1), (x2, y2) = _pt(r1, i * 5), _pt(r2, i * 5)
            ticks.append(f"M{n(x1)} {n(y1)}L{n(x2)} {n(y2)}")
        tris = ""
        for deg in (0, 90, 180, 270):
            (tx, ty), (bx, by) = _pt(104, deg), _pt(113.5, deg)
            ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            tris += (f'<path d="M{n(tx)} {n(ty)}L{n(bx + 3.6 * ca)} {n(by + 3.6 * sa)}'
                     f'L{n(bx - 3.6 * ca)} {n(by - 3.6 * sa)}Z" fill="{BRASS2}"/>')
        P.append(f'<g class="sg-dial"><circle r="117" fill="none"/>'
                 f'<path d="{"".join(ticks)}" stroke="{LINE3}" stroke-width="{sw(1)}"/>{tris}</g>')
    if inscription:
        P.append(ring_text(d, items or ["EX UMBRA IN LUCEM", "KAGENOCH", "MMXXVI"], 89, 11.5, BRASS2))
    # halo
    P.append(f'<circle r="80" fill="url(#{disc})" stroke="{BRASS}" stroke-width="{sw(1.3)}"/>')
    P.append(f'<circle r="74.5" fill="none" stroke="{LINE2}" stroke-width="{sw(1)}"/>')
    P += [diamond(*_pt(80, deg), 3.2, fill=BRASS) for deg in (0, 90, 180, 270)]
    # monogram — blade/nib stem
    bx = -14
    P.append(f'<g fill="{BONE}">'
             f'{diamond(bx, -61, 5, fill=BONE)}'
             f'<rect x="{bx - 2.5}" y="-55" width="5" height="12"/>'
             f'<path d="M{bx - 20} -40L{bx - 16} -43.5H{bx + 16}L{bx + 20} -40L{bx + 16} -36.5H{bx - 16}Z"/>'
             f'<path d="M{bx - 5} -36.5H{bx + 5}V38L{bx} 62L{bx - 5} 38Z"/></g>')
    P.append(f'<path d="M{bx} 61V43" stroke="{BG2}" stroke-width="1.6"/><circle cx="{bx}" cy="40.5" r="2.4" fill="{BG2}"/>')
    # circuit arms
    P.append(f'<path d="M{bx + 5} 0L28 -37M{bx + 5} 0L28 37" fill="none" stroke="{BONE}" stroke-width="5.5"/>')
    P.append(f'<path d="M10 -19H21M10 19H21" fill="none" stroke="{BONE}" stroke-width="2.2"/>')
    P.append(f'<circle cx="23.6" cy="-19" r="2.3" fill="{BRASS}"/><circle cx="23.6" cy="19" r="2.3" fill="{BRASS}"/>')
    P.append(f'<g fill="{BG2}" stroke="{BRASS}" stroke-width="1.8"><circle cx="31" cy="-40" r="4.6"/>'
             f'<circle cx="31" cy="40" r="4.6"/></g>')
    # core
    P.append(f'<circle class="sg-core" cx="{bx}" cy="0" r="13" fill="{BRASS}" opacity=".3"/>')
    P.append(diamond(bx, 0, 6.8, fill=BRASS) + diamond(bx, 0, 2.6, fill=GOLD))
    d.add(f'<g transform="translate({n(cx)} {n(cy)}) scale({n(k, 4)})">{"".join(P)}</g>')


def seal(d: Doc, cx: float, cy: float, s: float = 48, rot: float = -7, char: str = "影") -> str:
    h = s / 2
    i = s * 0.085
    return (f'<g transform="translate({n(cx)} {n(cy)}) rotate({n(rot)})">'
            f'<rect x="{n(-h)}" y="{n(-h)}" width="{n(s)}" height="{n(s)}" rx="{n(s * 0.07)}" fill="{EMBER}"/>'
            f'<rect x="{n(-h + i)}" y="{n(-h + i)}" width="{n(s - 2 * i)}" height="{n(s - 2 * i)}" rx="{n(s * 0.04)}" '
            f'fill="none" stroke="{PAPER}" stroke-opacity=".55" stroke-width="{n(max(1, s * 0.025))}"/>'
            + d.text(char, 0, s * 0.62 * 0.36, "s", s * 0.62, PAPER, anchor="middle") + "</g>")


# ── typing line (pure CSS, cycles through phrases) ──────────────────────────
def typing(d: Doc, phrases: list[str], x: float, y: float, size: float, fk: str = "mm", fill: str = BONE) -> None:
    N = len(phrases)
    T = 4.2 * N
    seg = 100.0 / N
    cw = tw("0", fk, size)
    cur = []
    for i, ph in enumerate(phrases):
        k, w = len(ph), len(ph) * cw
        a, b, c, e = i * seg, i * seg + seg * .30, i * seg + seg * .80, i * seg + seg * .92
        cid = f"tw{i}"
        d.defs.append(f'<clipPath id="{cid}c"><rect class="{cid}" x="{n(x)}" y="{n(y - size * 1.05)}" '
                      f'width="{n(w)}" height="{n(size * 1.5)}"/></clipPath>')
        d.add(f'<g clip-path="url(#{cid}c)">' + d.text(ph, x, y, fk, size, fill) + "</g>")
        st = f"animation-timing-function:steps({k},end)"
        fr = ([] if a == 0 else ["0%{transform:scaleX(0)}"]) + [
            f"{n(a, 3)}%{{transform:scaleX(0);{st}}}", f"{n(b, 3)}%{{transform:scaleX(1)}}",
            f"{n(c, 3)}%{{transform:scaleX(1);{st}}}", f"{n(e, 3)}%{{transform:scaleX(0)}}",
            "100%{transform:scaleX(0)}"]
        d.style(cid, f".{cid}{{transform-box:fill-box;transform-origin:0 0;animation:{cid} {n(T)}s linear infinite}}"
                     f"@keyframes {cid}{{{''.join(fr)}}}")
        cur += [f"{n(a, 3)}%{{transform:translateX(0);{st}}}", f"{n(b, 3)}%{{transform:translateX({n(w)}px)}}",
                f"{n(c, 3)}%{{transform:translateX({n(w)}px);{st}}}", f"{n(e, 3)}%{{transform:translateX(0)}}"]
    cur.append("100%{transform:translateX(0)}")
    d.style("twcur", f".twcur{{animation:twcur {n(T)}s linear infinite}}@keyframes twcur{{{''.join(cur)}}}"
                     ".twblink{animation:twblink 1.05s steps(1) infinite}@keyframes twblink{50%{opacity:0}}")
    d.add(f'<g class="twblink"><rect class="twcur" x="{n(x + 1)}" y="{n(y - size * .84)}" width="{n(cw * .56)}" '
          f'height="{n(size * 1.02)}" fill="{BRASS}" opacity=".85"/></g>')


# ── assets ──────────────────────────────────────────────────────────────────
def build_hero(idn: dict) -> str:
    W, H = 1000, 420
    d = Doc(W, H, f"{idn['callsign']} — {idn['short_name']}, {idn['class']}",
            f"{idn['class']} · {idn['disciplines']} · {idn['base']}. Motto: {idn['motto']}.")
    ix, iy, iw, ih = panel(d, 0, 0, W, H)
    sy = iy + 30
    d.add(hrule(ix, ix + iw, sy))
    d.add(d.text(f"DWG NO. {idn['drawing_no']}  ·  REV {idn['year_roman']}  ·  SCALE 1:1",
                 ix + 18, iy + 19.5, "m", 10.5, DIM, track=1.2))
    url = f"github.com/{idn['github_user']}"
    d.add(d.text(url, ix + iw - 18, iy + 19.5, "m", 10.5, ASH, track=.4, anchor="end"))
    d.add(led(d, ix + iw - 18 - tw(url, "m", 10.5, .4) - 13, iy + 15.6))

    # left column: label, wordmark, dimension line with motto, typing roles, tagline
    lx = ix + 30
    d.add(d.text("SPECIFICATION  //  OPERATOR IDENTITY", lx, sy + 36, "mm", 10.5, BRASS, track=2))
    wm, ws, wt = idn["callsign"], 74, 6
    ww = tw(wm, "d", ws, wt)
    wy = sy + 112
    d.add(d.text(wm, lx - 2, wy, "d", ws, BONE, track=wt))
    dy, x1, x2 = wy + 26, lx, lx - 2 + ww
    ms, mt = 11, 5.2
    mid = (x1 + x2) / 2
    gap = tw(idn["motto"], "t", ms, mt) / 2 + 12
    d.add(f'<g fill="none" stroke="{BRASS2}"><path d="M{n(x1)} {wy + 12}V{dy + 7}M{n(x2)} {wy + 12}V{dy + 7}"/>'
          f'<path d="M{n(x1)} {dy}H{n(mid - gap)}M{n(mid + gap)} {dy}H{n(x2)}"/></g>'
          f'<path d="M{n(x1)} {dy}l7 -2.6v5.2zM{n(x2)} {dy}l-7 -2.6v5.2z" fill="{BRASS2}"/>')
    d.add(d.text(idn["motto"], mid, dy + 3.9, "t", ms, BRASS, track=mt, anchor="middle"))
    ty = dy + 50
    d.add(d.text(">", lx, ty, "mb", 17, BRASS))
    typing(d, idn["roles"], lx + 22, ty, 17)
    for i, line in enumerate(idn["tagline"]):
        d.add(d.text(line, lx, ty + 36 + i * 20, "m", 13, ASH))

    # right: the sigil + caption + seal stamp
    scx, scy, R = 806, 178, 112
    sigil(d, scx, scy, R)
    d.add(d.text("FIG. I  ·  SIGILLUM", scx, scy + R + 23, "m", 9.5, DIM, track=1.8, anchor="middle"))

    # title block
    by = iy + ih - 84
    d.add(hrule(ix, ix + iw, by))
    cells = [("OPERATOR", idn["short_name"]), ("CLASS", idn["class"]), ("BASE", idn["base"]),
             ("DISCIPLINES", idn["disciplines"]), ("STATUS", idn["status"])]
    cw = iw / len(cells)
    for i, (lab, val) in enumerate(cells):
        x = ix + i * cw
        if i:
            d.add(f'<path d="M{n(x + .5)} {n(by)}V{n(iy + ih)}" stroke="{LINE}"/>')
        d.add(d.text(lab, x + 18, by + 28, "m", 9.5, DIM, track=1.8))
        vx = x + 18
        if lab == "STATUS":
            d.add(led(d, vx + 4, by + 52.5))
            vx += 16
        d.add(d.text(fit(val, "mm", 13.5, x + cw - 12 - vx), vx, by + 57, "mm", 13.5, BONE))
    if idn.get("seal"):
        d.add(seal(d, 942, 296, 46, -7, idn["seal"]))
    return d.render()


def build_section(idn: dict, i: int, sec: dict, total: int) -> str:
    W, H = 1000, 64
    d = Doc(W, H, f"{roman(i)} · {sec['latin']} — {sec['en']}")
    d.add(f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="10" fill="{BG}" stroke="{LINE}"/>')
    cy = H / 2
    d.add(diamond(38, cy, 17, fill=BG2, stroke=BRASS2), diamond(38, cy, 21, stroke=LINE2))
    d.add(d.text(roman(i), 38, cy + 5.1, "t", 14.5 if len(roman(i)) < 3 else 12, BRASS, anchor="middle"))
    tx = 78
    d.add(d.text(sec["latin"], tx, cy + 7.7, "t", 22, BONE, track=4.5))
    sx = tx + tw(sec["latin"], "t", 22, 4.5) + 16
    d.add(d.text("// " + sec["en"], sx, cy + 4.7, "m", 13, ASH))
    lab = f"SEC. {roman(i)} / {roman(total)}"
    lw = tw(lab, "m", 10, 1.6)
    d.add(d.text(lab, W - 26, cy + 3.6, "m", 10, DIM, track=1.6, anchor="end"))
    lx1 = sx + tw("// " + sec["en"], "m", 13) + 18
    lx2 = W - 26 - lw - 18
    if lx2 > lx1:
        d.add(f'<path d="M{n(lx1)} {cy + .5}H{n(lx2)}" stroke="{LINE}" stroke-dasharray="2 5"/>',
              diamond(lx2 + 6, cy + .5, 2.2, fill=BRASS2))
    return d.render()


def _slab(sx: float, sy: float, a: float, b: float, t: float, core: bool) -> str:
    """One plate of the exploded stack (flat isometric), with a drafting grid on its top face."""
    edge = BRASS if core else LINE3
    s = (f'<path d="M{n(sx - a)} {n(sy)}L{n(sx)} {n(sy + b)}V{n(sy + b + t)}L{n(sx - a)} {n(sy + t)}Z" fill="#0D1116" stroke="{LINE2}"/>'
         f'<path d="M{n(sx)} {n(sy + b)}L{n(sx + a)} {n(sy)}V{n(sy + t)}L{n(sx)} {n(sy + b + t)}Z" fill="#090C10" stroke="{LINE2}"/>'
         f'<path d="M{n(sx)} {n(sy - b)}L{n(sx + a)} {n(sy)}L{n(sx)} {n(sy + b)}L{n(sx - a)} {n(sy)}Z" '
         f'fill="{"#16140F" if core else "#11161C"}" stroke="{edge}"/>')
    k = 50.0
    grid = "".join(f"M{u} -{k}V{k}M-{k} {u}H{k}" for u in (-30, -10, 10, 30))
    s += (f'<g transform="translate({n(sx)} {n(sy)}) matrix({n(a / (2 * k), 4)} {n(b / (2 * k), 4)} '
          f'{n(-a / (2 * k), 4)} {n(b / (2 * k), 4)} 0 0)">'
          f'<path d="{grid}" fill="none" stroke="{BRASS3 if core else LINE2}" vector-effect="non-scaling-stroke"/>')
    if core:
        s += (f'<rect class="corepulse" x="-14" y="-14" width="28" height="28" fill="{BRASS}" opacity=".35"/>'
              f'<rect x="-7" y="-7" width="14" height="14" fill="{BRASS}"/>')
    s += "</g>"
    if core:  # brass front edges
        s += f'<path d="M{n(sx - a)} {n(sy)}L{n(sx)} {n(sy + b)}L{n(sx + a)} {n(sy)}" fill="none" stroke="{GOLD}" stroke-width="1.2"/>'
    return s


def build_stack(idn: dict) -> str:
    """Tech stack as an exploded view: one plate per layer, leader lines to its components."""
    W, layers = 1000, idn["stack"]
    csz, rgap, cgap, gap = 12.5, 8, 8, 14
    ch = round(csz * 2.1)
    list_x = 12 + 300
    list_w = W - 12 - 18 - list_x

    def rows_for(items):
        rows, x = 1, 0.0
        for label, primary in items:
            w = chip_w(label, csz, primary)
            if x and x + w > list_w:
                rows, x = rows + 1, 0.0
            x += w + cgap
        return rows

    blocks = [34 + r * ch + (r - 1) * rgap + 16 for r in (rows_for(m["items"]) for m in layers)]
    y0 = 12 + 34 + 26
    H = y0 + sum(blocks) + gap * (len(blocks) - 1) + 52 + 12
    total = sum(len(m["items"]) for m in layers)
    alt = "; ".join(f"{m['en']}: " + ", ".join(it[0] for it in m["items"]) for m in layers)
    d = Doc(W, H, "Tech stack — ARMAMENTARIUM (exploded view)", alt)
    ix, iy, iw, ih = panel(d, 0, 0, W, H)
    d.add(hrule(ix, ix + iw, iy + 34))
    d.add(d.text("ARMAMENTARIUM  ·  EXPLODED VIEW", ix + 18, iy + 21.5, "mm", 10.5, BRASS, track=2))
    d.add(d.text(f"{len(layers)} LAYERS  ·  {total} COMPONENTS", ix + iw - 18, iy + 21.5, "m", 10.5, DIM,
                 track=1.4, anchor="end"))
    d.style("flow", ".flow{stroke-dasharray:3 6;animation:flow 1.1s linear infinite}@keyframes flow{to{stroke-dashoffset:-9}}"
                    ".corepulse{animation:corepulse 3.2s ease-in-out infinite;transform-box:fill-box;transform-origin:center}"
                    "@keyframes corepulse{0%,100%{opacity:.35;transform:scale(1)}50%{opacity:.08;transform:scale(1.9)}}")
    sx, a, b, t = ix + 150, 112, 30, 10
    ys, y = [], y0
    for h in blocks:
        ys.append(y)
        y += h + gap
    centers = [yk + 14 for yk in ys]
    # data-flow line between plates (drawn first, plates sit on top)
    flow = "".join(f"M{n(sx)} {n(c1 + b + t)}V{n(c2 - b)}" for c1, c2 in zip(centers, centers[1:]))
    d.add(f'<path d="{flow}" stroke="{LINE3}"/><path class="flow" d="{flow}" stroke="{BRASS}"/>')
    for k, m in enumerate(layers):
        yk, cy, core = ys[k], centers[k], bool(m.get("core"))
        d.add(_slab(sx, cy, a, b, t, core))
        # leader from the plate's right vertex to the component list
        lc = BRASS2 if core else LINE3
        d.add(f'<path d="M{n(sx + a + 5)} {n(cy + .5)}H{n(list_x - 16)}" stroke="{lc}" stroke-dasharray="{"none" if core else "2 4"}"/>'
              f'<circle cx="{n(sx + a + 5)}" cy="{n(cy + .5)}" r="2" fill="{lc}"/>'
              f'<circle cx="{n(list_x - 13)}" cy="{n(cy + .5)}" r="3" fill="{BG}" stroke="{lc}"/>')
        tag = m["code"]
        tgw = tw(tag, "mm", 9.5, 1.2) + 14
        d.add(f'<rect x="{n(list_x + .5)}" y="{n(yk + 6.5)}" width="{n(tgw)}" height="17" rx="2" '
              f'fill="{BRASS if core else "none"}" stroke="{BRASS2}"/>')
        d.add(d.text(tag, list_x + 7, yk + 18.6, "mm", 9.5, BG if core else BRASS, track=1.2))
        tx = list_x + tgw + 12
        d.add(d.text(m["latin"], tx, yk + 21, "t", 16, BONE, track=3))
        d.add(d.text("— " + m["en"], tx + tw(m["latin"], "t", 16, 3) + 12, yk + 19.5, "m", 11.5, ASH))
        if core:
            d.add(d.text("CORE", list_x + list_w - 36, yk + 19, "mm", 9, BRASS, track=1.8, anchor="end"))
        d.add(icon(m["icon"], list_x + list_w - 26, yk + 2, 26, BRASS if core else ASH, BRASS, 1.2))
        cx, cyy = list_x, yk + 32
        for label, primary in m["items"]:
            w = chip_w(label, csz, primary)
            if cx > list_x and cx + w > list_x + list_w:
                cx, cyy = list_x, cyy + ch + rgap
            s, w = chip(d, cx, cyy, label, csz, primary)
            d.add(s)
            cx += w + cgap
        if k < len(layers) - 1:
            d.add(hrule(list_x, list_x + list_w, yk + blocks[k] + gap / 2 - .5, LINE2))
    d.add(d.text("EXPLODED VIEW", sx, centers[-1] + b + t + 26, "m", 9.5, DIM, track=1.8, anchor="middle"))
    ly = iy + ih - 22
    d.add(diamond(ix + 24, ly - 3.5, 3, fill=BRASS))
    d.add(d.text("PRIMARY — DAILY DRIVER", ix + 34, ly, "m", 9.5, DIM, track=1.4))
    x2 = ix + 34 + tw("PRIMARY — DAILY DRIVER", "m", 9.5, 1.4) + 26
    d.add(f'<rect x="{n(x2)}" y="{n(ly - 8)}" width="9" height="9" rx="1.5" fill="none" stroke="{LINE3}"/>')
    d.add(d.text("WORKING KNOWLEDGE", x2 + 16, ly, "m", 9.5, DIM, track=1.4))
    d.add(d.text("REV " + idn["year_roman"], ix + iw - 18, ly, "m", 9.5, DIM, track=1.4, anchor="end"))
    return d.render()


def fit(text: str, fk: str, size: float, maxw: float, track: float = 0.0) -> str:
    """Truncate with an ellipsis until the text fits maxw."""
    if tw(text, fk, size, track) <= maxw:
        return text
    while text and tw(text + "…", fk, size, track) > maxw:
        text = text[:-1]
    return text.rstrip(" ·,;:—-") + "…"


def wrap_clip(text: str, width: float, size: float, max_lines: int, fk: str = "m") -> list[str]:
    lines = wrap(text, width, size, fk)
    if len(lines) <= max_lines:
        return lines
    keep = lines[:max_lines]
    keep[-1] = fit(keep[-1] + " " + lines[max_lines], fk, size, width)
    return keep


def build_card(i: int, total: int, c: dict) -> str:
    """One OPERA sheet. c comes from a fixed entry, a fallback entry or a live repository."""
    W, H = 500, 280
    url, live = c.get("url", ""), c.get("auto", False)
    status_alt = "public repository" if url else c.get("status_text", "")
    d = Doc(W, H, f"{c['title'].title()} — {c.get('subtitle', '')}",
            f"{c.get('desc', '')} Stack: {', '.join(c.get('tech', []))}. Status: {status_alt}.")
    ix, iy, iw, ih = panel(d, 0, 0, W, H, inset=10, minor=10, major=50)
    sy = iy + 28
    d.add(hrule(ix, ix + iw, sy))
    tag = f"SHEET {i:02d}"
    tgw = tw(tag, "mb", 9.5, 1.2) + 14
    d.add(f'<rect x="{n(ix + 14)}" y="{n(iy + 7)}" width="{n(tgw)}" height="15" rx="2" fill="{BRASS}"/>')
    d.add(d.text(tag, ix + 21, iy + 18.2, "mb", 9.5, BG, track=1.2))
    dwg = f"DWG-OP-{i:02d} / {total:02d}"
    d.add(d.text(dwg, ix + 14 + tgw + 10, iy + 18.5, "m", 9.5, DIM, track=1.2))
    after = ix + 14 + tgw + 10 + tw(dwg, "m", 9.5, 1.2) + 12
    if live:
        d.add(d.text("· LIVE", after, iy + 18.5, "mm", 9.5, BRASS, track=1.2))
        after += tw("· LIVE", "mm", 9.5, 1.2) + 12
    dom = fit(c.get("domain", ""), "m", 9.5, ix + iw - 14 - after, 1.4)
    d.add(d.text(dom, ix + iw - 14, iy + 18.5, "m", 9.5, ASH, track=1.4, anchor="end"))
    d.add(icon(c.get("icon", "doc"), ix + iw - 16 - 50, sy + 16, 50, ASH, BRASS, 1.4))
    ts, maxw = 20.0, iw - 28 - 66
    while tw(c["title"], "d", ts, 1.5) > maxw and ts > 14:
        ts -= .5
    d.add(d.text(fit(c["title"], "d", ts, maxw, 1.5), ix + 14, sy + 44, "d", ts, BONE, track=1.5))
    d.add(d.text(fit(c.get("subtitle", ""), "m", 11.5, maxw), ix + 14, sy + 66, "m", 11.5, BRASS))
    for j, line in enumerate(wrap_clip(c.get("desc", ""), iw - 28, 12, 3)):
        d.add(d.text(line, ix + 14, sy + 98 + j * 18, "m", 12, ASH))
    cx = ix + 14
    for t in c.get("tech", []):
        if cx + chip_w(t, 10.5, False) > ix + iw - 14:
            break
        s, w = chip(d, cx, sy + 148, t, 10.5)
        d.add(s)
        cx += w + 6
    by = iy + ih - 34
    d.add(hrule(ix, ix + iw, by))
    right_edge = ix + iw - 14
    if url:
        d.add(led(d, ix + 20, by + 17.5))
        stars = int(c.get("stars") or 0)
        status = "OPEN SOURCE" + (f"  ·  {stars} STAR{'S' if stars != 1 else ''}" if stars else "")
        d.add(icon("arrow", ix + iw - 30, by + 9, 16, BRASS, BRASS, 1.5))
        right_edge = ix + iw - 36
    elif c.get("status") == "classified":
        d.add(icon("lock", ix + 12, by + 9, 16, BRASS, BRASS, 1.3))
        status = c.get("status_text", "PRIVATE")
    else:
        d.add(diamond(ix + 20, by + 17.5, 4, stroke=BRASS, sw=1.2))
        status = c.get("status_text", "")
    d.add(d.text(status, ix + 34, by + 21.2, "mm", 9.5, BONE if url else ASH, track=1.4))
    d.add(d.text(c.get("year", ""), right_edge, by + 21.2, "m", 9.5, DIM, track=1.4, anchor="end"))
    return d.render()


def build_codex(idn: dict) -> str:
    W, arts = 1000, idn["codex"]
    cw, ch, gy = (W - 24 - 36 - 16) / 2, 70, 12
    rows = math.ceil((len(arts) + 1) / 2)
    H = 12 + 34 + 16 + rows * ch + (rows - 1) * gy + 18 + 12
    d = Doc(W, H, "CODEX — engineering doctrine",
            " ".join(f"{roman(k + 1)}. {t}: {s}" for k, (t, s) in enumerate(arts)))
    ix, iy, iw, ih = panel(d, 0, 0, W, H)
    d.add(hrule(ix, ix + iw, iy + 34))
    d.add(d.text("CODEX  ·  ENGINEERING DOCTRINE", ix + 18, iy + 21.5, "mm", 10.5, BRASS, track=2))
    d.add(d.text(f"{roman(len(arts))} ARTICLES  ·  RATIFIED {idn['year_roman']}", ix + iw - 18, iy + 21.5, "m",
                 10.5, DIM, track=1.4, anchor="end"))
    for k in range(rows * 2):
        col, row = divmod(k, rows)
        x = ix + 18 + col * (cw + 16)
        y = iy + 34 + 16 + row * (ch + gy)
        if k < len(arts):
            title, tenet = arts[k]
            d.add(f'<rect x="{n(x + .5)}" y="{n(y + .5)}" width="{n(cw - 1)}" height="{ch - 1}" rx="5" '
                  f'fill="{BG}" fill-opacity=".86" stroke="{LINE2}"/>')
            d.add(d.text(roman(k + 1), x + 27, y + 42, "t", 19 if len(roman(k + 1)) < 4 else 15, BRASS, anchor="middle"))
            d.add(f'<path d="M{n(x + 54.5)} {y + 12}V{y + ch - 12}" stroke="{LINE}"/>')
            d.add(d.text(title, x + 70, y + 24, "t", 13.5, BONE, track=3))
            for j, line in enumerate(wrap(tenet, cw - 70 - 14, 12)[:2]):
                d.add(d.text(line, x + 70, y + 44 + j * 17, "m", 12, ASH))
        elif k == len(arts):
            if idn.get("seal"):
                d.add(seal(d, x + 27, y + 35, 32, -6, idn["seal"]))
            d.add(d.text(idn["motto"], x + 70, y + 29, "t", 13, BRASS, track=4))
            d.add(d.text("From shadow into light. Signed — " + idn["callsign"].title() + ".", x + 70, y + 50, "m", 11.5, ASH))
    return d.render()


def build_footer(idn: dict) -> str:
    W, H = 1000, 112
    d = Doc(W, H, f"{idn['motto']} — end of transmission")
    d.add(f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="10" fill="{BG}" stroke="{LINE}"/>')
    sigil(d, 62, H / 2, 40, inscription=False, detail=False)
    d.style("glitch", ".glb{animation:glb 8s steps(1) infinite}.gl1,.gl2{opacity:0;animation:gl 8s steps(1) infinite}"
                      ".gl2{animation-name:gl2}"
                      "@keyframes glb{0%,100%{opacity:1}91%{opacity:.5}92%{opacity:1}93.5%{opacity:.7}94%{opacity:1}}"
                      "@keyframes gl{0%,90.9%,100%{opacity:0;transform:none}91%{opacity:.85;transform:translate(-3px,1px)}"
                      "92%{opacity:.6;transform:translate(2px,-1px)}93.5%{opacity:0}}"
                      "@keyframes gl2{0%,90.9%,100%{opacity:0;transform:none}91%{opacity:.7;transform:translate(3px,-1px)}"
                      "92.5%{opacity:.5;transform:translate(-2px,1px)}93.5%{opacity:0}}")
    m, ms, mt = idn["motto"], 17, 9
    d.add(f'<g class="gl1">{d.text(m, W / 2, 56, "t", ms, EMBER, track=mt, anchor="middle")}</g>')
    d.add(f'<g class="gl2">{d.text(m, W / 2, 56, "t", ms, ASH, track=mt, anchor="middle")}</g>')
    d.add(f'<g class="glb">{d.text(m, W / 2, 56, "t", ms, BONE, track=mt, anchor="middle")}</g>')
    d.add(d.text(f"END OF TRANSMISSION  ·  {idn['callsign']}  ·  {idn['year_roman']}", W / 2, 82, "m", 10, DIM,
                 track=2.4, anchor="middle"))
    half = tw(m, "t", ms, mt) / 2 + 26
    d.add(f'<path d="M{n(W / 2 - half - 150)} 50.5H{n(W / 2 - half)}M{n(W / 2 + half)} 50.5H{n(W / 2 + half + 150)}" '
          f'stroke="{LINE}"/>', diamond(W / 2 - half, 50.5, 2.4, fill=BRASS2), diamond(W / 2 + half, 50.5, 2.4, fill=BRASS2))
    if idn.get("seal"):
        d.add(seal(d, W - 58, H / 2, 36, -7, idn["seal"]))
    return d.render()


def build_button(item: dict) -> str:
    label, H = item["label"], 44
    W = round(46 + tw(label, "mm", 12, 1.6) + 46)
    d = Doc(W, H, item["label"].title())
    d.add(f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="8" fill="{BG}" stroke="{LINE}"/>')
    d.add(icon(item["icon"], 14, 12, 20, ASH, BRASS, 1.3))
    d.add(d.text(label, 44, 26.6, "mm", 12, BONE, track=1.6))
    d.add(icon("arrow", W - 30, 14, 16, BRASS, BRASS, 1.5))
    return d.render()


def build_avatar(idn: dict) -> str:
    S = 512
    d = Doc(S, S, f"{idn['callsign']} sigil")
    d.add(f'<rect width="{S}" height="{S}" fill="{BG}"/>')
    pid = d.uid("grid")
    grid_defs(d, pid, 16, 16, 16, 80)
    d.add(f'<rect x="16" y="16" width="{S - 32}" height="{S - 32}" fill="url(#{pid})"/>')
    sigil(d, S / 2, S / 2, 214, anim=False)
    return d.render()


# ── ACTA: contribution rose ─────────────────────────────────────────────────
def _sector(cx, cy, ri, ro, a1, a2, pad=.7) -> str:
    po, pi_ = math.degrees(pad / ro), math.degrees(pad / ri)
    (x1, y1), (x2, y2) = _pt(ro, a1 + po), _pt(ro, a2 - po)
    (x3, y3), (x4, y4) = _pt(ri, a2 - pi_), _pt(ri, a1 + pi_)
    return (f"M{n(cx + x1, 1)} {n(cy + y1, 1)}A{n(ro, 1)} {n(ro, 1)} 0 0 1 {n(cx + x2, 1)} {n(cy + y2, 1)}"
            f"L{n(cx + x3, 1)} {n(cy + y3, 1)}A{n(ri, 1)} {n(ri, 1)} 0 0 0 {n(cx + x4, 1)} {n(cy + y4, 1)}Z")


def acta_stats(data: dict) -> dict:
    days = sorted((x for w in data["weeks"] for x in w), key=lambda x: x["date"])
    counts = [x["count"] for x in days]
    longest = run = 0
    for c in counts:
        run = run + 1 if c > 0 else 0
        longest = max(longest, run)
    cur, i = 0, len(counts) - 1
    if i >= 0 and counts[i] == 0:  # today without activity yet: streak counts until yesterday
        i -= 1
    while i >= 0 and counts[i] > 0:
        cur, i = cur + 1, i - 1
    by_wd = [0] * 7
    for x in days:
        by_wd[x["weekday"]] += x["count"]
    return {"active": sum(1 for c in counts if c), "ndays": len(days), "longest": longest, "current": cur,
            "peak": WEEKDAYS[max(range(7), key=lambda k: by_wd[k])] if sum(by_wd) else "—"}


def build_acta(idn: dict, data: dict, mode: str) -> str:
    W, H = 1000, 470
    st = acta_stats(data)
    pending = mode == "pending"
    total = "—" if pending else f"{data['total']:,}"
    d = Doc(W, H, "ACTA — contribution rose, last 12 months",
            "Pending first sync." if pending else
            f"{total} contributions in the last 12 months · {st['active']} active days · longest streak {st['longest']} days.")
    ix, iy, iw, ih = panel(d, 0, 0, W, H)
    sy = iy + 32
    d.add(hrule(ix, ix + iw, sy))
    d.add(d.text("ACTA  ·  OPERATIONAL LOG  —  LAST 12 MONTHS", ix + 18, iy + 20.5, "mm", 10.5, BRASS, track=2))
    if mode == "sample":
        lab, col = "SAMPLE DATA  ·  LOCAL PREVIEW", EMBER
    elif pending:
        lab, col = "AWAITING FIRST SYNC", DIM
    else:
        lab, col = "SYNC " + data.get("generated_at", "")[:16].replace("T", " ") + " UTC", ASH
    d.add(d.text(lab, ix + iw - 18, iy + 20.5, "m", 10, col, track=1.4, anchor="end"))
    d.add(led(d, ix + iw - 18 - tw(lab, "m", 10, 1.4) - 13, iy + 16.8, EMBER if mode == "sample" else (DIM if pending else BRASS)))

    # the rose: rings = weekdays (Sunday inside), angular sectors = weeks, spokes = months
    weeks = data["weeks"]
    N = len(weeks)
    cx, cy = ix + 246, sy + (iy + ih - sy) / 2
    R0, R1, gapdeg = 66.0, 162.0, 14.0
    t, th0 = (R1 - R0) / 7, gapdeg / 2
    dth = (360 - gapdeg) / N
    groups: list[list[str]] = [[] for _ in LEVELS]
    for w, week in enumerate(weeks):
        for x in week:
            ri, ro = R0 + x["weekday"] * t + .6, R0 + (x["weekday"] + 1) * t - .6
            groups[x["level"]].append(_sector(cx, cy, ri, ro, th0 + w * dth, th0 + (w + 1) * dth))
    d.add(f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{R1 + 3}" fill="none" stroke="{LINE}"/>'
          f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{R1 + 9}" fill="none" stroke="{LINE2}"/>'
          f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{R0 - 3}" fill="none" stroke="{LINE}"/>')
    ticks = []
    for w in range(N + 1):
        (a1, b1), (a2, b2) = _pt(R1 + 3, th0 + w * dth), _pt(R1 + 7, th0 + w * dth)
        ticks.append(f"M{n(cx + a1, 1)} {n(cy + b1, 1)}L{n(cx + a2, 1)} {n(cy + b2, 1)}")
    d.add(f'<path d="{"".join(ticks)}" stroke="{LINE2}"/>')
    for lvl, paths in enumerate(groups):
        if paths:
            d.add(f'<path d="{"".join(paths)}" fill="{LEVELS[lvl]}"/>')
    # month spokes + labels
    starts, prev = [], None
    for w, week in enumerate(weeks):
        m = week[0]["date"][:7]
        if m != prev:
            starts.append((w, int(m[5:7])))
            prev = m
    spokes = []
    for j, (w, mo) in enumerate(starts):
        a = th0 + w * dth
        if w:
            (p1x, p1y), (p2x, p2y) = _pt(R0 - 3, a), _pt(R1 + 9, a)
            spokes.append(f"M{n(cx + p1x, 1)} {n(cy + p1y, 1)}L{n(cx + p2x, 1)} {n(cy + p2y, 1)}")
            bx, by_ = _pt(R1 + 9, a)
            d.add(f'<circle cx="{n(cx + bx, 1)}" cy="{n(cy + by_, 1)}" r="2.2" fill="{BG}" stroke="{BRASS2}"/>')
        end = starts[j + 1][0] if j + 1 < len(starts) else N
        edge = j == 0 or j == len(starts) - 1  # partial months next to the NOW / −12M gap
        if end - w >= (4 if edge else 2):
            lx, ly = _pt(R1 + 24, th0 + (w + end) / 2 * dth)
            d.add(d.text(MONTHS[mo - 1], cx + lx, cy + ly + 3.4, "m", 9, DIM, track=1, anchor="middle"))
    d.add(f'<path d="{"".join(spokes)}" stroke="{LINE}" stroke-width="1.1"/>')
    # gap markers (start of the year window / now)
    for a, lab in ((th0, "−12M"), (360 - th0, "NOW")):
        (p1x, p1y), (p2x, p2y) = _pt(R0 - 3, a), _pt(R1 + 14, a)
        d.add(f'<path d="M{n(cx + p1x, 1)} {n(cy + p1y, 1)}L{n(cx + p2x, 1)} {n(cy + p2y, 1)}" stroke="{BRASS2}"/>')
    d.add(d.text("NOW", cx - 8, cy - R1 - 18, "m", 8.5, BRASS, track=1, anchor="end"))
    d.add(d.text("−12M", cx + 8, cy - R1 - 18, "m", 8.5, DIM, track=1))
    d.add(diamond(cx, cy - R1 - 12, 3.2, fill=BRASS))
    # today's cell
    if not pending and weeks and weeks[-1]:
        last = weeks[-1][-1]
        ri, ro = R0 + last["weekday"] * t + .6, R0 + (last["weekday"] + 1) * t - .6
        d.style("today", ".today{animation:led 2s ease-in-out infinite}")
        d.add(f'<path class="today" d="{_sector(cx, cy, ri, ro, th0 + (N - 1) * dth, th0 + N * dth, .2)}" '
              f'fill="none" stroke="{GOLD}" stroke-width="1.3"/>')
    # radar sweep
    grad = d.uid("swg")
    d.defs.append(f'<linearGradient id="{grad}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{BRASS}" '
                  f'stop-opacity="0"/><stop offset="1" stop-color="{BRASS}" stop-opacity=".26"/></linearGradient>')
    d.style("sweep", ".sweep{animation:sgspin 10s linear infinite;transform-box:fill-box;transform-origin:center}"
                     "@keyframes sgspin{to{transform:rotate(360deg)}}")
    (ax1, ay1), (ax2, ay2) = _pt(R1, -36), _pt(R1, 0)
    (bx1, by1), (bx2, by2) = _pt(R0, 0), _pt(R0, -36)
    wedge = (f"M{n(cx + ax1, 1)} {n(cy + ay1, 1)}A{R1} {R1} 0 0 1 {n(cx + ax2, 1)} {n(cy + ay2, 1)}"
             f"L{n(cx + bx1, 1)} {n(cy + by1, 1)}A{R0} {R0} 0 0 0 {n(cx + bx2, 1)} {n(cy + by2, 1)}Z")
    d.add(f'<g class="sweep"><circle cx="{n(cx)}" cy="{n(cy)}" r="{R1 + 10}" fill="none"/>'
          f'<path d="{wedge}" fill="url(#{grad})"/>'
          f'<path d="M{n(cx)} {n(cy - R0)}V{n(cy - R1 - 4)}" stroke="{BRASS}" stroke-opacity=".7" stroke-width="1.2"/></g>')
    # core
    d.style("pulse", ".pulse{animation:pulse 3.4s ease-out infinite;transform-box:fill-box;transform-origin:center}"
                     "@keyframes pulse{0%{opacity:.7;transform:scale(1)}70%,100%{opacity:0;transform:scale(1.16)}}")
    d.add(f'<circle class="pulse" cx="{n(cx)}" cy="{n(cy)}" r="{R0 - 9}" fill="none" stroke="{BRASS}"/>'
          f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{R0 - 9}" fill="{BG2}" stroke="{BRASS2}"/>'
          f'<circle cx="{n(cx)}" cy="{n(cy)}" r="{R0 - 15}" fill="none" stroke="{LINE2}"/>')
    fs = 26.0
    while tw(total, "d", fs) > 76 and fs > 14:
        fs -= 1
    d.add(d.text(total, cx, cy + fs * .35, "d", fs, BONE, anchor="middle"))
    d.add(d.text("12 MONTHS", cx, cy - 21, "m", 8, DIM, track=1.4, anchor="middle"))
    d.add(d.text("CONTRIBUTIONS", cx, cy + 27, "m", 8, DIM, track=1.4, anchor="middle"))

    # telemetry
    rx0, rx1 = ix + 488, ix + iw - 22
    d.add(d.text("OCULUS", rx0, sy + 34, "m", 9.5, DIM, track=1.8))
    d.add(d.text("Contribution rose · rings = weekdays · spokes = months", rx0, sy + 55, "m", 11.5, ASH))
    rows = [("CONTRIBUTIONS · 12 MONTHS", total),
            ("ACTIVE DAYS", "—" if pending else f"{st['active']} / {st['ndays']}"),
            ("CURRENT STREAK", "—" if pending else f"{st['current']} d"),
            ("LONGEST STREAK", "—" if pending else f"{st['longest']} d"),
            ("PEAK WEEKDAY", "—" if pending else st["peak"]),
            ("PUBLIC REPOSITORIES", "—" if pending else str(data.get("public_repos", "—")))]
    for k, (lab, val) in enumerate(rows):
        y = sy + 94 + k * 30
        d.add(d.text(lab, rx0, y, "m", 10.5, DIM, track=1.3))
        d.add(d.text(val, rx1, y + .5, "mm", 14, BONE, anchor="end"))
        l1, l2 = rx0 + tw(lab, "m", 10.5, 1.3) + 10, rx1 - tw(val, "mm", 14) - 10
        d.add(f'<path d="M{n(l1)} {n(y - 3)}H{n(l2)}" stroke="{LINE3}" stroke-dasharray="1 4"/>')
    ly = sy + 94 + len(rows) * 30 + 10
    d.add(d.text("LANGUAGE COMPOSITION  ·  PUBLIC REPOS", rx0, ly, "m", 9.5, DIM, track=1.6))
    langs = data.get("languages") or []
    bw = rx1 - rx0
    if langs:
        x = rx0
        for k, (name, pct) in enumerate(langs):
            w = bw * pct / 100
            d.add(f'<rect x="{n(x)}" y="{n(ly + 12)}" width="{n(max(w - 2, 1))}" height="8" rx="1.5" '
                  f'fill="{LANG_COLORS[min(k, len(LANG_COLORS) - 1)]}"/>')
            x += w
        for k, (name, pct) in enumerate(langs[:6]):
            col, row = divmod(k, 3)
            lx, yy = rx0 + col * (bw / 2), ly + 44 + row * 20
            d.add(f'<rect x="{n(lx)}" y="{n(yy - 8)}" width="8" height="8" rx="1.5" '
                  f'fill="{LANG_COLORS[min(k, len(LANG_COLORS) - 1)]}"/>')
            d.add(d.text(name, lx + 16, yy, "m", 11, ASH))
            d.add(d.text(f"{pct:.1f}%", lx + bw / 2 - 18, yy, "mm", 11, BONE, anchor="end"))
    else:
        d.add(f'<rect x="{n(rx0)}" y="{n(ly + 12)}" width="{n(bw)}" height="8" rx="1.5" fill="none" stroke="{LINE3}" '
              f'stroke-dasharray="2 4"/>')
        d.add(d.text("awaiting first sync — run the forge workflow", rx0, ly + 44, "m", 11, DIM))
    gy = iy + ih - 20
    d.add(d.text("LESS", rx0, gy, "m", 9, DIM, track=1.4))
    x = rx0 + tw("LESS", "m", 9, 1.4) + 10
    for c in LEVELS:
        d.add(f'<rect x="{n(x)}" y="{n(gy - 9)}" width="10" height="10" rx="2" fill="{c}"/>')
        x += 14
    d.add(d.text("MORE", x + 6, gy, "m", 9, DIM, track=1.4))
    d.add(d.text("REFRESHED DAILY", rx1, gy, "m", 9, DIM, track=1.4, anchor="end"))
    return d.render()


# ── data sources ────────────────────────────────────────────────────────────
GQL = """query($login:String!){user(login:$login){
 contributionsCollection{contributionCalendar{totalContributions
  weeks{contributionDays{date weekday contributionCount contributionLevel}}}}
 pinnedItems(first:6,types:REPOSITORY){nodes{...on Repository{name}}}
 repositories(first:100,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC,orderBy:{field:PUSHED_AT,direction:DESC}){
  totalCount nodes{name description url stargazerCount isArchived pushedAt createdAt
   primaryLanguage{name} repositoryTopics(first:8){nodes{topic{name}}}
   languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}}}}"""
LEVEL_MAP = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}


def fetch_live(user: str, token: str) -> dict:
    body = json.dumps({"query": GQL, "variables": {"login": user}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", data=body, headers={
        "Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "kagenoch-forge"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                payload = json.load(r)
            if payload.get("errors") or not (payload.get("data") or {}).get("user"):
                raise RuntimeError(payload.get("errors") or f"user '{user}' not found")
            break
        except Exception as exc:  # noqa: BLE001 — retry on anything, report the last error
            if attempt == 2:
                raise SystemExit(f"[forge] GitHub API failed: {exc}")
            time.sleep(6 * (attempt + 1))
    u = payload["data"]["user"]
    cal = u["contributionsCollection"]["contributionCalendar"]
    weeks = [[{"date": x["date"], "weekday": x["weekday"], "count": x["contributionCount"],
               "level": LEVEL_MAP.get(x["contributionLevel"], 0)} for x in w["contributionDays"]] for w in cal["weeks"]]
    sizes: dict[str, int] = {}
    for repo in u["repositories"]["nodes"]:
        if repo["name"].lower() == user.lower():  # skip the profile repo itself
            continue
        for e in repo["languages"]["edges"]:
            sizes[e["node"]["name"]] = sizes.get(e["node"]["name"], 0) + e["size"]
    tot = sum(sizes.values())
    langs = []
    if tot:
        top = sorted(sizes.items(), key=lambda kv: -kv[1])
        langs = [[k, round(v * 100 / tot, 1)] for k, v in top[:5]]
        rest = round(100 - sum(p for _, p in langs), 1)
        if len(top) > 5 and rest >= .1:
            langs.append(["Other", rest])
    public = u["repositories"]["totalCount"] - (1 if any(r["name"].lower() == user.lower()
                                                         for r in u["repositories"]["nodes"]) else 0)
    repos = [{"name": r["name"], "description": r.get("description") or "", "url": r["url"],
              "stars": r.get("stargazerCount", 0), "archived": r.get("isArchived", False),
              "pushed": r.get("pushedAt") or "", "created": r.get("createdAt") or "",
              "language": (r.get("primaryLanguage") or {}).get("name", ""),
              "topics": [t["topic"]["name"] for t in (r.get("repositoryTopics") or {}).get("nodes", [])],
              "langs": [e["node"]["name"] for e in r["languages"]["edges"]]}
             for r in u["repositories"]["nodes"]]
    pinned = [p["name"] for p in (u.get("pinnedItems") or {}).get("nodes", []) if p and p.get("name")]
    return {"user": user, "source": "live", "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total": cal["totalContributions"], "public_repos": public, "languages": langs, "weeks": weeks,
            "repos": repos, "pinned": pinned}


def _calendar(today: dt.date):
    start = today - dt.timedelta(days=(today.weekday() + 1) % 7) - dt.timedelta(weeks=52)
    weeks, day = [], start
    while day <= today:
        if not weeks or day.weekday() == 6:
            weeks.append([])
        weeks[-1].append(day)
        day += dt.timedelta(days=1)
    return weeks


def sample_data() -> dict:
    """Plausible fake activity, ONLY for local previews (the SVG says SAMPLE DATA)."""
    rnd, today = random.Random(26), dt.date.today()
    cal, weeks, counts = _calendar(today), [], []
    for wi, week in enumerate(cal):
        heat = .35 + .35 * math.sin(wi / 6.5) + (.3 if 30 < wi < 44 else 0)
        row = []
        for day in week:
            wd = (day.weekday() + 1) % 7
            p = heat * (.55 if wd in (0, 6) else 1.0)
            c = 0 if rnd.random() > p else max(1, int(rnd.expovariate(1 / (2 + 5 * heat))))
            row.append({"date": day.isoformat(), "weekday": wd, "count": c})
            counts.append(c)
        weeks.append(row)
    nz = sorted(c for c in counts if c)
    q = [nz[int(len(nz) * f)] for f in (.25, .5, .75)] if nz else [1, 2, 3]
    for row in weeks:
        for x in row:
            c = x["count"]
            x["level"] = 0 if not c else 1 if c <= q[0] else 2 if c <= q[1] else 3 if c <= q[2] else 4
    return {"user": "sample", "source": "sample", "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total": sum(counts), "public_repos": 9,
            "languages": [["Python", 58.4], ["TypeScript", 22.7], ["Jupyter Notebook", 9.6], ["CSS", 5.1], ["Other", 4.2]],
            "weeks": weeks}


def pending_data() -> dict:
    weeks = [[{"date": day.isoformat(), "weekday": (day.weekday() + 1) % 7, "count": 0, "level": 0} for day in week]
             for week in _calendar(dt.date.today())]
    return {"source": "pending", "total": 0, "public_repos": 0, "languages": [], "weeks": weeks,
            "repos": [], "pinned": []}


# ── OPERA + Archive: fixed entries + live repositories ──────────────────────
TOPIC_NAMES = {
    "ai": "AI", "llm": "LLM", "llms": "LLMs", "nlp": "NLP", "rag": "RAG", "api": "API", "sql": "SQL", "aws": "AWS",
    "fastapi": "FastAPI", "pytorch": "PyTorch", "tensorflow": "TensorFlow", "keras": "Keras", "react": "React",
    "typescript": "TypeScript", "javascript": "JavaScript", "python": "Python", "postgresql": "PostgreSQL",
    "scikit-learn": "scikit-learn", "sklearn": "scikit-learn", "opencv": "OpenCV", "pandas": "Pandas", "numpy": "NumPy",
    "docker": "Docker", "nginx": "Nginx", "streamlit": "Streamlit", "langchain": "LangChain", "huggingface": "Hugging Face",
    "transformers": "Transformers", "openai": "OpenAI", "nextjs": "Next.js", "n8n": "n8n", "jupyter-notebook": "Jupyter",
    "machine-learning": "Machine learning", "deep-learning": "Deep learning", "computer-vision": "Computer vision",
    "data-science": "Data science", "mercadopago": "Mercado Pago", "yolo": "YOLO", "bert": "BERT", "gpt": "GPT",
}
ICON_TOPICS = [
    ("chat", {"llm", "llms", "chatbot", "langchain", "rag", "openai", "gpt", "agents", "ai-agents", "prompt-engineering"}),
    ("news", {"nlp", "transformers", "text-classification", "bert", "fake-news", "sentiment-analysis", "huggingface"}),
    ("eye", {"computer-vision", "vision", "opencv", "image-classification", "image-processing", "yolo", "cnn",
             "object-detection"}),
    ("chart", {"data-analysis", "data-science", "dashboard", "analytics", "visualization", "data-visualization",
               "streamlit", "pandas", "jupyter-notebook", "eda"}),
    ("neural", {"machine-learning", "deep-learning", "ml", "ai", "artificial-intelligence", "pytorch", "tensorflow",
                "keras", "scikit-learn", "neural-network"}),
    ("cart", {"ecommerce", "e-commerce", "store", "shop", "payments", "mercadopago"}),
    ("pin", {"maps", "geospatial", "gis", "geo", "heatmap"}),
    ("lock", {"security", "cybersecurity", "auth", "authentication", "osint"}),
    ("cube", {"docker", "devops", "kubernetes", "infrastructure", "homelab", "ci-cd", "nginx"}),
    ("server", {"api", "backend", "fastapi", "django", "flask", "rest-api", "database", "postgresql", "sql"}),
    ("window", {"frontend", "react", "web", "website", "nextjs", "ui", "vue", "typescript"}),
]
ICON_NAMES = [("chat", ("chat", "bot", "agent", "llm", "rag", "gpt")), ("news", ("news", "nlp", "text", "sentiment")),
              ("chart", ("dash", "report", "analytic", "eda", "viz")), ("cart", ("shop", "store", "commerce", "cart")),
              ("server", ("api", "server", "backend")), ("cube", ("docker", "infra", "deploy", "homelab")),
              ("eye", ("classif", "vision", "image", "detect", "dog", "skin", "leaf", "face", "yolo"))]
ICON_LANGS = {"Jupyter Notebook": "chart", "Python": "neural", "TypeScript": "window", "JavaScript": "window",
              "HTML": "window", "CSS": "window", "Shell": "cube", "Dockerfile": "cube", "PLpgSQL": "server"}


def pretty_topic(t: str) -> str:
    if t in TOPIC_NAMES:
        return TOPIC_NAMES[t]
    s = t.replace("-", " ")
    return s[:1].upper() + s[1:]


def humanize(name: str) -> str:
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.sub(r"[-_.]+", " ", name))
    return " ".join(s.split()).upper()


def month_year(iso: str) -> str:
    return f"{MONTHS[int(iso[5:7]) - 1]} {iso[:4]}" if len(iso) >= 7 else ""


def guess_icon(r: dict) -> str:
    topics = set(r.get("topics", []))
    for ic, keys in ICON_TOPICS:
        if topics & keys:
            return ic
    low = r["name"].lower()
    for ic, keys in ICON_NAMES:
        if any(k in low for k in keys):
            return ic
    return ICON_LANGS.get(r.get("language", ""), "doc")


def repo_card(r: dict, user: str, ov: dict) -> dict:
    """An OPERA sheet built from a live public repository (any field can be overridden in identity.json)."""
    topics, lang = r.get("topics", []), r.get("language", "")
    dom = ([lang.upper()] if lang else []) + ([pretty_topic(topics[0]).upper()] if topics else [])
    return {"title": ov.get("title") or humanize(r["name"]),
            "subtitle": ov.get("subtitle") or f"github.com/{user}/{r['name']}",
            "domain": ov.get("domain") or " · ".join(dom),
            "desc": ov.get("desc") or r.get("description") or
            (f"{lang} project — details in the repository." if lang else "Details in the repository."),
            "tech": ov.get("tech") or ([pretty_topic(t) for t in topics][:4] or r.get("langs", [])[:3]),
            "icon": ov.get("icon") or guess_icon(r), "url": r["url"], "stars": r.get("stars", 0),
            "year": ("UPDATED " + month_year(r.get("pushed", ""))) if r.get("pushed") else "",
            "auto": True, "repo": r["name"]}


def plan_opera(idn: dict, data: dict, user: str):
    """Fixed sheets first, then live repos (pinned first, then most recently pushed), then fallbacks.
    Returns (cards, repos left over for the Archive)."""
    cfg = idn.get("opera", {})
    slots = int(cfg.get("slots", 4))
    repos = [r for r in data.get("repos") or [] if not r.get("archived")]
    by_name = {r["name"].lower(): r for r in repos}
    overrides = {k.lower(): v for k, v in (cfg.get("overrides") or {}).items()}
    fixed = []
    for c in (cfg.get("fixed") or [])[:slots]:
        c = dict(c)
        rn = (c.get("repo") or "").lower()
        if rn in by_name:
            c.update(url=by_name[rn]["url"], stars=by_name[rn].get("stars", 0))
        elif rn and data.get("source") == "live":
            WARN.add(f"opera.fixed '{c['title']}': '{c['repo']}' is not a public repo of {user} — shown without link")
        fixed.append(c)
    taken = ({(c.get("repo") or "").lower() for c in fixed} | {x.lower() for x in cfg.get("exclude") or []}
             | {user.lower()})
    pinned = [p.lower() for p in data.get("pinned") or []]
    pool = [by_name[p] for p in pinned if p in by_name] + [r for r in repos if r["name"].lower() not in pinned]
    pool = [r for r in pool if r["name"].lower() not in taken]
    n_auto = max(0, slots - len(fixed))
    auto = [repo_card(r, user, overrides.get(r["name"].lower(), {})) for r in pool[:n_auto]]
    fill = [dict(c) for c in (cfg.get("fallback") or [])][: n_auto - len(auto)]
    cards = (auto + fixed if cfg.get("order") == "auto-first" else fixed + auto) + fill
    return cards, pool[n_auto:]


def _attr(s: str) -> str:
    return escape(s, {'"': "&quot;"})


def _cell(s: str) -> str:
    return " ".join(str(s).split()).replace("|", "\\|") or "—"


def opera_block(cards: list[dict]) -> str:
    out = []
    for i in range(0, len(cards), 2):
        imgs = []
        for k, c in enumerate(cards[i:i + 2], i + 1):
            alt = f"{c['title'].title()} — {c.get('desc', '')}"
            img = f'<img src="assets/project-{k}.svg" width="49%" alt="{_attr(alt[:220])}">'
            imgs.append(f'  <a href="{_attr(c["url"])}">{img}</a>' if c.get("url") else f"  {img}")
        out.append('<p align="center">\n' + "\n".join(imgs) + "\n</p>")
    if any(c.get("status") == "classified" for c in cards):
        out.append('<p align="center"><sub>Client and public-sector code is private — '
                   'happy to walk through the architecture in an interview.</sub></p>')
    return "\n".join(out)


def archive_block(idn: dict, rest: list[dict]) -> str:
    cfg = idn.get("archive", {})
    excl = {x.lower() for x in cfg.get("exclude") or []}
    rows = []
    for r in rest:
        if r["name"].lower() in excl or len(rows) >= int(cfg.get("max", 12)):
            continue
        stack = " · ".join(([r["language"]] if r.get("language") else []) + [pretty_topic(t) for t in r.get("topics", [])[:3]])
        upd = month_year(r.get("pushed", "")).title()
        rows.append((f"[{_cell(r['name'])}]({r['url']})", _cell(r.get("description")), _cell(stack), _cell(upd)))
    for f in cfg.get("fixed") or []:
        rows.append((f"{_cell(f['title'])} *(private)*", _cell(f.get("desc")), _cell(f.get("stack")), "—"))
    if not rows:
        return ""
    lines = ["<details>", "<summary><b>Archive</b> · more builds</summary>", "<br>", "",
             "| Build | What it does | Stack | Updated |", "|---|---|---|---|"]
    lines += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in rows]
    return "\n".join(lines + ["", "</details>"])


# ── identity.yml: load + normalize ──────────────────────────────────────────
CONTACT_DEFAULTS = {"linkedin": ("LINKEDIN", "card"), "email": ("EMAIL", "mail"), "portfolio": ("PORTFOLIO", "globe"),
                    "cv": ("CV", "doc"), "github": ("GITHUB", "globe"), "website": ("WEBSITE", "globe")}


def _s(v) -> str:
    return "" if v is None else str(v)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "section"


def load_identity() -> dict:
    yml, js = FORGE / "identity.yml", FORGE / "identity.json"
    if yml.exists():
        import yaml  # PyYAML
        try:
            raw = yaml.safe_load(yml.read_text("utf-8")) or {}
        except yaml.YAMLError as exc:
            raise SystemExit("[forge] forge/identity.yml has a formatting error. Check the quotes and the "
                             f"indentation near the line below:\n{exc}")
    elif js.exists():
        raw = json.loads(js.read_text("utf-8"))
    else:
        raise SystemExit("[forge] forge/identity.yml not found")
    return normalize(raw)


def normalize(raw: dict) -> dict:
    """Turn the friendly identity.yml into the structure the drawing code uses."""
    idn = {k: _s(raw.get(k, "")) for k in ("github_user", "callsign", "motto", "seal", "drawing_no", "year_roman",
                                            "class", "base", "disciplines", "status")}
    idn["short_name"] = _s(raw.get("operator", raw.get("short_name", "")))
    idn["roles"] = [_s(r) for r in raw.get("roles") or [] if _s(r).strip()] or [" "]
    idn["tagline"] = [_s(t) for t in raw.get("tagline") or []][:2]
    idn["sections"] = []
    for s in raw.get("sections") or []:
        title = _s(s.get("title", s.get("latin", "")))
        idn["sections"].append({"key": _slug(_s(s.get("key") or title)), "latin": title,
                                "en": _s(s.get("subtitle", s.get("en", ""))),
                                "text": _s(s.get("text", "")).strip(), "hidden": bool(s.get("hidden"))})
    idn["stack"] = []
    for m in raw.get("stack") or []:
        items = []
        for it in m.get("items") or []:
            if isinstance(it, (list, tuple)):
                items.append((_s(it[0]), bool(it[1]) if len(it) > 1 else False))
            elif _s(it).strip():
                t = _s(it).strip()
                items.append((t.rstrip("*").strip(), t.endswith("*")))
        idn["stack"].append({"code": _s(m.get("code")), "latin": _s(m.get("title", m.get("latin", ""))),
                             "en": _s(m.get("subtitle", m.get("en", ""))), "icon": _s(m.get("icon") or "doc"),
                             "core": bool(m.get("core")), "items": items})
    idn["codex"] = [(_s(c.get("title")), _s(c.get("text"))) if isinstance(c, dict) else (_s(c[0]), _s(c[1]))
                    for c in raw.get("codex") or []]
    contact = raw.get("contact") or {}
    pairs = contact.items() if isinstance(contact, dict) else [(c.get("key"), c.get("url", "")) for c in contact]
    idn["contact"] = []
    for key, url in pairs:
        label, ic = CONTACT_DEFAULTS.get(_s(key), (_s(key).upper(), "globe"))
        idn["contact"].append({"key": _slug(_s(key)), "label": label, "icon": ic, "url": _s(url).strip()})
    idn["opera"] = raw.get("opera") or {}
    idn["archive"] = raw.get("archive") or {}
    return idn


# ── README.md (generated) ───────────────────────────────────────────────────
def _href(c: dict) -> str:
    u = c["url"]
    return f"mailto:{u}" if "@" in u and "://" not in u and not u.startswith("mailto:") else u


def _img(src: str, alt: str, width: str = "100%") -> list[str]:
    return ['<p align="center">', f'  <img src="{src}" width="{width}" alt="{_attr(alt)}">', "</p>", ""]


def build_readme(idn: dict, visible: list[dict], cards: list[dict], archive: str) -> str:
    out = ["<!--",
           "  This README is generated by forge/build.py from forge/identity.yml.",
           "  Don't edit it here: the next forge run would overwrite your changes.",
           "  Edit forge/identity.yml instead; the forge workflow rebuilds everything in about a minute.",
           "-->", ""]
    out += _img("assets/hero.svg", f"{idn['callsign']} — {idn['class']} · {idn['motto'].capitalize()}")
    for sec in visible:
        k = sec["key"]
        out += _img(f"assets/section-{k}.svg", f"{sec['latin']} — {sec['en']}")
        if sec["text"]:
            out += [sec["text"], ""]
        if k == "armamentarium":
            out += _img("assets/stack.svg", "Tech stack — exploded view by layer")
        elif k == "opera":
            if cards:
                out += [opera_block(cards), ""]
            if archive:
                out += [archive, ""]
        elif k == "codex":
            out += _img("assets/codex.svg", "Codex — " + " · ".join(t.title() for t, _ in idn["codex"]))
        elif k == "acta":
            out += _img("assets/acta.svg", "Contribution rose — the last 12 months of GitHub activity, refreshed daily")
        elif k == "nuntius":
            links = [c for c in idn["contact"] if c["url"]]
            if links:
                out += ['<p align="center">'] + [
                    f'  <a href="{_attr(_href(c))}"><img src="assets/btn-{c["key"]}.svg" height="44" '
                    f'alt="{_attr(c["label"].title())}"></a>' for c in links] + ["</p>", ""]
    out += _img("assets/footer.svg", f"{idn['motto'].capitalize()} — end of transmission")
    return "\n".join(out).rstrip() + "\n"


# ── main ────────────────────────────────────────────────────────────────────
def write(path: Path, content: str) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text("utf-8") == content:
        return False
    path.write_text(content, "utf-8")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the KAGENOCH profile: assets/*.svg and README.md.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help="fetch GitHub data first (needs GITHUB_TOKEN)")
    g.add_argument("--sample", action="store_true", help="render ACTA with labelled sample data")
    ap.add_argument("--user", help="GitHub login (default: identity.yml → github_user)")
    args = ap.parse_args()

    idn = load_identity()
    user = args.user or os.environ.get("FORGE_USER") or idn["github_user"]
    out: dict[Path, str] = {ASSETS / "hero.svg": build_hero(idn), ASSETS / "stack.svg": build_stack(idn),
                            ASSETS / "codex.svg": build_codex(idn), ASSETS / "footer.svg": build_footer(idn),
                            EXTRAS / "avatar.svg": build_avatar(idn)}
    for c in idn["contact"]:
        out[ASSETS / f"btn-{c['key']}.svg"] = build_button(c)

    if args.live:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            raise SystemExit("[forge] --live needs GITHUB_TOKEN")
        data, mode = fetch_live(user, token), "live"
        write(DATA_FILE, json.dumps(data, separators=(",", ":")) + "\n")
    elif args.sample:
        data, mode = sample_data(), "sample"
    elif DATA_FILE.exists():
        data, mode = json.loads(DATA_FILE.read_text("utf-8")), "live"
    else:
        data, mode = pending_data(), "pending"
    out[ASSETS / "acta.svg"] = build_acta(idn, data, mode)

    # OPERA + Archive come only from public repositories; OPERA hides itself while there are none
    cards, rest = plan_opera(idn, data, user)
    archive = archive_block(idn, rest)
    visible = [s for s in idn["sections"]
               if not s["hidden"] and not (s["key"] == "opera" and not cards and not archive)]
    for i, sec in enumerate(visible, 1):
        out[ASSETS / f"section-{sec['key']}.svg"] = build_section(idn, i, sec, len(visible))
    for i, c in enumerate(cards, 1):
        out[ASSETS / f"project-{i}.svg"] = build_card(i, len(cards), c)
    out[README] = build_readme(idn, visible, cards, archive)

    changed = [p.relative_to(ROOT).as_posix() for p, s in out.items() if write(p, s)]
    # assets/ belongs to the forge: anything it no longer draws is removed
    keep = {p.resolve() for p in out}
    removed = []
    for p in sorted(ASSETS.glob("*.svg")):
        if p.resolve() not in keep:
            p.unlink()
            removed.append(p.relative_to(ROOT).as_posix())
    if (FORGE / "identity.yml").exists():  # files replaced by identity.yml and the manual
        for old in (FORGE / "identity.json", FORGE / "GUIA.md"):
            if old.exists():
                old.unlink()
                removed.append(old.relative_to(ROOT).as_posix())
    shown = " · ".join(s["key"] for s in visible)
    print(f"[forge] {len(changed)} changed · ACTA: {mode} · OPERA: {len(cards)} sheets · archive: {len(rest)} repos")
    print(f"[forge] sections: {shown}")
    for c in changed:
        print("   ↳", c)
    for r in removed:
        print("   ✕", r)
    for w in sorted(WARN):
        print("[forge] warning:", w, file=sys.stderr)


if __name__ == "__main__":
    main()
