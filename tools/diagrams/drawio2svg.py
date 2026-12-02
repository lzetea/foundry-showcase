"""Render a .drawio page to a self-contained SVG + PNG (used for docs/architecture*.drawio).

The .drawio is the single source of truth. Icons are downloaded from the official
Microsoft collection (aka.ms/MsiconsCollections) and INLINED as nested <svg> nodes so
the emitted SVG is 100% self-contained and renders on GitHub.

    python tools/diagrams/drawio2svg.py                       # docs/architecture.drawio
    python tools/diagrams/drawio2svg.py --src docs/architecture-rfp-copilot.drawio \
        --svg docs/images/architecture-rfp-copilot.svg --png docs/images/architecture-rfp-copilot.png \
        --width 1880 --height 920
"""

from __future__ import annotations

import html
import os
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SRC = REPO / "docs" / "architecture.drawio"
OUT_SVG = REPO / "docs" / "images" / "architecture.svg"
OUT_PNG = REPO / "docs" / "images" / "architecture.png"
CACHE = HERE / "icon-cache"

PAGE_W, PAGE_H = 1850, 900
FONT = "Segoe UI, Helvetica, Arial, sans-serif"

ATTR_RE = re.compile(r'([\w:-]+)="([^"]*)"')
# self-closing form first; the child <mxPoint .../> must not terminate a wrapping <mxCell>
CELL_RE = re.compile(r"<mxCell\b[^>]*/>|<mxCell\b[^>]*>.*?</mxCell>", re.S)
GEO_RE = re.compile(r"<mxGeometry\b[^>]*>")
ARRAY_RE = re.compile(r'<Array as="points">(.*?)</Array>', re.S)
POINT_RE = re.compile(r"<mxPoint\b[^>]*/>")


def unescape(value: str) -> str:
    return html.unescape(value)


def read_attrs(tag: str) -> dict[str, str]:
    return {k: unescape(v) for k, v in ATTR_RE.findall(tag)}


def num(value) -> float:
    """draw.io strips attributes whose value is 0 -> always default to 0."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def parse_style(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in raw.split(";"):
        if not part:
            continue
        key, sep, val = part.partition("=")
        out[key] = val if sep else "1"
    return out


class Cell:
    def __init__(self, chunk: str) -> None:
        head = chunk[: chunk.index(">") + 1]
        a = read_attrs(head)
        geo_m = GEO_RE.search(chunk)
        g = read_attrs(geo_m.group(0)) if geo_m else {}
        self.id = a.get("id", "")
        self.value = a.get("value", "")
        self.style = parse_style(a.get("style", ""))
        self.vertex = a.get("vertex") == "1"
        self.edge = a.get("edge") == "1"
        self.source = a.get("source")
        self.target = a.get("target")
        self.x, self.y = num(g.get("x")), num(g.get("y"))
        self.w, self.h = num(g.get("width")), num(g.get("height"))
        self.points: list[tuple[float, float]] = []
        arr = ARRAY_RE.search(chunk)
        if arr:
            for pt in POINT_RE.findall(arr.group(1)):
                p = read_attrs(pt)
                self.points.append((num(p.get("x")), num(p.get("y"))))
        self.source_point = self._loose_point(chunk, "sourcePoint")
        self.target_point = self._loose_point(chunk, "targetPoint")

    @staticmethod
    def _loose_point(chunk: str, kind: str):
        m = re.search(r'<mxPoint\b[^>]*as="%s"[^>]*/>' % kind, chunk)
        if not m:
            return None
        p = read_attrs(m.group(0))
        return (num(p.get("x")), num(p.get("y")))


# ------------------------------------------------------------------ label helpers
def parse_label(raw: str) -> list[dict]:
    """Supports the html subset used in the .drawio: <b>, <br>, <font style=font-size:Npx>."""
    lines = []
    for piece in re.split(r"<br\s*/?>", raw, flags=re.I):
        bold = bool(re.search(r"<b>", piece, re.I))
        size_m = re.search(r"font-size:\s*(\d+)px", piece, re.I)
        text = unescape(re.sub(r"<[^>]+>", "", piece)).strip()
        if text:
            lines.append({"text": text, "bold": bold, "size": int(size_m.group(1)) if size_m else None})
    return lines


def text_width(text: str, size: float, bold: bool = False) -> float:
    return len(text) * size * (0.575 if bold else 0.5)


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ------------------------------------------------------------------ icon inlining
def fetch_icon(url: str) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / (re.sub(r"[^A-Za-z0-9]+", "_", url)[-120:] + ".svg")
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": "architecture-diagram-author"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed official host
        body = resp.read().decode("utf-8")
    cached.write_text(body, encoding="utf-8")
    return body


_icon_seq = 0


def inline_icon(raw_svg: str, x: float, y: float, w: float, h: float) -> str:
    global _icon_seq
    prefix = f"ic{_icon_seq}"
    _icon_seq += 1
    svg = re.sub(r"<\?xml.*?\?>", "", raw_svg, flags=re.S)
    svg = re.sub(r"<!DOCTYPE.*?>", "", svg, flags=re.S)
    svg = re.sub(r"<!--.*?-->", "", svg, flags=re.S).strip()
    open_m = re.search(r"<svg\b[^>]*>", svg, re.I)
    if not open_m:
        raise ValueError("no <svg> root in icon")
    attrs = read_attrs(open_m.group(0))
    view_box = attrs.get("viewBox")
    if not view_box:
        view_box = f"0 0 {num(attrs.get('width')) or 48} {num(attrs.get('height')) or 48}"
    inner = svg[open_m.end() : svg.rindex("</svg>")]
    # namespace every id so gradients/clip-paths of duplicated icons never collide
    for old in dict.fromkeys(re.findall(r'\sid="([^"]+)"', inner)):
        safe = re.escape(old)
        inner = re.sub(rf'(\sid=")({safe})(")', rf'\g<1>{prefix}_{old}\g<3>', inner)
        inner = re.sub(rf"url\(#{safe}\)", f"url(#{prefix}_{old})", inner)
        inner = re.sub(rf'((?:xlink:)?href=")#{safe}(")', rf'\g<1>#{prefix}_{old}\g<2>', inner)
    return f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="{view_box}" overflow="visible">{inner}</svg>'


# ------------------------------------------------------------------ edge geometry
def anchor(box: Cell, fx: float, fy: float) -> tuple[float, float]:
    return (box.x + box.w * fx, box.y + box.h * fy)


def build_path(edge: Cell, by_id: dict[str, Cell]):
    s = edge.style
    start = anchor(by_id[edge.source], num(s.get("exitX")), num(s.get("exitY"))) if edge.source in by_id else edge.source_point
    end = anchor(by_id[edge.target], num(s.get("entryX")), num(s.get("entryY"))) if edge.target in by_id else edge.target_point
    if start is None or end is None:
        return None

    raw = [start, *edge.points, end]
    # draw.io only stores waypoints, not elbows: rebuild strict orthogonal routing
    out = [raw[0]]
    for i in range(1, len(raw)):
        px, py = out[-1]
        cx, cy = raw[i]
        if abs(px - cx) > 0.5 and abs(py - cy) > 0.5:
            last = i == len(raw) - 1
            # the final approach must stay perpendicular to the target edge
            if last and num(s.get("entryY")) in (0.0, 1.0):
                out.append((cx, py))
            elif last:
                out.append((px, cy))
            else:
                out.append((cx, py))
        out.append((cx, cy))

    dedup = [out[0]]
    for p in out[1:]:
        if abs(p[0] - dedup[-1][0]) > 0.5 or abs(p[1] - dedup[-1][1]) > 0.5:
            dedup.append(p)
    return dedup


def label_spot(path):
    best = None
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        horiz = abs(ay - by) < 0.5
        length = abs(bx - ax) if horiz else abs(by - ay)
        score = length + (10000 if horiz else 0)  # strongly prefer horizontal runs
        if best is None or score > best["score"]:
            best = {"score": score, "horiz": horiz, "x": (ax + bx) / 2, "y": (ay + by) / 2}
    return best


# ------------------------------------------------------------------ render
def main() -> int:
    import argparse

    global SRC, OUT_SVG, OUT_PNG, PAGE_W, PAGE_H
    parser = argparse.ArgumentParser(description="Render a .drawio to a self-contained SVG + PNG.")
    parser.add_argument("--src", type=Path, default=SRC)
    parser.add_argument("--svg", type=Path, default=OUT_SVG)
    parser.add_argument("--png", type=Path, default=OUT_PNG)
    parser.add_argument("--width", type=int, default=PAGE_W)
    parser.add_argument("--height", type=int, default=PAGE_H)
    args = parser.parse_args()
    SRC, OUT_SVG, OUT_PNG, PAGE_W, PAGE_H = args.src, args.svg, args.png, args.width, args.height

    xml = SRC.read_text(encoding="utf-8")
    cells = [Cell(chunk) for chunk in CELL_RE.findall(xml)]
    by_id = {c.id: c for c in cells if c.vertex}

    containers = [c for c in cells if c.vertex and c.id.startswith("CT_")]
    boxes = [c for c in cells if c.vertex and c.style.get("shape") == "label"]
    texts = [c for c in cells if c.vertex and c.style.get("text") == "1"]
    edges = [c for c in cells if c.edge]

    parts: list[str] = []
    markers: dict[str, str] = {}
    failures: list[str] = []

    for c in containers:
        parts.append(
            f'<rect x="{c.x}" y="{c.y}" width="{c.w}" height="{c.h}" fill="{c.style["fillColor"]}" '
            f'stroke="{c.style["strokeColor"]}" stroke-width="2" stroke-dasharray="8 6"/>'
        )
        parts.append(
            f'<text x="{c.x + 10}" y="{c.y + 20}" font-family="{FONT}" font-size="12" font-weight="700" '
            f'fill="{c.style["fontColor"]}">{esc(unescape(c.value))}</text>'
        )

    for c in boxes:
        parts.append(
            f'<rect x="{c.x}" y="{c.y}" width="{c.w}" height="{c.h}" fill="{c.style["fillColor"]}" '
            f'stroke="{c.style["strokeColor"]}" stroke-width="1.5"/>'
        )
        url = c.style.get("image")
        if url:
            try:
                iw = num(c.style.get("imageWidth")) or 26
                ih = num(c.style.get("imageHeight")) or 26
                parts.append(inline_icon(fetch_icon(url), c.x + 10, c.y + (c.h - ih) / 2, iw, ih))
            except Exception as exc:  # noqa: BLE001 - reported below, keeps rendering
                failures.append(f"{c.id}: {exc} :: {url}")

        lines = parse_label(c.value)
        tx = c.x + (num(c.style.get("spacingLeft")) or 42)
        total = sum((ln["size"] or 11) + 4 for ln in lines) - 4
        ty = c.y + c.h / 2 - total / 2
        for ln in lines:
            size = ln["size"] or 11
            ty += size
            fill = c.style["fontColor"] if ln["bold"] else "#5b6470"
            parts.append(
                f'<text x="{tx}" y="{ty}" font-family="{FONT}" font-size="{size}" '
                f'font-weight="{700 if ln["bold"] else 400}" fill="{fill}">{esc(ln["text"])}</text>'
            )
            ty += 4

    for e in edges:
        path = build_path(e, by_id)
        if not path:
            continue
        color = e.style.get("strokeColor", "#333333")
        key = color.lstrip("#")
        markers.setdefault(key, color)
        d = " ".join(f"{'M' if i == 0 else 'L'}{x} {y}" for i, (x, y) in enumerate(path))
        dash = ""
        if e.style.get("dashed") == "1":
            dash = f' stroke-dasharray="{e.style.get("dashPattern", "6 4")}"'
        parts.append(
            f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{e.style.get("strokeWidth", 2)}"'
            f'{dash} marker-end="url(#arrow-{key})"/>'
        )
        if e.value:
            spot = label_spot(path)
            size = num(e.style.get("fontSize")) or 10
            wpx = text_width(e.value, size) + 10
            lx = spot["x"] if spot["horiz"] else spot["x"] + 8 + wpx / 2
            ly = spot["y"] - 6 if spot["horiz"] else spot["y"]
            parts.append(
                f'<rect x="{lx - wpx / 2}" y="{ly - size + 1}" width="{wpx}" height="{size + 5}" '
                f'fill="#ffffff" fill-opacity="0.9"/>'
            )
            parts.append(
                f'<text x="{lx}" y="{ly}" text-anchor="middle" font-family="{FONT}" font-size="{size}" '
                f'fill="{e.style.get("fontColor", color)}">{esc(unescape(e.value))}</text>'
            )

    for c in texts:
        raw = unescape(c.value)
        lines = parse_label(c.value) if "<" in c.value else [{"text": t, "bold": False, "size": None} for t in raw.split("\n")]
        size0 = num(c.style.get("fontSize")) or 12
        if c.style.get("verticalAlign") == "top":
            ty = c.y + size0
        else:
            ty = c.y + c.h / 2 - (len(lines) - 1) * (size0 + 3) / 2 + size0 / 3
        for ln in lines:
            size = ln["size"] or size0
            parts.append(
                f'<text x="{c.x}" y="{ty}" font-family="{FONT}" font-size="{size}" '
                f'font-weight="{700 if ln["bold"] else 400}" fill="{c.style.get("fontColor", "#333333")}">'
                f"{esc(ln['text'])}</text>"
            )
            ty += size + 3

    # orient="auto-start-reverse" is ignored by resvg -> always use orient="auto"
    defs = "".join(
        f'<marker id="arrow-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        f'orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="{color}"/></marker>'
        for k, color in markers.items()
    )

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_W}" height="{PAGE_H}" '
        f'viewBox="0 0 {PAGE_W} {PAGE_H}" font-family="{FONT}">\n'
        f"<defs>{defs}</defs>\n"
        f'<rect width="{PAGE_W}" height="{PAGE_H}" fill="#ffffff"/>\n' + "\n".join(parts) + "\n</svg>\n"
    )

    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(svg, encoding="utf-8")
    print(f"svg  -> {OUT_SVG} ({len(svg) / 1024:.1f} kB)")

    if failures:
        print("\nICON FAILURES:\n" + "\n".join(failures), file=sys.stderr)
        return 1
    if re.search(r'href="https?:', svg) or re.search(r"url\(https?:", svg):
        print("SVG still references external URLs", file=sys.stderr)
        return 1

    rasterize(svg)
    print("all icons inlined, svg is self-contained")
    return 0


def rasterize(svg: str) -> None:
    """PNG from the SVG. Tries resvg, then cairosvg, then Playwright/Chromium."""
    try:
        import resvg_py  # type: ignore

        OUT_PNG.write_bytes(bytes(resvg_py.svg_to_bytes(svg_string=svg, width=1920)))
        print(f"png  -> {OUT_PNG} (resvg)")
        return
    except Exception as exc:  # noqa: BLE001
        print(f"resvg unavailable ({exc})")

    try:
        import cairosvg  # type: ignore

        cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(OUT_PNG), output_width=1920)
        print(f"png  -> {OUT_PNG} (cairosvg)")
        return
    except Exception as exc:  # noqa: BLE001
        print(f"cairosvg unavailable ({exc})")

    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        tmp = OUT_SVG.with_suffix(".tmp.html")
        tmp.write_text(f'<body style="margin:0">{svg}</body>', encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": PAGE_W, "height": PAGE_H}, device_scale_factor=1920 / PAGE_W)
            page.goto(tmp.as_uri())
            page.screenshot(path=str(OUT_PNG), full_page=False)
            browser.close()
        os.unlink(tmp)
        print(f"png  -> {OUT_PNG} (playwright)")
        return
    except Exception as exc:  # noqa: BLE001
        print(f"playwright unavailable ({exc})")

    print("WARNING: no rasterizer available - PNG not regenerated", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
