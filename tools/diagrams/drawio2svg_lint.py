"""Render a .drawio page to a self-contained SVG + PNG, and lint the layout.

The .drawio stays the single source of truth: edit it in draw.io, then re-run

    python tools/diagrams/drawio2svg_lint.py --src docs/regulatory-desk.drawio \
        --svg docs/images/regulatory-desk.svg --png docs/images/regulatory-desk.png

Needs Pillow and resvg-py, and the Segoe UI fonts (Windows) for exact text metrics.

Styles are interpreted generically: ``shape=image`` -> official icon inlined as a
nested <svg>, ``text`` -> free text, ``dashed=1`` vertex -> container, any other
vertex -> box, edges -> orthogonal polylines through their waypoints.

Lint (exit code 1 on any finding):
* an edge segment crosses a box, icon, text or container title it does not own;
* two edges run on top of each other;
* the final approach is shorter than 15 px or not perpendicular to the target side;
* a label is wider/taller than its cell (draw.io would wrap it and drift);
* two boxes/texts overlap, or a box straddles a container border.
"""

from __future__ import annotations

import argparse
import base64
import html
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from PIL import ImageFont

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CACHE = HERE / "icon-cache"
FONT_FAMILY = "'Segoe UI', Helvetica, Arial, sans-serif"
FONT_FILES = {False: r"C:\Windows\Fonts\segoeui.ttf", True: r"C:\Windows\Fonts\segoeuib.ttf"}
LINE_HEIGHT = 1.2
ARROW_LEN, ARROW_HALF = 11.0, 5.0
MIN_FINAL, MIN_FIRST = 15.0, 10.0
TEXT_SAFETY = 3.0  # px kept free at the end of each line (browser vs. PIL metrics)


def num(value, default: float = 0.0) -> float:
    """draw.io drops attributes whose value is 0 -> always default."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_style(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (raw or "").split(";"):
        if part:
            key, sep, val = part.partition("=")
            out[key] = val if sep else "1"
    return out


# --------------------------------------------------------------------------- model
@dataclass
class Cell:
    id: str
    value: str
    style: dict[str, str]
    vertex: bool
    edge: bool
    parent: str
    source: str | None
    target: str | None
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    points: list[tuple[float, float]] = field(default_factory=list)
    source_point: tuple[float, float] | None = None
    target_point: tuple[float, float] | None = None

    @property
    def kind(self) -> str:
        if self.edge:
            return "edge"
        if self.style.get("shape") == "image":
            return "icon"
        if "text" in self.style:
            return "text"
        if self.style.get("dashed") == "1":
            return "container"
        return "box"

    @property
    def rect(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.x + self.w, self.y + self.h)


def load_cells(path: Path) -> list[Cell]:
    root = ET.parse(path).getroot()
    model = root if root.tag == "mxGraphModel" else root.find(".//mxGraphModel")
    if model is None:  # compressed page (draw.io "compressed" option)
        diagram = root.find("diagram")
        data = base64.b64decode((diagram.text or "").strip())
        model = ET.fromstring(urllib.parse.unquote(zlib.decompress(data, -15).decode("utf-8")))

    cells: list[Cell] = []
    for node in model.iter("mxCell"):
        geo = node.find("mxGeometry")
        cell = Cell(
            id=node.get("id", ""),
            value=node.get("value", ""),
            style=parse_style(node.get("style", "")),
            vertex=node.get("vertex") == "1",
            edge=node.get("edge") == "1",
            parent=node.get("parent", ""),
            source=node.get("source"),
            target=node.get("target"),
        )
        if geo is not None:
            cell.x, cell.y = num(geo.get("x")), num(geo.get("y"))
            cell.w, cell.h = num(geo.get("width")), num(geo.get("height"))
            arr = geo.find("Array")
            if arr is not None:
                cell.points = [(num(p.get("x")), num(p.get("y"))) for p in arr.findall("mxPoint")]
            for p in geo.findall("mxPoint"):
                pt = (num(p.get("x")), num(p.get("y")))
                if p.get("as") == "sourcePoint":
                    cell.source_point = pt
                elif p.get("as") == "targetPoint":
                    cell.target_point = pt
        cells.append(cell)

    # children of a vertex (e.g. after grouping in draw.io) are stored relative to it
    by_id = {c.id: c for c in cells}

    def offset(cell: Cell) -> tuple[float, float]:
        parent = by_id.get(cell.parent)
        if parent is None or not parent.vertex:
            return (0.0, 0.0)
        px, py = offset(parent)
        return (px + parent.x, py + parent.y)

    shifts = {c.id: offset(c) for c in cells}
    for c in cells:
        dx, dy = shifts[c.id]
        if c.vertex:
            c.x, c.y = c.x + dx, c.y + dy
        elif c.edge and (dx or dy):
            c.points = [(x + dx, y + dy) for x, y in c.points]
            if c.source_point:
                c.source_point = (c.source_point[0] + dx, c.source_point[1] + dy)
            if c.target_point:
                c.target_point = (c.target_point[0] + dx, c.target_point[1] + dy)
    return [c for c in cells if c.vertex or c.edge]


# --------------------------------------------------------------------------- text
_fonts: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}


def text_width(text: str, size: float, bold: bool) -> float:
    key = (int(round(size)), bold)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(FONT_FILES[bold], key[0])
    return _fonts[key].getlength(text)


@dataclass
class Run:
    text: str
    bold: bool
    color: str
    size: float


TOKEN_RE = re.compile(r"<[^>]+>|[^<]+")


def parse_label(raw: str, size: float, bold: bool, color: str, is_html: bool) -> list[list[Run]]:
    """The html subset draw.io labels use here: <b>, <br>, <font color|style=font-size>, &entities;."""
    if not is_html:
        return [[Run(line, bold, color, size)] if line else [] for line in raw.split("\n")]
    lines: list[list[Run]] = [[]]
    stack = [(bold, color, size)]
    for tok in TOKEN_RE.findall(raw or ""):
        if tok.startswith("<"):
            name = re.match(r"</?\s*([a-zA-Z0-9]+)", tok)
            tag = name.group(1).lower() if name else ""
            if tag == "br":
                lines.append([])
            elif tok.startswith("</"):
                if len(stack) > 1:
                    stack.pop()
                if tag in ("div", "p"):
                    lines.append([])
            elif tag in ("b", "strong", "font", "span", "i", "u", "div", "p"):
                b, c, s = stack[-1]
                if tag in ("b", "strong"):
                    b = True
                m = re.search(r'color="([^"]+)"', tok) or re.search(r"(?<![-\w])color:\s*([^;\"']+)", tok)
                if m:
                    c = m.group(1).strip()
                m = re.search(r"font-size:\s*([\d.]+)px", tok)
                if m:
                    s = float(m.group(1))
                if re.search(r"font-weight:\s*(bold|[6-9]00)", tok):
                    b = True
                stack.append((b, c, s))
            continue
        text = html.unescape(re.sub(r"[ \t\r\n]+", " ", tok)).replace("\xa0", " ")
        if text:
            b, c, s = stack[-1]
            lines[-1].append(Run(text, b, c, s))
    # trim whitespace at line edges (HTML collapses it) and drop trailing empties
    for line in lines:
        if line:
            line[0].text = line[0].text.lstrip()
            line[-1].text = line[-1].text.rstrip()
    while len(lines) > 1 and not any(r.text for r in lines[-1]):
        lines.pop()
    return [[r for r in line if r.text] for line in lines]


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@dataclass
class Laid:
    """One laid-out label: the SVG plus the ink extents used by the lint."""

    svg: list[str]
    extents: list[tuple[float, float, float, float]]
    overflow: list[str]


def layout_label(cell: Cell) -> Laid:
    st = cell.style
    size = num(st.get("fontSize"), 11)
    bold = int(num(st.get("fontStyle"))) & 1 == 1
    color = st.get("fontColor", "#000000")
    lines = parse_label(cell.value, size, bold, color, st.get("html") == "1")
    laid = Laid([], [], [])
    if not any(lines):
        return laid

    sp = num(st.get("spacing"), 2)
    left = cell.x + sp + num(st.get("spacingLeft"))
    right = cell.x + cell.w - sp - num(st.get("spacingRight"))
    top = cell.y + sp + num(st.get("spacingTop"))
    bottom = cell.y + cell.h - sp - num(st.get("spacingBottom"))
    align = st.get("align", "center")
    valign = st.get("verticalAlign", "middle")

    heights = [max((r.size for r in line), default=size) * LINE_HEIGHT for line in lines]
    widths = [sum(text_width(r.text, r.size, r.bold) for r in line) for line in lines]
    block = sum(heights)
    if valign == "top":
        y = top
    elif valign == "bottom":
        y = bottom - block
    else:
        y = (top + bottom) / 2 - block / 2

    avail = right - left
    for i, width in enumerate(widths):
        if width > avail - TEXT_SAFETY:
            text = "".join(r.text for r in lines[i])
            laid.overflow.append(f"line {text!r} is {width:.0f}px, room {avail - TEXT_SAFETY:.0f}px")
    if cell.kind != "container" and block > (bottom - top) + 0.5:
        laid.overflow.append(f"text block {block:.0f}px high, room {bottom - top:.0f}px")

    anchor = {"left": "start", "center": "middle", "right": "end"}.get(align, "start")
    ax = {"left": left, "center": (left + right) / 2, "right": right}.get(align, left)
    bg = st.get("labelBackgroundColor")
    for line, width, height in zip(lines, widths, heights):
        if line:
            lsize = max(r.size for r in line)
            x0 = {"start": ax, "middle": ax - width / 2, "end": ax - width}[anchor]
            ext = (x0, y + (height - lsize * 1.25) / 2, x0 + width, y + (height + lsize * 1.25) / 2)
            laid.extents.append(ext)
            if bg and bg != "none":
                laid.svg.append(
                    f'<rect x="{ext[0] - 3:.1f}" y="{ext[1] - 1:.1f}" width="{width + 6:.1f}" '
                    f'height="{ext[3] - ext[1] + 2:.1f}" fill="{bg}"/>'
                )
            spans = "".join(
                f'<tspan font-size="{r.size:g}" font-weight="{700 if r.bold else 400}" fill="{r.color}">'
                f"{esc(r.text)}</tspan>"
                for r in line
            )
            baseline = y + (height - lsize) / 2 + lsize * 0.93
            laid.svg.append(
                f'<text x="{ax:.1f}" y="{baseline:.1f}" text-anchor="{anchor}" xml:space="preserve">{spans}</text>'
            )
        y += height
    return laid


# --------------------------------------------------------------------------- icons
def fetch_icon(url: str) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / (re.sub(r"[^A-Za-z0-9]+", "_", url)[-120:] + ".svg")
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": "architecture-diagram-author"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed official host
        body = resp.read().decode("utf-8")
    if "<svg" not in body[:2000]:
        raise ValueError("not an svg")
    cached.write_text(body, encoding="utf-8")
    return body


_icon_seq = 0


def inline_icon(raw_svg: str, x: float, y: float, w: float, h: float) -> str:
    """Nested <svg> with every id AND css class namespaced per instance.

    Icons of the collection reuse ids (gradients) and class names (.cls-1) with
    different meanings; <style> rules are document-wide, so both must be unique.
    """
    global _icon_seq
    prefix = f"i{_icon_seq}"
    _icon_seq += 1
    svg = re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->", "", raw_svg, flags=re.S).strip()
    svg = re.sub(r"<title>.*?</title>", "", svg, flags=re.S)
    open_m = re.search(r"<svg\b[^>]*>", svg, re.I)
    if not open_m:
        raise ValueError("no <svg> root in icon")
    root_attrs = dict(re.findall(r'([\w:-]+)="([^"]*)"', open_m.group(0)))
    view_box = root_attrs.get("viewBox") or f"0 0 {num(root_attrs.get('width'), 48):g} {num(root_attrs.get('height'), 48):g}"
    inner = svg[open_m.end() : svg.rindex("</svg>")]

    for old in dict.fromkeys(re.findall(r'\sid="([^"]+)"', inner)):
        safe = re.escape(old)
        inner = re.sub(rf'(\sid="){safe}(")', rf"\g<1>{prefix}_{old}\g<2>", inner)
        inner = re.sub(rf"url\(\s*#{safe}\s*\)", f"url(#{prefix}_{old})", inner)
        inner = re.sub(rf'((?:xlink:)?href=")#{safe}(")', rf"\g<1>#{prefix}_{old}\g<2>", inner)

    classes: set[str] = set()
    for attr in re.findall(r'\sclass="([^"]+)"', inner):
        classes.update(attr.split())
    if classes:
        inner = re.sub(
            r'(\sclass=")([^"]+)(")',
            lambda m: m.group(1) + " ".join(f"{prefix}_{c}" for c in m.group(2).split()) + m.group(3),
            inner,
        )

        def scope_css(block: re.Match) -> str:
            css = block.group(2)
            for name in sorted(classes, key=len, reverse=True):
                css = re.sub(rf"(?<![\w-])\.{re.escape(name)}(?![\w-])", f".{prefix}_{name}", css)
            return block.group(1) + css + block.group(3)

        inner = re.sub(r"(<style[^>]*>)(.*?)(</style>)", scope_css, inner, flags=re.S)
    return f'<svg x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" viewBox="{view_box}">{inner}</svg>'


# --------------------------------------------------------------------------- edges
def _side(fx: float, fy: float) -> str | None:
    if fx <= 0.001:
        return "left"
    if fx >= 0.999:
        return "right"
    if fy <= 0.001:
        return "top"
    if fy >= 0.999:
        return "bottom"
    return None


def _terminal(cell: Cell | None, st: dict, prefix: str, loose, toward) -> tuple[tuple[float, float] | None, str | None]:
    if cell is None:
        return loose, None
    if f"{prefix}X" in st or f"{prefix}Y" in st:
        fx, fy = num(st.get(f"{prefix}X"), 0.5), num(st.get(f"{prefix}Y"), 0.5)
        point = (cell.x + cell.w * fx + num(st.get(f"{prefix}Dx")), cell.y + cell.h * fy + num(st.get(f"{prefix}Dy")))
        return point, _side(fx, fy)
    # no constraint: leave through the side facing the next point
    cx, cy = cell.x + cell.w / 2, cell.y + cell.h / 2
    tx, ty = toward
    if abs(tx - cx) * cell.h > abs(ty - cy) * cell.w:
        return ((cell.x + cell.w, cy), "right") if tx > cx else ((cell.x, cy), "left")
    return ((cx, cell.y + cell.h), "bottom") if ty > cy else ((cx, cell.y), "top")


def route(edge: Cell, by_id: dict[str, Cell]):
    st = edge.style
    src, tgt = by_id.get(edge.source or ""), by_id.get(edge.target or "")

    def center(c: Cell | None, fallback):
        return (c.x + c.w / 2, c.y + c.h / 2) if c else fallback

    first_hint = edge.points[0] if edge.points else center(tgt, edge.target_point)
    last_hint = edge.points[-1] if edge.points else center(src, edge.source_point)
    start, s_side = _terminal(src, st, "exit", edge.source_point, first_hint)
    end, e_side = _terminal(tgt, st, "entry", edge.target_point, last_hint)
    if start is None or end is None:
        return None, None, None

    raw = [start, *edge.points, end]
    out = [start]
    for i in range(1, len(raw)):
        px, py = out[-1]
        qx, qy = raw[i]
        if abs(px - qx) > 0.5 and abs(py - qy) > 0.5:
            first, last = i == 1, i == len(raw) - 1
            h_out = first and s_side in ("left", "right")
            v_out = first and s_side in ("top", "bottom")
            h_in = last and e_side in ("left", "right")
            v_in = last and e_side in ("top", "bottom")
            if h_out and h_in:
                mx = (px + qx) / 2
                out += [(mx, py), (mx, qy)]
            elif v_out and v_in:
                my = (py + qy) / 2
                out += [(px, my), (qx, my)]
            elif h_out or v_in:
                out.append((qx, py))
            elif v_out or h_in:
                out.append((px, qy))
            else:
                prev_h = len(out) > 1 and abs(out[-1][1] - out[-2][1]) < 0.5
                out.append((px, qy) if prev_h else (qx, py))
        out.append((qx, qy))

    pts = [out[0]]
    for p in out[1:]:
        if abs(p[0] - pts[-1][0]) > 0.5 or abs(p[1] - pts[-1][1]) > 0.5:
            pts.append(p)
    merged = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, b, c = merged[-1], pts[i], pts[i + 1]
        if (abs(a[0] - b[0]) < 0.5 and abs(b[0] - c[0]) < 0.5) or (abs(a[1] - b[1]) < 0.5 and abs(b[1] - c[1]) < 0.5):
            continue
        merged.append(b)
    merged.append(pts[-1])
    return merged, s_side, e_side


def segment_hits_rect(a, b, rect, pad: float) -> bool:
    x0, y0, x1, y1 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
    if abs(a[1] - b[1]) < 0.5:  # horizontal
        y = a[1]
        lo, hi = sorted((a[0], b[0]))
        return y0 < y < y1 and lo < x1 and hi > x0
    x = a[0]
    lo, hi = sorted((a[1], b[1]))
    return x0 < x < x1 and lo < y1 and hi > y0


def rects_overlap(r1, r2, tol: float = 0.5) -> bool:
    return r1[0] < r2[2] - tol and r2[0] < r1[2] - tol and r1[1] < r2[3] - tol and r2[1] < r1[3] - tol


# --------------------------------------------------------------------------- render
def render(src: Path, out_svg: Path, out_png: Path, width: int, height: int) -> int:
    cells = load_cells(src)
    by_id = {c.id: c for c in cells if c.vertex}
    parts: list[str] = []
    problems: list[str] = []
    obstacles: list[tuple[str, tuple[float, float, float, float]]] = []
    edges: list[tuple[Cell, list]] = []

    for c in cells:
        kind = c.kind
        st = c.style
        if kind in ("container", "box"):
            dash = ""
            sw = num(st.get("strokeWidth"), 1)
            if st.get("dashed") == "1":
                pattern = [num(v) * sw for v in st.get("dashPattern", "3 3").split()]
                dash = f' stroke-dasharray="{" ".join(f"{v:g}" for v in pattern)}"'
            fill = st.get("fillColor", "#ffffff")
            parts.append(
                f'<rect x="{c.x:g}" y="{c.y:g}" width="{c.w:g}" height="{c.h:g}" '
                f'fill="{"none" if fill == "none" else fill}" stroke="{st.get("strokeColor", "#000000")}" '
                f'stroke-width="{sw:g}"{dash}/>'
            )
            laid = layout_label(c)
            parts += laid.svg
            problems += [f"{c.id}: {msg}" for msg in laid.overflow]
            if kind == "box":
                obstacles.append((c.id, c.rect))
            else:
                obstacles += [(f"{c.id}:title", ext) for ext in laid.extents]
        elif kind == "icon":
            url = st.get("image", "")
            try:
                parts.append(inline_icon(fetch_icon(url), c.x, c.y, c.w, c.h))
            except Exception as exc:  # noqa: BLE001 - reported, keeps rendering
                problems.append(f"{c.id}: icon failed ({exc}) :: {url}")
            obstacles.append((c.id, c.rect))
        elif kind == "text":
            laid = layout_label(c)
            parts += laid.svg
            problems += [f"{c.id}: {msg}" for msg in laid.overflow]
            obstacles += [(c.id, ext) for ext in laid.extents]
        elif kind == "edge":
            path, s_side, e_side = route(c, by_id)
            if not path:
                problems.append(f"{c.id}: unroutable edge")
                continue
            edges.append((c, path))
            color = st.get("strokeColor", "#333333")
            sw = num(st.get("strokeWidth"), 1)
            dash = ""
            if st.get("dashed") == "1":
                pattern = [num(v) * sw for v in st.get("dashPattern", "3 3").split()]
                dash = f' stroke-dasharray="{" ".join(f"{v:g}" for v in pattern)}"'
            # arrowhead drawn as a polygon: orientation never depends on marker support
            (ax, ay), (bx, by) = path[-2], path[-1]
            seg = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 or 1.0
            ux, uy = (bx - ax) / seg, (by - ay) / seg
            has_arrow = st.get("endArrow", "classic") != "none"
            line = list(path)
            if has_arrow:
                line[-1] = (bx - ux * (ARROW_LEN - 1.5), by - uy * (ARROW_LEN - 1.5))
            d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f} {y:.1f}" for i, (x, y) in enumerate(line))
            parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw:g}"{dash}/>')
            if has_arrow:
                baseX, baseY = bx - ux * ARROW_LEN, by - uy * ARROW_LEN
                px, py = -uy * ARROW_HALF, ux * ARROW_HALF
                parts.append(
                    f'<path d="M{bx:.1f} {by:.1f} L{baseX + px:.1f} {baseY + py:.1f} '
                    f'L{baseX - px:.1f} {baseY - py:.1f} Z" fill="{color}"/>'
                )

            if c.source or c.target:
                first = path[1][0] - path[0][0], path[1][1] - path[0][1]
                first_len = abs(first[0]) + abs(first[1])
                final_len = abs(bx - ax) + abs(by - ay)
                if final_len < MIN_FINAL:
                    problems.append(f"{c.id}: final segment {final_len:.0f}px (< {MIN_FINAL:g})")
                if first_len < MIN_FIRST:
                    problems.append(f"{c.id}: first segment {first_len:.0f}px (< {MIN_FIRST:g})")
                horizontal = abs(ay - by) < 0.5
                expect = {"left": (horizontal and bx > ax), "right": (horizontal and bx < ax),
                          "top": (not horizontal and by > ay), "bottom": (not horizontal and by < ay)}
                if e_side and not expect[e_side]:
                    problems.append(f"{c.id}: arrow does not enter the {e_side} side perpendicularly")
                if s_side:
                    fh = abs(first[1]) < 0.5
                    ok = {"left": fh and first[0] < 0, "right": fh and first[0] > 0,
                          "top": (not fh) and first[1] < 0, "bottom": (not fh) and first[1] > 0}[s_side]
                    if not ok:
                        problems.append(f"{c.id}: first segment does not leave the {s_side} side perpendicularly")
        else:
            continue

    # ---- lint: edges vs obstacles -------------------------------------------------
    for e, path in edges:
        own = {e.source, e.target, f"{e.source}_icon", f"{e.target}_icon"}
        for a, b in zip(path, path[1:]):
            for oid, rect in obstacles:
                if oid in own:
                    continue
                if segment_hits_rect(a, b, rect, pad=2.0):
                    problems.append(f"{e.id}: segment {a}->{b} crosses {oid}")

    # ---- lint: edges on top of each other -----------------------------------------
    segs = []
    for e, path in edges:
        for a, b in zip(path, path[1:]):
            segs.append((e.id, a, b))
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            ei, a1, b1 = segs[i]
            ej, a2, b2 = segs[j]
            if ei == ej:
                continue
            h1, h2 = abs(a1[1] - b1[1]) < 0.5, abs(a2[1] - b2[1]) < 0.5
            if h1 and h2 and abs(a1[1] - a2[1]) < 3:
                lo, hi = max(min(a1[0], b1[0]), min(a2[0], b2[0])), min(max(a1[0], b1[0]), max(a2[0], b2[0]))
                if hi - lo > 2:
                    problems.append(f"{ei} and {ej} overlap horizontally at y={a1[1]:g}")
            if not h1 and not h2 and abs(a1[0] - a2[0]) < 3:
                lo, hi = max(min(a1[1], b1[1]), min(a2[1], b2[1])), min(max(a1[1], b1[1]), max(a2[1], b2[1]))
                if hi - lo > 2:
                    problems.append(f"{ei} and {ej} overlap vertically at x={a1[0]:g}")

    # ---- lint: overlapping boxes / texts ------------------------------------------
    for i in range(len(obstacles)):
        for j in range(i + 1, len(obstacles)):
            (ia, ra), (ib, rb) = obstacles[i], obstacles[j]
            base_a, base_b = ia.split(":")[0], ib.split(":")[0]
            if base_a == base_b or ia == f"{base_b}_icon" or ib == f"{base_a}_icon":
                continue
            if ia.endswith("_icon") and ia[: -len("_icon")] == base_b:
                continue
            if ib.endswith("_icon") and ib[: -len("_icon")] == base_a:
                continue
            if rects_overlap(ra, rb):
                problems.append(f"{ia} overlaps {ib}")

    # ---- lint: boxes straddling a container border --------------------------------
    containers = [c for c in cells if c.vertex and c.kind == "container"]
    for c in cells:
        if not c.vertex or c.kind not in ("box", "container") or c.id.endswith("_icon"):
            continue
        for k in containers:
            if k.id == c.id:
                continue
            r, kr = c.rect, k.rect
            inside = r[0] >= kr[0] and r[1] >= kr[1] and r[2] <= kr[2] and r[3] <= kr[3]
            encloses = kr[0] >= r[0] and kr[1] >= r[1] and kr[2] <= r[2] and kr[3] <= r[3]
            if rects_overlap(r, kr) and not inside and not encloses:
                problems.append(f"{c.id} straddles the border of {k.id}")

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" font-family="{FONT_FAMILY}">\n'
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>\n' + "\n".join(parts) + "\n</svg>\n"
    )
    if re.search(r'href="(?!#)', svg) or re.search(r"url\((?!#)", svg):
        problems.append("SVG still references an external resource")
    ET.fromstring(svg)  # well-formed or raise

    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg, encoding="utf-8")
    print(f"svg -> {out_svg} ({len(svg) / 1024:.0f} kB)")

    import resvg_py  # type: ignore

    out_png.write_bytes(bytes(resvg_py.svg_to_bytes(svg_string=svg, width=width, background="#ffffff")))
    print(f"png -> {out_png}")

    if problems:
        print(f"\nLINT: {len(problems)} finding(s)")
        for p in problems:
            print("  - " + p)
        return 1
    print("lint clean: no edge crosses a box or label, arrows perpendicular, text fits")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", type=Path, default=REPO / "docs" / "regulatory-desk.drawio")
    parser.add_argument("--svg", type=Path, default=REPO / "docs" / "images" / "regulatory-desk.svg")
    parser.add_argument("--png", type=Path, default=REPO / "docs" / "images" / "regulatory-desk.png")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    args = parser.parse_args()
    return render(args.src, args.svg, args.png, args.width, args.height)


if __name__ == "__main__":
    sys.exit(main())
