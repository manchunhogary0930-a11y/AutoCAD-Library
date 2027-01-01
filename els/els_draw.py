"""ELS drawings: one DXF per option (model space in HK1980 Grid metres, A1 paper-space sheets) and PDF sheets."""
import math

import ezdxf
from ezdxf.enums import TextEntityAlignment as TA
from ezdxf.fonts import fonts
from shapely.geometry import LineString, Point

import els_calc as calc

W, H = 841, 594
LAYERS = {  # name: (colour index, linetype, lineweight 1/100 mm)
    "ELS-BOUNDARY": (1, "DASHDOT", 50), "ELS-CAP": (5, "CONTINUOUS", 35), "ELS-WALL": (7, "CONTINUOUS", 50),
    "ELS-STRUT": (3, "CONTINUOUS", 30), "ELS-WALING": (3, "CONTINUOUS", 40), "ELS-TIEBACK": (6, "DASHED", 30),
    "ELS-CUT": (30, "CONTINUOUS", 35), "ELS-OUTSIDE": (1, "CONTINUOUS", 13), "ELS-LAND": (8, "DASHED", 18),
    "ELS-NEIGHBOUR": (8, "CONTINUOUS", 25), "ELS-UTILITY": (4, "DASHED", 25), "ELS-GROUND": (32, "CONTINUOUS", 40),
    "ELS-SOIL": (8, "DASHED", 13), "ELS-WATER": (5, "DASHED", 18), "ELS-GI": (8, "CONTINUOUS", 18),
    "ELS-MONITOR": (200, "CONTINUOUS", 25), "ELS-DIM": (8, "CONTINUOUS", 13), "ELS-TEXT": (7, "CONTINUOUS", 18),
    "ELS-FRAME": (7, "CONTINUOUS", 35), "ELS-TABLE": (7, "CONTINUOUS", 13), "ELS-VIEWPORT": (8, "CONTINUOUS", 0),
}
_font = None


def width(s, h):
    global _font
    if _font is None:
        _font = fonts.make_font("LiberationSans-Regular.ttf", 1.0)
    return _font.text_width(str(s)) * h


def wrap(s, w, h):
    out = []
    for para in str(s).split("\n"):
        cur = ""
        for word in para.split(" "):
            t = (cur + " " + word).strip()
            if cur and width(t, h) > w:
                out.append(cur)
                cur = word
            else:
                cur = t
        out.append(cur)
    return out


def new_doc():
    doc = ezdxf.new("R2018", setup=True)
    doc.units = ezdxf.units.M
    doc.header["$INSUNITS"] = 6
    doc.header["$LTSCALE"] = 1
    doc.header["$PSLTSCALE"] = 1
    doc.styles.add("ELS", font="arial.ttf")
    for n, (c, lt, lw) in LAYERS.items():
        la = doc.layers.add(n, color=c, linetype=lt)
        la.dxf.lineweight = lw
    doc.layers.get("ELS-VIEWPORT").dxf.plot = 0
    return doc


class Sheet:
    """An A1 layout; all coordinates in paper millimetres from the lower-left corner."""

    def __init__(self, doc, meta, no, title, scale="AS SHOWN"):
        self.doc, self.no, self.title = doc, no, title
        self.anchors = {}
        first = [l for l in doc.layouts if l.name == "Layout1"]
        self.p = doc.layouts.new(no)
        if first:
            doc.layouts.delete("Layout1")
        self.p.page_setup(size=(W, H), margins=(0, 0, 0, 0), units="mm")
        for v in list(self.p.query("VIEWPORT")):
            if v.dxf.get("id", 0) != 1:
                self.p.delete_entity(v)
        self.rect(0, 0, W, H, "ELS-TABLE")
        self.rect(20, 10, W - 30, H - 20, "ELS-FRAME")
        x = W - 110
        self.line(x, 10, x, H - 10, "ELS-FRAME")
        y = H - 10
        def cell(h, head, body="", bh=3.2):
            nonlocal y
            self.text(x + 3, y - 5, head, 2)
            ty = y - 7 - bh
            for l in wrap(body, 94, bh):
                self.text(x + 3, ty, l, bh)
                ty -= bh * 1.7
            y -= h
            self.line(x, y, W - 10, y, "ELS-TABLE")
        cell(12, "BD REF:")
        cell(46, "STATUS", "DRAFT FOR REVIEW BY THE RSE AND RGE.\nNOT APPROVED. NOT FOR CONSTRUCTION.\nSizes are preliminary (hand methods).", 3)
        cell(52, "REVISIONS", f"{meta.get('rev', '-')}   {meta['date']}   {meta.get('rev_note', 'First draft for review')}", 2.5)
        cell(34, "PROJECT", meta["project"] + "\n" + meta.get("address", ""), 3.5)
        cell(42, "DRAWING TITLE", title, 4)
        cell(14, "SCALE", scale + " @A1", 3)
        cell(18, "DRAWING NO.          REV.", no + "   " + meta.get("rev", "-"), 5)
        cell(H - 20 - 218 - 206, "AP / RSE / RGE SIGNATURE (90 x 60)")
        self.rect(x + 5, 14, 90, 200, "ELS-TABLE")
        self.text(x + 8, 208, "SPACE FOR BD APPROVAL STAMPS (90 x 200, PNAP ADV-33)", 1.8)

    def line(self, x1, y1, x2, y2, layer="ELS-TABLE"):
        self.p.add_line((x1, y1), (x2, y2), {"layer": layer})

    def rect(self, x, y, w, h, layer="ELS-TABLE"):
        self.p.add_lwpolyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True, dxfattribs={"layer": layer})

    def text(self, x, y, s, h=2.5, align=TA.LEFT, layer="ELS-TEXT", color=256):
        self.p.add_text(str(s), height=h, dxfattribs={"layer": layer, "style": "ELS", "color": color}).set_placement((x, y), align=align)

    def head(self, x, y, s, h=3.5):
        self.text(x, y, s, h)
        self.line(x, y - 1.5, x + width(s, h), y - 1.5, "ELS-FRAME")

    def para(self, x, y, w, items, h=2.5, number=True):
        for i, t in enumerate(items):
            pre = f"{i + 1}." if number else ""
            if pre: self.text(x, y, pre, h)
            for l in wrap(t, w - (8 if number else 0), h):
                self.text(x + (8 if number else 0), y, l, h)
                y -= h * 1.6
            y -= h * .5
        return y

    def table(self, x, y, cols, rows, h=2.3, title=None, key=None):
        """cols: widths; rows[0] is the header. Returns the y of the bottom edge."""
        top = y
        if title:
            self.text(x, y, title, 3.2)
            y -= 2.5
        t0 = y
        for r, row in enumerate(rows):
            cells = [wrap(c, w - 2.4, h) for c, w in zip(row, cols)]
            rh = max(len(c) for c in cells) * h * 1.5 + 1.8
            cx = x
            for c, w in zip(cells, cols):
                for k, l in enumerate(c):
                    self.text(cx + 1.2, y - h - 1.2 - k * h * 1.5, l, h)
                cx += w
            self.line(x, y, x + sum(cols), y, "ELS-FRAME" if r <= 1 else "ELS-TABLE")
            y -= rh
        self.line(x, y, x + sum(cols), y, "ELS-FRAME")
        cx = x
        for w in [0] + list(cols):
            cx += w
            self.line(cx, t0, cx, y, "ELS-TABLE")
        if y < 11:
            raise RuntimeError(f"Table '{title}' runs off sheet {self.no}")
        if key: self.anchors[key] = (x, y, sum(cols), top + 4 - y)
        return y

    def view(self, x, y, w, h, cx, cy, scale):
        vp = self.p.add_viewport(center=(x + w / 2, y + h / 2), size=(w, h), view_center_point=(cx, cy), view_height=h * scale / 1000)
        vp.dxf.layer = "ELS-VIEWPORT"
        vp.dxf.status = 1

    def view_title(self, x, y, s, scale):
        self.text(x, y, s, 5)
        self.line(x, y - 2, x + width(s, 5), y - 2, "ELS-FRAME")
        self.text(x, y - 6.5, f"SCALE 1 : {scale}", 2.8)


SCALES = [50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 750, 1000]


def fit(w, h, pw, ph):
    return next((s for s in SCALES if w * 1000 / s <= pw and h * 1000 / s <= ph), SCALES[-1])


# ------------------------------------------------------------- model space
class Model:
    def __init__(self, doc, scale):
        self.m, self.doc, self.s = doc.modelspace(), doc, scale
        self.k = scale / 1000             # metres per paper millimetre

    def poly(self, pts, layer, close=False, **kw):
        a = {"layer": layer, "ltscale": 5 if LAYERS[layer][1] != "CONTINUOUS" else 1}
        a.update(kw)
        return self.m.add_lwpolyline([(p[0], p[1]) for p in pts], close=close, dxfattribs=a)

    def shape(self, g, layer, **kw):
        for q in getattr(g, "geoms", [g]):
            if q.is_empty: continue
            if q.geom_type == "Polygon":
                self.poly(list(q.exterior.coords)[:-1], layer, True, **kw)
            elif q.geom_type == "LineString":
                self.poly(list(q.coords), layer, **kw)

    def hatch(self, g, layer, pattern="ANSI31", gap=3.0, color=256, solid=False):
        for q in getattr(g, "geoms", [g]):
            if q.geom_type != "Polygon" or q.area < 1e-6: continue
            h = self.m.add_hatch(color=color, dxfattribs={"layer": layer})
            if solid: h.set_solid_fill(color=color)
            else: h.set_pattern_fill(pattern, scale=self.k * gap / 3.175, color=color)
            h.paths.add_polyline_path([c[:2] for c in q.exterior.coords[:-1]], is_closed=True)
            for r in q.interiors:
                h.paths.add_polyline_path([c[:2] for c in r.coords[:-1]], is_closed=True, flags=16)

    def text(self, x, y, s, mm=2.5, align=TA.MIDDLE_CENTER, rot=0, layer="ELS-TEXT"):
        t = self.m.add_text(str(s), height=mm * self.k, dxfattribs={"layer": layer, "style": "ELS", "rotation": rot})
        t.set_placement((x, y), align=align)

    def dim(self, a, b, off, txt=None):
        """Dimension line offset to the left of a->b."""
        L = math.dist(a, b)
        if L < 0.05: return
        n = (-(b[1] - a[1]) / L * off, (b[0] - a[0]) / L * off)
        p, q = (a[0] + n[0], a[1] + n[1]), (b[0] + n[0], b[1] + n[1])
        self.poly([p, q], "ELS-DIM")
        for u, v in ((a, p), (b, q)): self.poly([u, v], "ELS-DIM")
        d = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        for r in (p, q):
            t = self.k * 1.2
            self.poly([(r[0] - (d[0] - d[1]) * t, r[1] - (d[1] + d[0]) * t), (r[0] + (d[0] - d[1]) * t, r[1] + (d[1] + d[0]) * t)], "ELS-DIM")
        ang = math.degrees(math.atan2(d[1], d[0]))
        flip = ang > 90.1 or ang <= -89.9
        if flip: ang += 180
        g = self.k * 2 * (1 if off >= 0 else -1)
        self.text((p[0] + q[0]) / 2 - d[1] * g, (p[1] + q[1]) / 2 + d[0] * g, txt or f"{L * 1000:.0f}", 2.2, rot=ang)

    def level(self, x, y, s, right=True):
        t = self.k
        self.poly([(x, y), (x - 1.5 * t, y + 2.2 * t), (x + 1.5 * t, y + 2.2 * t)], "ELS-DIM", True)
        self.text(x + (2.5 if right else -2.5) * t, y + 1.9 * t, s, 2.2, TA.MIDDLE_LEFT if right else TA.MIDDLE_RIGHT)


def strut_layout(o):
    """Cross struts and corner diagonals in plan: list of (kind, a, b)."""
    ring = o.get("line") or o["ring"]
    wd = o["wall"]["section"]["depth"]
    face = ring.buffer(-wd / 2 - 0.3, join_style=2)
    org, u, v, L, B = calc._rect(face)
    s = o["wall"]["supports"][0]["spacing"]
    P = lambda a, b: (org[0] + u[0] * a + v[0] * b, org[1] + u[1] * a + v[1] * b)
    out = []
    rect = ring.area / ring.minimum_rotated_rectangle.area >= 0.97
    n = calc.diagonals(B, s) if rect else 0
    a = B / (2 * n + 1)
    for i in range(1, n + 1):
        e = i * a
        out += [("D", P(e, 0), P(0, e)), ("D", P(L - e, 0), P(L, e)), ("D", P(e, B), P(0, B - e)), ("D", P(L - e, B), P(L, B - e))]
    x0, x1 = n * a, L - n * a
    m = max(1, math.ceil((x1 - x0) / s - 1e-6))
    for i in range(1, m):
        x = x0 + (x1 - x0) * i / m
        seg = LineString([P(x, -50), P(x, B + 50)]).intersection(face)
        for g in getattr(seg, "geoms", [seg]):
            if g.length > 0.5: out.append(("S", g.coords[0], g.coords[-1]))
    return out, face


def wall_marks(M, ring, wall):
    """Pile symbols along the wall line."""
    sec = wall["section"]
    c = list(ring.exterior.coords)
    if wall["kind"] == "diaphragm":                # panels of about 5 m
        h = sec["depth"] / 2
        M.shape(ring.buffer(h, join_style=2), "ELS-WALL", lineweight=35); M.shape(ring.buffer(-h, join_style=2), "ELS-WALL", lineweight=35)
        for a, b in zip(c[:-1], c[1:]):
            L = math.dist(a, b); n = max(1, round(L / 5)); ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            for i in range(1, n):
                x, y = a[0] + ux * L * i / n, a[1] + uy * L * i / n
                M.poly([(x - uy * h, y + ux * h), (x + uy * h, y - ux * h)], "ELS-WALL", lineweight=18)
        return
    if wall["kind"] in ("soldier", "planking"):    # H sections, or channels with the web along the wall
        h, b2 = sec["depth"] / 2, .15 if wall["kind"] == "soldier" else .5 * float(sec["name"].split()[1].split("x")[0]) / 1000
        step = sec["spacing"] or 2 * b2
        for a, b in zip(c[:-1], c[1:]):
            L = math.dist(a, b); n = max(1, round(L / step)); ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            P = lambda t, d: (a[0] + ux * t - uy * d, a[1] + uy * t + ux * d)
            for i in range(n):
                t = L * (i + .5) / n
                if wall["kind"] == "soldier":
                    for d in (-h, h): M.poly([P(t - b2, d), P(t + b2, d)], "ELS-WALL", lineweight=25)
                    M.poly([P(t, -h), P(t, h)], "ELS-WALL", lineweight=18)
                else: M.poly([P(t - b2 * .9, h), P(t - b2 * .9, -h), P(t + b2 * .9, -h), P(t + b2 * .9, h)], "ELS-WALL", lineweight=25)
        if wall["kind"] == "soldier": M.shape(ring, "ELS-WALL", lineweight=18)
        return
    if wall["kind"] in ("pipe", "bored"):
        r = sec["depth"] / 2
        n = max(8, round(ring.exterior.length / sec["spacing"]))
        for i in range(n):
            p = ring.exterior.interpolate(i / n, normalized=True)
            M.m.add_circle((p.x, p.y), r, {"layer": "ELS-WALL", "lineweight": 18})
        M.shape(ring.buffer(-r, join_style=2), "ELS-WALL", lineweight=18)
        return
    d, w = sec["depth"] / 2, 0.5
    for a, b in zip(c[:-1], c[1:]):
        L = math.dist(a, b)
        n = max(1, round(L / (2 * w)))
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        pts, st = [], L / n
        for i in range(n):
            for f, sg in ((0, 1), (.4, 1), (.5, -1), (.9, -1)):
                t = (i + f) * st
                pts.append((a[0] + ux * t - uy * d * sg, a[1] + uy * t + ux * d * sg))
        pts.append(b)
        M.poly(pts, "ELS-WALL", lineweight=35)


def base_plan(M, site, crop):
    from shapely.geometry import box
    fr = box(*crop)
    for a in site.land:
        g = a["poly"].intersection(fr)
        M.shape(g, "ELS-LAND")
        if g.area > 1:
            g2 = g.difference(site.boundary.buffer(1))
            q = max(getattr(g2, "geoms", [g2]), key=lambda q: q.area)
            b = q.bounds
            lean = b[3] - b[1] > 1.5 * (b[2] - b[0])
            c = Point((b[0] + b[2]) / 2, b[1] + .24 * (b[3] - b[1])) if lean else Point(b[0] + .24 * (b[2] - b[0]), (b[1] + b[3]) / 2)
            if not q.contains(c): c = q.representative_point()
            M.text(c.x, c.y, a["name"], 3, rot=90 if lean else 0)
    for n in site.neigh:
        g = n["poly"].intersection(fr)
        M.shape(g, "ELS-NEIGHBOUR")
        M.hatch(g, "ELS-NEIGHBOUR", "ANSI31", 6)
        if g.area > 1:
            c = g.representative_point()
            M.text(c.x, c.y, n["name"], 3)
    for u in site.util:
        g = u["line"].intersection(fr)
        M.shape(g, "ELS-UTILITY")
        if not g.is_empty:
            p = g.interpolate(0.12, normalized=True)
            M.text(p.x, p.y + 2.5 * M.k, u["name"], 2.2)
    M.shape(site.boundary, "ELS-BOUNDARY")
    x0, y0, x1, y1 = site.boundary.bounds
    M.text(x0 + 2 * M.k, y1 + 2.5 * M.k, "SITE BOUNDARY", 2.4, TA.BOTTOM_LEFT)
    for c in site.d["pile_caps"]:
        p = calc._poly(c["polygon"], "cap")
        M.shape(p, "ELS-CAP")
        q = p.representative_point()
        M.text(q.x, q.y + 3 * M.k, "PILE CAP " + c.get("name", ""), 3)
    for b in site.d.get("boreholes", []):
        r = 1.6 * M.k
        M.m.add_circle((b["x"], b["y"]), r, {"layer": "ELS-GI"})
        M.poly([(b["x"] - 2 * r, b["y"]), (b["x"] + 2 * r, b["y"])], "ELS-GI")
        M.poly([(b["x"], b["y"] - 2 * r), (b["x"], b["y"] + 2 * r)], "ELS-GI")
        M.text(b["x"] + 2.4 * r, b["y"] + 1.6 * r, b["name"], 2.2, TA.LEFT)


def hachure(M, inner, outer):
    """Slope ticks square to the crest, stopping at the corner lines."""
    c = list(outer.exterior.coords)
    run = inner.distance(outer.exterior)
    for a, b in zip(c[:-1], c[1:]):
        L = math.dist(a, b)
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        v = (-u[1], u[0]) if outer.exterior.is_ccw else (u[1], -u[0])
        n = max(3, int(L / (4 * M.k)))
        for i in range(1, n):
            t = L * i / n
            e = min(run * (.55 if i % 2 else .25), min(t, L - t) * .95)
            p = (a[0] + u[0] * t, a[1] + u[1] * t)
            M.poly([p, (p[0] + v[0] * e, p[1] + v[1] * e)], "ELS-CUT", lineweight=13)
    for p in c[:-1]:
        q = min(inner.exterior.coords, key=lambda z: math.dist(z, p))
        M.poly([p, q], "ELS-CUT", lineweight=13)


def section_axes(site):
    c = site.cap.centroid
    _, u, v, _, _ = calc._rect(site.cap)
    fix = lambda d: d if d[0] > 0.01 or (abs(d[0]) <= .01 and d[1] > 0) else (-d[0], -d[1])
    return (c.x, c.y), {"A": fix(v), "B": fix(u)}


def option_plan(M, site, o, crop):
    base_plan(M, site, crop)
    k = M.k
    if o["type"] in ("cut", "hybrid"):
        toe = o["toe_line"] if o["type"] == "cut" else o["bench"]
        if o["type"] == "cut":
            for a in o["land"]:
                M.hatch(a["poly"], "ELS-OUTSIDE", "ANSI31", 5, 1)
        M.shape(toe, "ELS-CUT")
        M.shape(o["ring"], "ELS-CUT")
        hachure(M, toe, o["ring"])
        x0, y0, x1, y1 = o["ring"].bounds
        M.text(x0, y0 - 4 * k, f"CREST OF {o['slope']['angle']}%%d TEMPORARY CUT", 2.6, TA.MIDDLE_LEFT)
    if "wall" in o:
        w = o["wall"]
        line = o.get("line") or o["ring"]
        wall_marks(M, line, w)
        if o["type"] == "raking": raking_plan(M, site, o)
        elif w["supports"] and not w["tied"]:
            lay, face = strut_layout(o)
            M.shape(face.buffer(.3, join_style=2), "ELS-WALING")
            M.shape(face, "ELS-WALING")
            for kind, a, b in lay:
                M.poly([a, b], "ELS-STRUT", lineweight=50 if kind == "S" else 40)
            le = w["supports"][0]["le"]
            for kind, a, b in lay:
                n = round(math.dist(a, b) / le) if kind == "S" else 1
                for i in range(1, n):
                    x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
                    M.poly([(x - .15, y - .15), (x + .15, y - .15), (x + .15, y + .15), (x - .15, y + .15)], "ELS-STRUT", True)
        if w["tied"]:
            M.shape(o["anchor_zone"], "ELS-TIEBACK")
            c = list(line.exterior.coords)
            for side, a, b in zip(o["side_walls"], c[:-1], c[1:]):
                for r in ([max(side["wall"]["supports"], key=lambda r: r["reach"])] if side and side["wall"]["supports"] else []):
                    L = math.dist(a, b)
                    n = max(1, int(L / r["spacing"]))
                    ny = ((b[1] - a[1]) / L, -(b[0] - a[0]) / L)
                    if line.contains(Point(a[0] + (b[0] - a[0]) / 2 + ny[0] * .1, a[1] + (b[1] - a[1]) / 2 + ny[1] * .1)): ny = (-ny[0], -ny[1])
                    for i in range(n):
                        t = (i + .5) / n
                        p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                        M.poly([p, (p[0] + ny[0] * r["reach"], p[1] + ny[1] * r["reach"])], "ELS-TIEBACK")
        x0, y0, x1, y1 = line.bounds
        by = site.boundary.bounds[3]
        y1 = y1 + 5 * k if abs(by + 2.5 * k - y1 - 4 * k) > 5 * k else by + 9 * k      # clear of the boundary label
        if line.exterior.distance(site.boundary.exterior) < 1.2 and o["type"] == "raking": y1 = y0 - 10 * k
        M.text(x0, y1, f"PROPOSED {calc.walls.NAMES[w['kind']].upper()} WALL (TOE {w['toe']:+.1f} mPD)", 2.6, TA.MIDDLE_LEFT)
    # section marks
    (cx, cy), ax = section_axes(site)
    b = o["ring"].bounds
    R = max(b[2] - b[0], b[3] - b[1]) / 2 + 6 * k
    for name, d in ax.items():
        half = _half(site, o, name)
        off = 5 * k      # keep the mark clear of the centre strut
        for sg in (-1, 1):
            e = (half[0] if sg < 0 else half[1]) * sg + sg * 5 * k
            x, y = cx + d[0] * e - d[1] * off, cy + d[1] * e + d[0] * off
            M.poly([(x, y), (x + d[0] * sg * 6 * k, y + d[1] * sg * 6 * k)], "ELS-DIM", lineweight=50)
            M.text(x + d[0] * sg * 9 * k, y + d[1] * sg * 9 * k, name, 4)
    M.text(cx, cy - 4 * k, f"FORMATION {site.fl:+.2f} mPD", 2.4)


def raking_plan(M, site, o):
    """Berm extent, first stage cap, raking struts RS and corner struts CS."""
    g, k, x = o["geom"], M.k, o["rk"]
    M.shape(g["face"], "ELS-WALING")
    M.shape(g["face"].buffer(-.3, join_style=2), "ELS-WALING")
    M.shape(g["crest"], "ELS-CUT"); M.shape(g["toe"], "ELS-CUT")
    hachure(M, g["toe"], g["crest"])
    M.hatch(g["core"], "ELS-CAP", "ANSI31", 8)
    M.shape(g["core"], "ELS-CAP", lineweight=50)
    for _, a, b in g["rk"]: M.poly([a, b], "ELS-STRUT", lineweight=50)
    for q in g["cs"]: M.poly([q["a"], q["b"]], "ELS-STRUT", lineweight=40)
    x0, y0, x1, y1 = g["toe"].bounds
    M.text(x0 + (x1 - x0) * .27, y0 - 3 * k, f"TOE OF {x['berm_angle']}%%d BERM", 2.2)
    M.text(x0 + (x1 - x0) * .27, y1 + 3 * k, "FIRST STAGE PILE CAP (HATCHED)", 2.2)
    a, b = g["rk"][0][1:]
    M.dim((g["face"].bounds[0], y0 + (y1 - y0) * .2), (x0, y0 + (y1 - y0) * .2), 0.001, f"BERM {x['berm_run']:.1f} m")


def _cross(g, c, d):
    """Offsets (min, max) where the section line meets a polygon, or None."""
    l = LineString([(c[0] - d[0] * 500, c[1] - d[1] * 500), (c[0] + d[0] * 500, c[1] + d[1] * 500)]).intersection(g)
    if l.is_empty: return None
    t = [(x - c[0]) * d[0] + (y - c[1]) * d[1] for q in getattr(l, "geoms", [l]) for x, y in q.coords]
    return min(t), max(t)


def _half(site, o, name):
    c, ax = section_axes(site)
    r = _cross(o["ring"], c, ax[name])
    return abs(r[0]), abs(r[1])


def section(M, site, o, name, ox, oy, stage=None, span=None):
    """Draw section `name` with x = ox + offset, y = oy + level. Returns (xmin, xmax, ymin, ymax)."""
    c, ax = section_axes(site)
    d, k = ax[name], M.k
    cut = lambda g: _cross(g, c, d)
    T = lambda pts: [(ox + x, oy + y) for x, y in pts]
    ring, bd = cut(o["ring"]), cut(site.boundary)
    pad = 6
    x0, x1 = span or (min(ring[0], bd[0]) - pad, max(ring[1], bd[1]) + pad)
    w = o.get("wall")
    toe = w["toe"] if w else site.fl - 4
    y0, y1 = toe - 3, site.egl + 5
    full = stage is None
    dig = site.fl if full else stage["dig"]
    # soil
    for i, s in enumerate(site.strata):
        t, b = min(s["top"], site.egl), site.strata[i + 1]["top"] if i + 1 < len(site.strata) else y0
        if t <= y0: continue
        if s["top"] < site.egl: M.poly(T([(x0, s["top"]), (x1, s["top"])]), "ELS-SOIL")
        ym = (t + max(b, y0)) / 2
        if abs(ym - site.gwl) < 2.5 * k: ym = site.gwl - 3 * k
        M.text(ox + x1 - .5, oy + ym, s["name"], 2.6, TA.MIDDLE_RIGHT)
    if site.rock is not None and site.rock > y0:
        M.poly(T([(x0, site.rock), (x1, site.rock)]), "ELS-SOIL", lineweight=35)
        M.text(ox + x1 - .5, oy + site.rock - 2 * k, "ROCKHEAD", 2.6, TA.MIDDLE_RIGHT)
    # ground and excavation profile
    if o["type"] == "cut":
        tn = math.tan(math.radians(o["slope"]["angle"]))
        a, b = cut(o["toe_line"])
        def face(sg, xt):
            pts, y, x = [(xt, site.fl)], site.fl, xt
            while y < site.egl - 1e-6:
                h = min(7.5, site.egl - y)
                y, x = y + h, x + sg * h / tn
                pts.append((x, y))
                if y < site.egl - 1e-6:
                    x += sg * 1.5
                    pts.append((x, y))
            return pts
        L, R = face(-1, a), face(1, b)
        M.poly(T([(x0, site.egl), L[-1]]), "ELS-GROUND"); M.poly(T([R[-1], (x1, site.egl)]), "ELS-GROUND")
        if full or dig <= site.fl + 1e-6:
            M.poly(T(L[::-1] + R), "ELS-CUT")
        else:
            xl = a - (dig - site.fl) / tn
            xr = b + (dig - site.fl) / tn
            M.poly(T([L[-1], (xl, dig), (xr, dig), R[-1]]), "ELS-CUT")
        if dig < site.egl - .1: M.text(ox + (b + R[-1][0]) / 2 + 9 * k, oy + (site.fl + site.egl) / 2 - 3 * k, f"MAX. {o['slope']['angle']}%%d", 2.8)
        inner = (a, b)
    else:
        line = o.get("line") or o["ring"]
        lc = cut(line)
        dp = w["section"]["depth"] / 2
        top = w["top"]
        near = lambda x: min((q for q in o["side_walls"] if q), key=lambda q: Point(c[0] + d[0] * x, c[1] + d[1] * x).distance(LineString(list(line.exterior.coords)[q["side"] - 1:q["side"] + 1]))) if o.get("side_walls") else None
        ends = []                                       # (wall, ground level, top of wall) on the left and right
        for x, sg in zip(lc, (-1, 1)):
            q = near(x)
            gl = q["level"] if q else min(site.level_at(c[0] + d[0] * (x + sg), c[1] + d[1] * (x + sg)), top) if o["type"] != "hybrid" else top
            wl = q["wall"] if q else w
            ends.append((wl, gl, gl if w["tied"] or not w["struts"] else max(gl, w["struts"][0] + .5)))
        if o["type"] == "hybrid":
            tn = math.tan(math.radians(o["slope"]["angle"]))
            bc = cut(o["bench"])
            cr = (bc[0] - o["h1"] / tn, bc[1] + o["h1"] / tn)
            M.poly(T([(x0, site.egl), (cr[0], site.egl)]), "ELS-GROUND"); M.poly(T([(cr[1], site.egl), (x1, site.egl)]), "ELS-GROUND")
            if full or stage.get("n", 1) > 0:
                M.poly(T([(cr[0], site.egl), (bc[0], top), (lc[0] - dp, top)]), "ELS-CUT")
                M.poly(T([(cr[1], site.egl), (bc[1], top), (lc[1] + dp, top)]), "ELS-CUT")
                M.text(ox + cr[1] + 7 * k, oy + (site.egl + top) / 2, f"MAX. {o['slope']['angle']}%%d", 2.6)
        else:
            M.poly(T([(x0, ends[0][1]), (lc[0] - dp, ends[0][1])]), "ELS-GROUND"); M.poly(T([(lc[1] + dp, ends[1][1]), (x1, ends[1][1])]), "ELS-GROUND")
            if abs(ends[0][1] - ends[1][1]) > .05: M.level(ox + x1 - 2 * k, oy + ends[1][1], f"EGL {ends[1][1]:+.2f}", False)
        for x, (wl, gl, tp) in zip(lc, ends):
            q = T([(x - dp, wl["toe"]), (x + dp, wl["toe"]), (x + dp, tp + .3), (x - dp, tp + .3)])
            M.poly(q, "ELS-WALL", True)
            from shapely.geometry import Polygon
            M.hatch(Polygon(q), "ELS-WALL", solid=True, color=9)
        inner = (lc[0] + dp, lc[1] - dp)
        berm = o["type"] == "raking" and (full or stage.get("berm"))
        if berm and not full:
            g, rk = o["geom"], o["rk"]
            cr_, t_ = cut(g["crest"]), cut(g["toe"])
            zb = max(rk["berm_crest"], dig)
            f = (zb - dig) / max(rk["berm_crest"] - site.fl, .01)
            M.poly(T([(inner[0], zb), (cr_[0], zb), (cr_[0] + (t_[0] - cr_[0]) * f, dig), (cr_[1] + (t_[1] - cr_[1]) * f, dig), (cr_[1], zb), (inner[1], zb)]), "ELS-CUT")
        else: M.poly(T([(inner[0], dig), (inner[1], dig)]), "ELS-CUT")
        if berm and full:
            g, rk = o["geom"], o["rk"]
            cr_, t_ = cut(g["crest"]), cut(g["toe"])
            for a_, b_, e_ in ((inner[0], cr_[0], t_[0]), (inner[1], cr_[1], t_[1])):
                M.poly(T([(a_, rk["berm_crest"]), (b_, rk["berm_crest"]), (e_, site.fl)]), "ELS-CUT", linetype="DASHED")
            co = cut(g["core"])
            for x in co: M.poly(T([(x, site.fl + .075), (x, site.fl + site.cap_t)]), "ELS-CAP", linetype="DASHED")
            M.text(ox + (co[0] + co[1]) / 2, oy + site.fl + site.cap_t + 1.8 * k, "CAST FIRST", 2)
            M.text(ox + t_[1] - 1, oy + site.fl - 2.5 * k, f"{rk['berm_angle']}%%d BERM, REMOVED IN BAYS AFTER STRUTTING", 2, TA.MIDDLE_RIGHT)
        ns = len(w["struts"]) if full else stage["struts"]
        for i, z in enumerate(w["struts"][:ns]):
            sp = w["supports"][i]
            if w["tied"]: break
            for x, sg in ((inner[0], 1), (inner[1], -1)):
                M.poly(T([(x, z - .2), (x + sg * .3, z - .2), (x + sg * .3, z + .2), (x, z + .2)]), "ELS-WALING", True)
            if o["type"] == "raking":
                zr, co = o["rk"]["base"], cut(o["geom"]["core"])
                for x, e in ((inner[0] + .3, co[0]), (inner[1] - .3, co[1])):
                    for dz in (-.15, .15): M.poly(T([(x, z + dz), (e, zr + dz)]), "ELS-STRUT")
                M.text(ox + inner[0] + 1.2, oy + z + 2.5 * k, f"RS {z:+.2f} mPD, {o['rk']['beta']:.0f}%%d MAX.", 2.2, TA.MIDDLE_LEFT)
            else:
                if name == "A":
                    for dz in (-.12, .12):
                        M.poly(T([(inner[0] + .3, z + dz), (inner[1] - .3, z + dz)]), "ELS-STRUT")
                else:                              # struts seen end-on
                    sl = LineString([(c[0] - d[0] * 500, c[1] - d[1] * 500), (c[0] + d[0] * 500, c[1] + d[1] * 500)])
                    for _, p, q in strut_layout(o)[0]:
                        h = LineString([p, q]).intersection(sl)
                        if h.geom_type == "Point":
                            t = (h.x - c[0]) * d[0] + (h.y - c[1]) * d[1]
                            for z1, z2 in ((-.15, -.15), (.15, .15)):
                                M.poly(T([(t - .15, z + z1), (t + .15, z + z2)]), "ELS-STRUT", lineweight=50)
                            M.poly(T([(t, z - .15), (t, z + .15)]), "ELS-STRUT", lineweight=35)
                n = round((inner[1] - inner[0]) / sp["le"]) if name == "A" else 1
                if i == ns - 1:
                    for j in range(1, n):
                        x = inner[0] + (inner[1] - inner[0]) * j / n
                        for dx in (-.15, .15): M.poly(T([(x + dx, w["struts"][0]), (x + dx, site.fl - 4)]), "ELS-STRUT", lineweight=13)
                M.text(ox + inner[0] + 3 * k + .3, oy + z + .12 + 2 * k, f"S{i + 1}  {z:+.2f} mPD", 2.2, TA.MIDDLE_LEFT)
    if w and w["tied"]:
        a = math.radians(site.p["tieback_angle"])
        for x, xi, sg, (wl, _, _) in ((lc[0], inner[0], -1, ends[0]), (lc[1], inner[1], 1, ends[1])):
            for i, z in enumerate(wl["struts"][:len(wl["struts"]) if full else stage["struts"]]):
                sp = wl["supports"][i]
                M.poly(T([(xi, z - .2), (xi - sg * .3, z - .2), (xi - sg * .3, z + .2), (xi, z + .2)]), "ELS-WALING", True)
                e = (x + sg * sp["free"] * math.cos(a), z - sp["free"] * math.sin(a))
                f = (e[0] + sg * sp["fixed"] * math.cos(a), e[1] - sp["fixed"] * math.sin(a))
                M.poly(T([(x, z), e]), "ELS-TIEBACK")
                M.poly(T([e, f]), "ELS-TIEBACK", linetype="CONTINUOUS", lineweight=70)
                if full: M.text(ox + xi - sg * .5, oy + z - 3 * k, f"TIE-BACK T{i + 1} {z:+.2f}", 2.2, TA.MIDDLE_LEFT if sg < 0 else TA.MIDDLE_RIGHT)
    if o["type"] == "raking" and not full and stage.get("core") and site.cap_t:
        co = cut(o["geom"]["core"])
        M.poly(T([(co[0], site.fl + .075), (co[1], site.fl + .075), (co[1], site.fl + site.cap_t), (co[0], site.fl + site.cap_t)]), "ELS-CAP", True)
        M.text(ox + (co[0] + co[1]) / 2, oy + site.fl + site.cap_t / 2, "CAP, 1ST STAGE", 2.2)
    # cap, boundary, water, neighbours
    if full or stage.get("cap"):
        cp = cut(site.cap)
        if cp and site.cap_t:
            M.poly(T([(cp[0], site.fl + .075), (cp[1], site.fl + .075), (cp[1], site.fl + site.cap_t), (cp[0], site.fl + site.cap_t)]), "ELS-CAP", True)
            M.text(ox + (cp[0] + cp[1]) / 2, oy + site.fl + site.cap_t / 2, "PILE CAP", 2.6)
    for x, sg in ((bd[0], -1), (bd[1], 1)):
        M.poly(T([(x, y0 + 1), (x, y1 - 1)]), "ELS-BOUNDARY")
        M.text(ox + x, oy + y1 - .4, "B.L.", 2.6)
    if o["type"] == "cut":
        gl, gr = a - (site.gwl - site.fl) / tn, b + (site.gwl - site.fl) / tn
        if site.gwl < min(dig, site.egl) or dig > site.egl - .1: gl = gr = 0
    else:
        gl, gr = lc[0] - dp, lc[1] + dp
        if site.gwl < dig: gl = gr = 0
    if gl < x0 + 1 or gr > x1 - 1 or site.gwl < site.fl: gl = gr = 0
    for xa, xb in ((x0, gl), (gr, x1)):
        M.poly(T([(xa, site.gwl), (xb, site.gwl)]), "ELS-WATER")
    M.level(ox + x0 + 2 * k, oy + site.gwl, f"DESIGN GWL {site.gwl:+.2f}")
    gl0 = ends[0][1] if w and o["type"] != "hybrid" else site.egl
    M.level(ox + x0 + 2 * k, oy + gl0, f"EGL {gl0:+.2f}")
    if dig < (w["top"] if w else site.egl) - .05:
        M.level(ox + inner[0] + (inner[1] - inner[0]) * .72, oy + dig, f"{dig:+.2f}")
    if w:
        for x, (wl, _, _) in zip(lc, ends): M.text(ox + x, oy + wl["toe"] - 2.5 * k, f"TOE {wl['toe']:+.1f} mPD", 2.2)
        if full: e = (48 if w["tied"] else 5) * k; M.dim((ox + inner[1] - e, oy + site.fl), (ox + inner[1] - e, oy + ends[1][1]), 0.001, f"H = {ends[1][1] - site.fl:.2f} m")
    if full:
        for n in site.neigh:
            r = cut(n["poly"])
            if r and r[1] > x0 and r[0] < x1:
                a, b = max(r[0], x0), min(r[1], x1)
                f = n.get("foundation_level", site.egl - 1)
                M.poly(T([(a, y1 - .8), (a, f), (b, f), (b, y1 - .8)]), "ELS-NEIGHBOUR")
                M.text(ox + (a + b) / 2, oy + site.egl + 1.8, n["name"], 2.2)
        for u in site.util:
            l = LineString([(c[0] - d[0] * 500, c[1] - d[1] * 500), (c[0] + d[0] * 500, c[1] + d[1] * 500)]).intersection(u["line"])
            if l.geom_type == "Point":
                t = (l.x - c[0]) * d[0] + (l.y - c[1]) * d[1]
                if x0 < t < x1:
                    M.m.add_circle((ox + t, oy + u.get("level", site.egl - 1)), max(u.get("diameter_mm", 150) / 2000, .8 * k), {"layer": "ELS-UTILITY", "linetype": "CONTINUOUS", "lineweight": 35})
                    M.text(ox + t, oy + u.get("level", site.egl - 1) - 3 * k, u["name"], 2)
        for b in site.d.get("boreholes", []):
            t = (b["x"] - c[0]) * d[0] + (b["y"] - c[1]) * d[1]
            off = abs(-(b["x"] - c[0]) * d[1] + (b["y"] - c[1]) * d[0])
            if x0 < t < x1:
                M.poly(T([(t, site.egl), (t, y0 + .5)]), "ELS-GI")
                M.text(ox + t, oy + site.egl + 5.5 * k, f"{b['name']} (OFFSET {off:.1f} m)", 2)
                for lv, nv in b.get("N", []):
                    sg = -1 if t < (inner[0] + inner[1]) / 2 else 1
                    if lv > y0 + .5: M.text(ox + t + sg * 1.5 * k, oy + lv, f"N={nv}", 2, TA.MIDDLE_LEFT if sg > 0 else TA.MIDDLE_RIGHT)
    return x0, x1, y0, y1


def monitoring(site, o):
    """Instrument positions: [(code, name, x, y)]."""
    out, ring, He = [], o["ring"], site.H
    def add(code, pts):
        for p in pts: out.append((code, f"{code}{sum(q[0] == code for q in out) + 1}", p[0], p[1]))
    g = ring.buffer(1.5, join_style=2).exterior
    n = max(6, math.ceil(g.length / 12))
    add("GS", [g.interpolate((i + .5) / n, normalized=True).coords[0] for i in range(n)])
    c = list(ring.exterior.coords)
    k = 3.0
    for a, b in list(zip(c[:-1], c[1:]))[:4]:
        L = math.dist(a, b)
        nx, ny = (b[1] - a[1]) / L, -(b[0] - a[0]) / L
        m = ((a[0] * .6 + b[0] * .4), (a[1] * .6 + b[1] * .4))
        if ring.contains(Point(m[0] + nx * .1, m[1] + ny * .1)): nx, ny = -nx, -ny
        add("SP", [(m[0] + nx * k, m[1] + ny * k)])
    if "wall" in o:
        l = o.get("line") or o["ring"]
        add("IN", [l.exterior.interpolate(f, normalized=True).coords[0] for f in (.12, .62)])
    for q in site.neigh:
        if q["poly"].distance(ring) < max(3 * He, 20):
            p = [x for x in q["poly"].exterior.coords[:-1]]
            p = sorted(p, key=lambda t: Point(t).distance(ring))[:2]
            add("BT", p)
            add("BS", [((p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2)])
            if "wall" in o: add("VB", [(p[0][0] * .75 + p[1][0] * .25, p[0][1] * .75 + p[1][1] * .25)])
    for u in site.util:
        z = u["line"].intersection(ring.buffer(2 * He))
        if not z.is_empty and z.length > 1:
            n = max(2, math.ceil(z.length / 12))
            add("US", [z.interpolate((i + .5) / n, normalized=True).coords[0] for i in range(n)])
    return out


def draw_monitor(M, pts):
    r = 1.7 * M.k
    for code, nm, x, y in pts:
        if code in ("SP", "IN"): M.m.add_circle((x, y), r, {"layer": "ELS-MONITOR"})
        elif code in ("GS", "US"): M.poly([(x - r, y - r), (x + r, y - r), (x, y + r)], "ELS-MONITOR", True)
        else: M.poly([(x - r, y - r), (x + r, y - r), (x + r, y + r), (x - r, y + r)], "ELS-MONITOR", True)
        M.text(x + 1.6 * r, y + 1.4 * r, nm, 2, TA.LEFT, layer="ELS-MONITOR")


# ------------------------------------------------------------- PDF
def to_pdf(doc, names, path):
    import pymupdf
    from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, pipeline
    from ezdxf.addons.drawing import pymupdf as backend
    # Arial is what the CAD user has; draw the PDF with the metric-compatible free font when it is here
    style = doc.styles.get("ELS")
    if fonts.font_manager.has_font("LiberationSans-Regular.ttf"): style.dxf.font = "LiberationSans-Regular.ttf"
    # ezdxf divides linetype patterns by the viewport scale after the view is already in paper units, which makes
    # dashes too fine. PSLTSCALE = 1 means full-size patterns on paper, as AutoCAD plots them.
    pipeline.RenderPipeline2d.get_vp_ltype_scale = lambda self: 1.0
    out = pymupdf.open()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE, color_policy=config.ColorPolicy.COLOR,
                               lineweight_scaling=1.0, min_lineweight=0.15, hatch_policy=config.HatchPolicy.NORMAL)
    for n in names:
        b = backend.PyMuPdfBackend()
        Frontend(RenderContext(doc), b, config=cfg).draw_layout(doc.layouts.get(n))
        page = layout.Page(W, H, layout.Units.mm, layout.Margins.all(0))
        data = b.get_pdf_bytes(page, settings=layout.Settings(fit_page=False, scale=1))
        one = pymupdf.open("pdf", data)
        # text is drawn as outlines, so lay invisible text over it to make the sheets searchable
        under = one[0].new_shape()                      # one commit for the sheet; a call per text is slow
        for t in doc.layouts.get(n).query("TEXT"):
            x, y, _ = t.get_placement()[1]
            under.insert_text((x * 72 / 25.4, (H - y) * 72 / 25.4), t.dxf.text, fontsize=t.dxf.height * 72 / 25.4 * 1.35, render_mode=3)
        under.commit()
        out.insert_pdf(one)
    style.dxf.font = "arial.ttf"
    out.save(path, deflate=True, garbage=3)
