"""Draw each library block as an SVG picture, straight from acl_geometry.

Writes:
  docs/previews/blocks/<BLOCK>.svg   one picture per block
  docs/previews/blocks/blocks.json   name, family, description and size of
                                     every block (read by the portable app)

Run:  python scripts/block_svg.py

The DXF files are not touched, so this can run on its own. The pictures use
``currentColor`` for lines and fills, so a web page can colour them.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acl_geometry as g  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTDIR = ROOT / "docs" / "previews" / "blocks"

FAMILIES = {
    "section-marker": ("Section marker", "剖面索號", ["SECMARK"]),
    "table-chair": ("Table and chairs", "桌椅組", ["TCHAIRS", "TCSIZE"]),
    "north-arrow": ("North arrow", "指北針", ["NARROW", "NSTYLE"]),
}


# --------------------------------------------------------------------------
# 2D transform: x' = a*x + b*y + e, y' = c*x + d*y + f
# --------------------------------------------------------------------------
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def compose(outer, inner):
    a1, b1, c1, d1, e1, f1 = outer
    a2, b2, c2, d2, e2, f2 = inner
    return (
        a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
        a1 * e2 + b1 * f2 + e1, c1 * e2 + d1 * f2 + f1,
    )


def insert_xform(ins: g.Insert):
    r = math.radians(ins.rot)
    cs, sn = math.cos(r), math.sin(r)
    # scale, then rotate, then move
    return (cs * ins.sx, -sn * ins.sy, sn * ins.sx, cs * ins.sy, ins.p[0], ins.p[1])


def apply(m, p):
    a, b, c, d, e, f = m
    return (a * p[0] + b * p[1] + e, c * p[0] + d * p[1] + f)


# --------------------------------------------------------------------------
# Flatten a block into world-space shapes
# --------------------------------------------------------------------------
def arc_points(c, r, a0, a1, step=6.0):
    while a1 <= a0:
        a1 += 360.0
    n = max(2, int(math.ceil((a1 - a0) / step)) + 1)
    return [g.polar(r, a0 + (a1 - a0) * i / (n - 1), c) for i in range(n)]


def bulge_points(p1, p2, bulge):
    if abs(bulge) < 1e-9:
        return [p1, p2]
    theta = 4 * math.atan(bulge)  # included angle, + is counter-clockwise
    chord = math.dist(p1, p2)
    r = chord / (2 * math.sin(abs(theta) / 2))
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
    ux, uy = (p2[0] - p1[0]) / chord, (p2[1] - p1[1]) / chord
    h = r * math.cos(abs(theta) / 2)  # centre distance from the chord
    side = 1 if theta > 0 else -1
    if abs(theta) > math.pi:
        h = -h
    cx, cy = mx - uy * h * side, my + ux * h * side
    a0 = math.degrees(math.atan2(p1[1] - cy, p1[0] - cx))
    a1 = math.degrees(math.atan2(p2[1] - cy, p2[0] - cx))
    if theta > 0:
        pts = arc_points((cx, cy), r, a0, a1)
    else:
        pts = arc_points((cx, cy), r, a1, a0)[::-1]
    pts[0], pts[-1] = p1, p2
    return pts


def flatten(entities, by_name, m=IDENTITY, out=None):
    """Return a list of ('line', pts, closed) / ('fill', pts) / ('text', ...)."""
    if out is None:
        out = []
    for e in entities:
        if isinstance(e, g.Line):
            out.append(("line", [apply(m, e.p1), apply(m, e.p2)], False))
        elif isinstance(e, g.Circle):
            pts = arc_points(e.c, e.r, 0, 360)
            out.append(("line", [apply(m, p) for p in pts], True))
        elif isinstance(e, g.Arc):
            out.append(("line", [apply(m, p) for p in arc_points(e.c, e.r, e.a0, e.a1)], False))
        elif isinstance(e, g.Poly):
            n = len(e.pts)
            bulges = e.bulges or [0.0] * n
            segs = n if e.closed else n - 1
            pts = [e.pts[0]]
            for i in range(segs):
                pts += bulge_points(e.pts[i], e.pts[(i + 1) % n], bulges[i])[1:]
            out.append(("line", [apply(m, p) for p in pts], e.closed))
        elif isinstance(e, g.Solid):
            out.append(("fill", [apply(m, p) for p in e.pts]))
        elif isinstance(e, (g.Text, g.AttDef)):
            s = e.s if isinstance(e, g.Text) else e.default
            rot = e.rot if isinstance(e, g.Text) else 0.0
            d = apply(m, g.polar(1, rot)), apply(m, (0, 0))
            ang = math.degrees(math.atan2(d[0][1] - d[1][1], d[0][0] - d[1][0]))
            scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
            out.append(("text", apply(m, e.p), e.h * scale, s, g.readable_angle(ang)))
        elif isinstance(e, g.Insert):
            flatten(by_name[e.name].entities, by_name, compose(m, insert_xform(e)), out)
        else:
            raise TypeError(f"unknown primitive {e!r}")
    return out


def bounds(shapes):
    xs, ys = [], []
    for s in shapes:
        if s[0] == "text":
            (x, y), h, txt = s[1], s[2], s[3]
            w = 0.7 * h * max(1, len(txt))
            xs += [x - w / 2, x + w / 2]
            ys += [y - h / 2, y + h / 2]
        else:
            xs += [p[0] for p in s[1]]
            ys += [p[1] for p in s[1]]
    return min(xs), min(ys), max(xs), max(ys)


# --------------------------------------------------------------------------
# SVG
# --------------------------------------------------------------------------
def fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def block_svg(block: g.Block, by_name) -> tuple[str, tuple]:
    shapes = flatten(block.entities, by_name)
    x0, y0, x1, y1 = bounds(shapes)
    pad = 0.06 * max(x1 - x0, y1 - y0)
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    w, h = x1 - x0, y1 - y0

    def pt(p):  # SVG y runs down
        return f"{fmt(p[0])},{fmt(-p[1])}"

    body = []
    for s in shapes:
        if s[0] == "line":
            tag = "polygon" if s[2] else "polyline"
            body.append(f'<{tag} points="{" ".join(pt(p) for p in s[1])}"/>')
        elif s[0] == "fill":
            body.append(f'<polygon class="f" points="{" ".join(pt(p) for p in s[1])}"/>')
        else:
            (x, y), th, txt, rot = s[1], s[2], s[3], s[4]
            body.append(
                f'<text x="{fmt(x)}" y="{fmt(-y)}" font-size="{fmt(th)}" '
                f'transform="rotate({fmt(-rot)} {fmt(x)} {fmt(-y)})">{escape(txt)}</text>'
            )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{fmt(x0)} {fmt(-y1)} {fmt(w)} {fmt(h)}" '
        f'width="{fmt(w)}mm" height="{fmt(h)}mm">\n'
        f"<title>{escape(block.name)}</title>\n"
        "<style>"
        "polyline,polygon{fill:none;stroke:currentColor;stroke-width:1.4px;"
        "vector-effect:non-scaling-stroke;stroke-linejoin:round}"
        ".f{fill:currentColor;stroke:currentColor;stroke-width:0.6px;"
        "vector-effect:non-scaling-stroke;stroke-linejoin:round}"
        "text{fill:currentColor;stroke:none;font-family:Arial,sans-serif;"
        "text-anchor:middle;dominant-baseline:central}"
        "</style>\n<g>\n" + "\n".join(body) + "\n</g>\n</svg>\n"
    )
    return svg, (x1 - x0 - 2 * pad, y1 - y0 - 2 * pad)


def main() -> None:
    blocks = g.all_blocks()
    by_name = {b.name: b for b in blocks}
    OUTDIR.mkdir(parents=True, exist_ok=True)
    manifest = {"families": [], "blocks": []}
    for key, (en, zh, cmds) in FAMILIES.items():
        manifest["families"].append({"id": key, "name": en, "name_zh": zh, "commands": cmds})
    for b in blocks:
        svg, (w, h) = block_svg(b, by_name)
        (OUTDIR / f"{b.name}.svg").write_text(svg, encoding="utf-8", newline="\n")
        manifest["blocks"].append({
            "name": b.name,
            "family": b.family,
            "description": b.description,
            "dxf": f"blocks/{b.family}/{b.name}.dxf",
            "svg": f"docs/previews/blocks/{b.name}.svg",
            "size_mm": [round(w, 1), round(h, 1)],
            "attributes": b.has_attributes,
        })
    out = OUTDIR / "blocks.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8", newline="\n")
    print(f"{len(blocks)} SVG previews and {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
