"""ELS options for a whole site with many pile caps at different levels.

    python3 els_site.py site.json out_dir [--dwg]

The rule: from every pile cap outline the ground is cut back at the open-cut angle (30 degrees at most). Where that
slope would pass the site boundary, a pile wall is needed.

A  Wall next to the pile cap, retaining the full depth. No land outside the site.
B  Open cut carried outside the boundary on borrowed land. No wall.
C  Slope from the boundary down to the head of a shorter pile wall next to the pile cap.

Input as for els.py, with these changes: every pile cap has its own "formation_level", its polygon is the final
excavation outline (working space included), "ground_points" [[x, y, level], ...] replaces "ground_level", and strata
use "depth" (m below ground) instead of "top". "wall_types" sets the schedule, highest retained height last:
[{"type": "B", "max_height": 3.0, "layers": 0}, ...]. "reference_walls" [{"type", "line"}] are drawn for comparison.
"""
import json
import math
import os
import sys

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import nearest_points, triangulate, unary_union

import els_calc as calc
import els_draw as draw

TYPES = [dict(type="B", max_height=3.0, layers=0), dict(type="A", max_height=4.5, layers=1), dict(type="C", max_height=6.0, layers=2)]
COLOUR = {0: 6, 1: 5, 2: 30}
STEP = 0.5
KEYS = set("project address date revision revision_note drawing_prefix site_boundary pile_caps ground_points strata groundwater_depth surcharge wall_types "
           "adjoining_land reference_walls parameters".split())
PARAMS = dict(max_cut_angle=30.0, min_wall_height=0.5, strut_spacing=8.0, waling_span=3.0, strut_length=10.0, consequence_category=1)


class SitePlan:
    def __init__(self, d):
        odd = sorted(set(d) - KEYS) + sorted(set(d.get("parameters", {})) - set(PARAMS))
        if odd: raise ValueError("Input names not recognised: " + ", ".join(odd))
        for k in ("site_boundary", "pile_caps", "ground_points"):
            if not d.get(k): raise ValueError("Missing input: " + k)
        self.d, self.p = d, {**PARAMS, **d.get("parameters", {})}
        self.b = calc._poly(d["site_boundary"], "site_boundary")
        self.caps = [dict(name=c["name"], fl=float(c["formation_level"]), poly=calc._poly(c["polygon"], c["name"]), t=c.get("thickness", 1.5)) for c in d["pile_caps"]]
        self.g = np.array(d["ground_points"], float)
        self.tri = [np.array(t.exterior.coords)[:3] for t in triangulate(MultiPoint(self.g[:, :2]))] if len(self.g) > 2 else []
        self.types = sorted(d.get("wall_types", TYPES), key=lambda t: t["max_height"])
        self.land = [dict(a, poly=calc._poly(a["polygon"], a["name"])) for a in d.get("adjoining_land", [])]
        self.a = min(self.p["max_cut_angle"], 30.0)
        self.t = math.tan(math.radians(self.a))

    def ground(self, x, y):
        """Ground level: linear between spot levels, distance-weighted outside them."""
        x, y = np.atleast_1d(x).astype(float), np.atleast_1d(y).astype(float)
        d = np.hypot(x[:, None] - self.g[:, 0], y[:, None] - self.g[:, 1])
        w = 1 / (d ** 3 + 1e-6)
        z = (w * self.g[:, 2]).sum(1) / w.sum(1)
        lv = {(a, b): c for a, b, c in self.g}
        for t in self.tri:
            m = np.linalg.inv(np.c_[t, np.ones(3)].T)
            bc = m @ np.vstack([x, y, np.ones_like(x)])
            i = (bc >= -1e-9).all(0)
            z[i] = np.array([lv[tuple(q)] for q in t]) @ bc[:, i]
        return z

    def surface(self, x, y):
        """Lowest excavated level reached by the slopes from all caps, and the cap that gives it."""
        P = shapely.points(x, y)
        s = np.array([c["fl"] + shapely.distance(P, c["poly"]) * c.get("tan", self.t) for c in self.caps])
        return s.min(0), s.argmin(0)

    def kind(self, h):
        return next((t for t in self.types if h <= t["max_height"] + 0.05), None)


def _runs(line, h, site, gap=3.0):
    """Split a sampled line into wall lengths of one type. h: retained height at each sample, 0 where no wall."""
    n = len(h)
    pts = [line.interpolate(i * line.length / n) for i in range(n)]
    st = line.length / n
    on = h > 0
    k = int(gap / st)
    closed = line.is_ring
    idx = np.nonzero(on)[0]
    if not len(idx): return []
    # close short gaps
    for a, b in zip(idx, np.r_[idx[1:], idx[0] + n if closed else idx[-1]]):
        if 1 < b - a <= k:
            for j in range(a + 1, b):
                on[j % n] = True
                h[j % n] = max(h[a % n], h[b % n])
    win = max(1, int(1.5 / st))
    hm = np.array([max(h[(i + j) % n] if closed else h[min(max(i + j, 0), n - 1)] for j in range(-win, win + 1)) for i in range(n)])
    ty = [(site.kind(hm[i]) or site.types[-1])["type"] if on[i] else None for i in range(n)]
    start = next((i for i in range(n) if ty[i] != ty[i - 1]), 0) if closed else 0
    out, cur = [], None
    for q in range(n + (1 if closed and start else 0)):
        i = (start + q) % n
        if q == n: break
        if ty[i] is None: cur = None; continue
        if cur is None or cur["type"] != ty[i]:
            if cur is not None: cur["pts"].append(pts[i])
            cur = dict(type=ty[i], pts=[], h=0.0); out.append(cur)
        cur["pts"].append(pts[i]); cur["h"] = max(cur["h"], float(h[i]))
    # a length shorter than 4 m joins a stronger neighbour
    order = [t["type"] for t in site.types]
    i = 0
    while i < len(out):
        w = out[i]
        L = LineString([(p.x, p.y) for p in w["pts"]]).length if len(w["pts"]) > 1 else 0
        prev, nxt = i - 1 if i else (len(out) - 1 if closed else None), i + 1 if i + 1 < len(out) else (0 if closed else None)
        best = lambda j: order.index(out[j]["type"]) > order.index(w["type"])
        if L < 4 and prev not in (None, i) and out[prev]["pts"][-1].distance(w["pts"][0]) < 1.1 and best(prev): j, pts_j = prev, out[prev]["pts"] + w["pts"]
        elif L < 4 and nxt not in (None, i) and w["pts"][-1].distance(out[nxt]["pts"][0]) < 1.1 and best(nxt): j, pts_j = nxt, w["pts"] + out[nxt]["pts"]
        else: j = None
        if j is not None:
            out[j] = dict(type=out[j]["type"], pts=pts_j, h=max(out[j]["h"], w["h"]))
            out.pop(i); i = max(0, i - 1)
        else: i += 1
    res = []
    for w in out:
        if len(w["pts"]) < 2: continue
        l = LineString([(p.x, p.y) for p in w["pts"]]).simplify(0.1)
        if l.length >= 1.5: res.append(dict(type=w["type"], line=l, h=round(w["h"], 2)))
    return res


def _wall(site, t, pairs):
    """Envelope of preliminary wall designs; the slope above the wall head counts in full as surcharge."""
    gw = float(site.d.get("groundwater_depth", 99))
    sq = lambda a: [[-a, -a], [a, -a], [a, a], [-a, a]]
    des = []
    for h, up in pairs:
        # levels are measured from the ground above the slope, so the wall head is at -up
        s = calc.Site(dict(site_boundary=sq(60), pile_caps=[dict(name="C", polygon=sq(6))], ground_level=-up, formation_level=-up - h, groundwater_high=-gw,
                           surcharge=site.d.get("surcharge", 10) + up * site.d["strata"][0]["gamma"], cap_thickness=1.5,
                           strata=[dict({k: v for k, v in l.items() if k != "depth"}, top=-l["depth"]) for l in site.d["strata"]],
                           parameters=dict(strut_layers=t["layers"], gwl_rise=0, strut_spacing=site.p["waling_span"], wall_type="sheet", min_sheet="FSP IV")))
        s.gwl = min(-gw, -up)
        des.append(calc.wall_design(s, s.cap, s.egl, s.q))
    big = max(des, key=lambda w: w["util"])
    row = dict(embed=max(w["embed"] for w in des), section=big["section"]["name"], M=big["M"], util=big["util"])
    # lowest factor of each GEO 1/2023 limit state over the heights checked
    low = lambda k: min([w[k] for w in des if w[k] is not None], default=None)
    row["fos"] = dict(toe=low("fos_toe"), overall=low("fos_overall"), piping=low("piping"), heave=low("heave"), uplift=low("uplift"), short=low("fos_short"))
    row["ok"] = all(w["ok"] for w in des)
    sup = [x for w in des for x in w["supports"]]
    if sup:
        T = max(x["T"] for x in sup)
        N = calc.F_STRUCT * T * site.p["strut_spacing"]
        le = site.p["strut_length"] / 2
        st = next((x for x in calc.STRUT if x[1] * calc._pc(le * 100 / x[2], 345) / 10 * .85 >= N), None)
        row.update(T=T, N=round(N), strut=st[0] if st else "ABOVE LIST", waling=max(sup, key=lambda x: x["waling_kg"])["waling"])
    return row


def _sizes(site, walls):
    """Preliminary wall size for each type at the greatest retained height drawn, or None without strata."""
    out = []
    for t in site.types:
        ws = [w for w in walls if w["type"] == t["type"]]
        if not ws: continue
        H = max(w["h"] for w in ws)
        row = dict(type=t["type"], layers=t["layers"], h=H, length=sum(w["line"].length for w in ws), over=H > t["max_height"] + 0.05, limit=t["max_height"])
        if site.d.get("strata"):
            # height and the slope above it vary along the wall: keep the worst pair in each 0.5 m of height
            worst = {}
            for h, up in (q for w in ws for q in w["pairs"]):
                k = math.ceil(h * 2)
                worst[k] = (max(h, worst.get(k, (0, 0))[0]), max(up, worst.get(k, (0, 0))[1]))
            row.update(_wall(site, t, [v for v in worst.values() if v[0] <= H]))
        out.append(row)
    return out


def _region(mask, X, Y):
    """Outline of grid cells that are True."""
    r = STEP / 2
    strips = []
    for j in range(mask.shape[0]):
        i = np.nonzero(np.diff(np.r_[0, mask[j].astype(int), 0]))[0]
        strips += [box(X[a] - r, Y[j] - r, X[b - 1] + r, Y[j] + r) for a, b in zip(i[::2], i[1::2])]
    if not strips: return Polygon()
    return unary_union(strips).buffer(.6).buffer(-1.2).buffer(.6).simplify(.35)


def solve(site):
    x0, y0, x1, y1 = site.b.bounds
    X, Y = np.arange(x0 - 15, x1 + 15, STEP), np.arange(y0 - 15, y1 + 15, STEP)
    gx, gy = [a.ravel() for a in np.meshgrid(X, Y)]
    g = site.ground(gx, gy)
    s, own = site.surface(gx, gy)
    dep = np.maximum(g - s, 0)
    ins = shapely.contains_xy(site.b, gx, gy)
    crest = _region((dep > 0).reshape(len(Y), len(X)), X, Y)

    # height by which the slopes miss the ground level at the boundary
    ring = LineString(site.b.exterior.coords)
    n = int(ring.length / STEP)
    bp = [ring.interpolate(i * ring.length / n) for i in range(n)]
    bx, by = np.array([p.x for p in bp]), np.array([p.y for p in bp])
    res = site.ground(bx, by) - site.surface(bx, by)[0]
    low = np.where((res > 0.05) & (res <= site.p["min_wall_height"]), res, 0)

    # A: cap edges whose slope would pass the boundary before it reaches the ground
    A, C = [], []
    for i, c in enumerate(site.caps):
        e = c["poly"].exterior
        m = max(8, int(e.length / STEP))
        h, up = np.zeros(m), np.zeros(m)
        P = [e.interpolate(k * e.length / m) for k in range(m)]
        z = site.ground([p.x for p in P], [p.y for p in P])
        core = c["poly"].buffer(-0.05)
        for k, p in enumerate(P):
            H = z[k] - c["fl"]
            if H <= 0: continue
            q = nearest_points(p, site.b.exterior)[1]
            if p.distance(q) >= (H - site.p["min_wall_height"]) / site.t and p.distance(q) > .3: continue
            l = LineString([p, q])
            if l.crosses(core) or any(j != i and o["fl"] <= c["fl"] + .01 and l.length > .3 and l.intersects(o["poly"]) and not o["poly"].buffer(.2).contains(p) for j, o in enumerate(site.caps)): continue
            h[k], up[k] = H, max(0.0, min(H, p.distance(q) * site.t))
        A += [dict(w, cap=c["name"], pairs=[(w["h"], 0.0)]) for w in _runs(e, h.copy(), site)]
        rest = h - up
        rest[rest <= site.p["min_wall_height"]] = 0
        for w in _runs(e, rest, site):
            at = [(float(rest[k]), float(up[k])) for k, p in enumerate(P) if rest[k] > 0 and p.distance(w["line"]) < 1]
            C.append(dict(w, cap=c["name"], pairs=at))
    walls_a = unary_union([w["line"].buffer(.3) for w in A]) if A else Polygon()

    cell = STEP * STEP
    vC = (dep * ins).sum() * cell
    near = np.nonzero((dep > 0) & ins)[0]
    behind = np.zeros(len(gx), bool)
    if A:
        P = shapely.points(gx[near], gy[near])
        for i, c in enumerate(site.caps):
            sel = own[near] == i
            if not sel.any(): continue
            ln = shapely.shortest_line(P[sel], c["poly"])
            behind[near[sel]] = shapely.intersects(ln, walls_a) & (shapely.length(ln) > .31)
    out_dep = dep * ~ins
    out = _region((out_dep > 0).reshape(len(Y), len(X)), X, Y).difference(site.b)
    land, left = [], out
    for a in site.land:
        part = out.intersection(a["poly"])
        if part.area > .5:
            land.append(dict(name=a["name"], area=part.area, borrow=a.get("borrow", "unknown"), tenure=a.get("tenure", "unknown"), consent=calc.consent(a.get("tenure"))))
            left = left.difference(a["poly"])
    if left.area > .5: land.append(dict(name="Land not identified", area=left.area, borrow="unknown", tenure="unknown", consent=calc.consent(None)))
    fos = None
    if site.d.get("strata"):
        fos = []
        for H in sorted({round(min(max(w["h"] for w in A + C), 12), 1), round(float(dep.max()), 1)} if A + C else {round(float(dep.max()), 1)}):
            st = [dict({k: v for k, v in l.items() if k != "depth"}, top=-l["depth"]) for l in site.d["strata"]]
            sq = [[-40, -40], [40, -40], [40, 40], [-40, 40]]
            q = calc.Site(dict(site_boundary=sq, pile_caps=[dict(name="C", polygon=[[-5, -5], [5, -5], [5, 5], [-5, 5]])], ground_level=0, formation_level=-H,
                               groundwater_high=-min(float(site.d.get("groundwater_depth", 99)), 99), surcharge=site.d.get("surcharge", 10), strata=st,
                               parameters=dict(gwl_rise=0, max_cut_angle=site.a, consequence_category=site.p["consequence_category"])))
            q.gwl = -float(site.d.get("groundwater_depth", 99))
            fos.append((H, round(calc.bishop(q, site.a, H, -H), 2), calc.cut_angle(q, H, -H)["angle"]))
    refused = any(l["borrow"] == "no" for l in land)
    agreed = land and all(l["borrow"] == "agreed" for l in land)
    opts = [
        dict(key="A", title="Pile wall next to the pile cap, full depth retained", walls=A, sizes=_sizes(site, A), volume=((dep * ins)[~behind]).sum() * cell, outside=0.0, status="Feasible"),
        dict(key="B", title=f"Open cut at {site.a:g} degrees carried onto borrowed land", walls=[], sizes=[], volume=dep.sum() * cell, outside=out.area,
             status="Not feasible" if refused else "Feasible" if agreed or out.area < 1 else "Subject to consent"),
        dict(key="C", title="Slope inside the site down to a shorter pile wall next to the pile cap", walls=C, sizes=_sizes(site, C), volume=vC, outside=0.0, status="Feasible")]
    for o in opts:
        if any(z["over"] or z.get("util", 0) > 1 or not z.get("ok", True) for z in o["sizes"]): o["status"] = "Needs further design"
        if o["key"] != "A" and fos and fos[0][2] < site.a and o["status"] != "Not feasible": o["status"] = "Needs further design"   # slope at the boundary too steep
        o["length"] = sum(w["line"].length for w in o["walls"])
        o["steel"] = sum(z["length"] * (z["h"] + z["embed"]) * 0.19 for z in o["sizes"] if "embed" in z)
    return dict(options=opts, crest=crest, outside=out, land=land, fos=fos, low=low, ring=(bx, by), residual=res, depth=float(dep.max()))


# ---------------------------------------------------------------- drawing
def plan(M, site, r, o=None, ref=False):
    if ref:
        for w in site.d.get("reference_walls", []):
            M.poly(w["line"], "ELS-OUTSIDE", color=92, const_width=2.6 * M.k)
    M.shape(site.b, "ELS-BOUNDARY")
    for a in site.land: M.shape(a["poly"], "ELS-LAND")
    if o is None or o["key"] != "A":
        M.shape(r["crest"] if o and o["key"] == "B" else r["crest"].intersection(site.b), "ELS-CUT", lineweight=18)
    if o and o["key"] == "B": M.hatch(r["outside"], "ELS-OUTSIDE", "ANSI31", 3, 1)
    for c in site.caps:
        M.shape(c["poly"], "ELS-CAP")
        q = c["poly"].representative_point()
        M.text(q.x, q.y, f"{c['fl']:+.3f}", 2.2)
    for x, y, z in site.g: M.text(x, y, f"({z:+.2f})", 2, layer="ELS-DIM")
    lay = {t["type"]: t["layers"] for t in site.types}
    for w in (o or {}).get("walls", []):
        M.poly(list(w["line"].coords), "ELS-WALL", color=COLOUR.get(lay[w["type"]], 30), const_width=1.0 * M.k)
        l = w["line"]
        if lay[w["type"]] and not ref:
            n = max(1, round(l.length / site.p["strut_spacing"]))
            for i in range(n):
                p, q = l.interpolate((i + .35) / n, normalized=True), l.interpolate((i + .65) / n, normalized=True)
                L = p.distance(q)
                if L < .3: continue
                ux, uy = (q.x - p.x) / L, (q.y - p.y) / L
                mx, my = (p.x + q.x) / 2, (p.y + q.y) / 2
                nx, ny = -uy, ux
                pool = unary_union([c["poly"] for c in site.caps])
                if Point(mx + nx * 3, my + ny * 3).distance(pool) > Point(mx - nx * 3, my - ny * 3).distance(pool): nx, ny = -nx, -ny
                S = min(site.p["strut_length"], 10)
                e, k = (mx + nx * S, my + ny * S), (mx + nx * 2.5, my + ny * 2.5)
                M.poly([(mx, my), e], "ELS-STRUT")
                for s in (-1, 1): M.poly([(mx + ux * 2 * s, my + uy * 2 * s), k], "ELS-STRUT")
        if l.length > 6:
            c = l.interpolate(.5, normalized=True)
            u = l.interpolate(min(.5 + 1 / l.length, 1), normalized=True)
            d = ((u.x - c.x), (u.y - c.y))
            L = math.hypot(*d) or 1
            sg = 1 if not site.b.contains(Point(c.x - d[1] / L * 3, c.y + d[0] / L * 3)) else -1
            M.text(c.x - d[1] / L * 5 * M.k * sg, c.y + d[0] / L * 5 * M.k * sg, f"{w['type']}  H={w['h']:.1f}", 2.6)


def schedule(o):
    f = lambda v, n=1: "-" if v is None else f"{v:.{n}f}"
    return [["Pile wall type", "Pile size", "Max. retaining height (m)", "Min. embedment (m)", "Pile total length (m)", "Layers of strut", "Strut", "Waling", "Wall length (m)"]] + [
        [z["type"], z.get("section", "-"), f(z["h"], 2), f(z.get("embed")), f(z["h"] + z["embed"] if "embed" in z else None), str(z["layers"] or "-"), z.get("strut", "-"), z.get("waling", "-"), f(z["length"], 0)] for z in o["sizes"]]


def build(site, out):
    r = solve(site)
    d = site.d
    pre = d.get("drawing_prefix", "ELS")
    meta = dict(project=d.get("project", ""), address=d.get("address", ""), date=d.get("date", ""))
    os.makedirs(out, exist_ok=True)
    doc = None
    pdfs, files = [], []
    b = site.b.union(r["crest"]).union(r["outside"]).bounds
    vw, vh = 480, 500
    sc = draw.fit(b[2] - b[0] + 8, b[3] - b[1] + 8, vw, vh)
    views = [(o, False) for o in r["options"]]
    if d.get("reference_walls"): views.append((r["options"][0], True)); views.append((r["options"][2], True))
    for n, (o, ref) in enumerate(views, 1):
        doc = draw.new_doc()
        no = f"{pre}-{n:02d}"
        title = f"OPTION {o['key']}: LAYOUT PLAN AND SCHEDULE" if not ref else f"OPTION {o['key']} AGAINST THE REFERENCE WALLS"
        sh = draw.Sheet(doc, meta, no, title, f"1:{sc}")
        M = draw.Model(doc, sc)
        plan(M, site, r, o, ref)
        sh.view(24, 60, vw, vh, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, sc)
        sh.view_title(28, 45, f"OPTION {o['key']}: {o['title'].upper()}", sc)
        x, y = 510, 568
        sh.head(x, y, f"OPTION {o['key']} - {o['status'].upper()}", 4.5)
        y -= 12
        if ref:
            y = sh.para(x, y, 210, ["Wide green line: wall on the reference drawing. Thin line: wall placed by the rule, magenta without struts, blue with 1 strut layer, orange with 2."], 2.6, False)
        if o["sizes"]:
            y = sh.table(x, y - 6, [18, 24, 26, 26, 24, 20, 28, 28, 20], schedule(o), 2.2, "PILE WALL SCHEDULE") - 10
        if o["key"] == "B":
            y = sh.table(x, y - 6, [50, 22, 26, 112], [["Land outside the boundary", "Area (m2)", "Can be borrowed", "Consent"]] +
                         [[l["name"], f"{l['area']:.0f}", l["borrow"], l["consent"]] for l in r["land"]], 2.2, "LAND TO BORROW") - 10
        if any("fos" in z for z in o["sizes"]):
            show = lambda v: "n/a" if v is None else "No flow" if v > 50 else f"{v:.2f}"
            y = sh.table(x, y, [22, 32, 32, 32, 32, 32, 32], [["Type", "Toe stability (1.5)", f"Overall ({calc.SLOPE_FOS[1]:g})", "Piping (1.5)", "Base heave (1.5)", "Uplift (1.5)", "Short term in clay (2.0)"]] +
                         [[z["type"]] + [show(z["fos"][k]) for k in ("toe", "overall", "piping", "heave", "uplift", "short")] for z in o["sizes"] if "fos" in z], 2.2, "LOWEST FACTORS OF SAFETY, GEO 1/2023 TABLE 6.1 (NEEDED)") - 10
        y = sh.table(x, y, [18, 82, 34, 26, 26, 28], [["Option", "Scheme", "Status", "Land outside (m2)", "Wall length (m)", "Excavation (m3)"]] +
                     [[q["key"], q["title"], q["status"], f"{q['outside']:.0f}", f"{q['length']:.0f}", f"{q['volume']:.0f}"] for q in r["options"]], 2.2, "COMPARISON OF OPTIONS") - 10
        notes = [f"Open cut angle {site.a:g} degrees. The final excavation outline includes the working space.",
                 "H is the height retained by the wall. In Option C it is the height left after the slope behind the wall, whose full weight is added as surcharge.",
                 "Ground levels between the spot levels are interpolated.",
                 "Struts are indicative. They bear on the cast pile cap or bored piles, whose capacity is to be checked. King posts are not drawn."]
        if r["fos"]:
            notes += [f"Slope {site.a:g} degrees, {H:g} m deep: FoS {f:.2f}" + (f"; {a} degrees is needed for the target." if a < site.a else ".") for H, f, a in r["fos"]]
            notes.append("Soil and groundwater: " + "; ".join(f"{s['name']} from {s['depth']:g} m, phi' {s['phi']:g}, c' {s.get('c', 0):g}" for s in d["strata"]) + f"; water {d.get('groundwater_depth', 99):g} m below ground.")
        else: notes.append("No soil data given, so wall lengths and slope stability are not checked.")
        if r["low"].max() > 0: notes.append(f"Slopes pass the boundary by up to {r['low'].max():.1f} m of height where no wall is drawn. Trim locally.")
        sh.head(x, y, "NOTES")
        sh.para(x, y - 8, 210, notes, 2.4)
        path = os.path.join(out, no + ".dxf")
        doc.saveas(path)
        if doc.audit().has_errors: raise RuntimeError(no + ": DXF audit found errors")
        files.append(path)
        pdfs.append(path[:-4] + ".pdf")
        draw.to_pdf(doc, [no], pdfs[-1])
    import pymupdf
    book = pymupdf.open()
    for f in pdfs:
        with pymupdf.open(f) as q: book.insert_pdf(q)
        os.remove(f)
    pdf = os.path.join(out, f"{pre}_options.pdf")
    book.save(pdf, garbage=4, deflate=True)
    with open(os.path.join(out, f"{pre}_results.json"), "w") as f:
        json.dump(dict(options=[{**{k: v for k, v in o.items() if k != "walls"}, "walls": [dict(type=w["type"], h=w["h"], length=w["line"].length, line=list(w["line"].coords)) for w in o["walls"]]} for o in r["options"]],
                       land=r["land"], slope=r["fos"]), f, indent=1, default=float)
    return r, files, pdf


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dwg"]
    if len(args) != 2: sys.exit(__doc__)
    with open(args[0]) as f: site = SitePlan(json.load(f))
    r, files, pdf = build(site, args[1])
    for o in r["options"]:
        print(f"Option {o['key']}: {o['status']:<20} {o['title']} | outside {o['outside']:.0f} m2 | wall {o['length']:.0f} m | dig {o['volume']:.0f} m3")
        for z in o["sizes"]: print("   ", {k: v for k, v in z.items() if k != "notes"})
    print("Slope checks (depth, FoS at cap angle, angle needed):", r["fos"])
    print("\n".join(files + [pdf]))
    if "--dwg" in sys.argv:
        from els import to_dwg
        print("\n".join(to_dwg(files)) or "DWG not written: no ODAFileConverter or dxf2dwg found.")
