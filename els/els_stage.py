"""Detailed ELS options for a site with several excavation levels: toe levels, wall and cut extents, F.E.L. profile
along each wall, sections, and construction stages including backfilling.

    python3 els_stage.py site.json out_dir [--dwg]

A  Pile wall wherever the 30 degree slope would pass the site boundary. No land outside the site.
B  Open cut on every side, on borrowed land where it passes the boundary. No wall.
C  Open cut where the adjoining land is agreed for use, pile wall on the other sides.

Input: as for els_site.py, with
  pile_caps    each level of excavation is one polygon; "top" is the top of concrete, "backfill" the fill level over it
  wall_line    [{"name", "x", "y", "type"}, ...] fixed wall alignment from left to right seen from outside; "type" is
               the wall type up to the next point. Other walls are placed "wall_offset" outside the excavation.
  soil_cases   [{"name", "strata"}, ...]; the first is the design case, the others show how far the toe would move
  groundwater_level, backfill_level, berm_level, strut_level (mPD), utilities, sections [{"name", "line"}];
  "notes" replaces the sentence on assumed data, "wall_notes" are extra stage 1 steps where there is a wall
"""
import json
import math
import os
import sys

import numpy as np
import shapely
import shapely.affinity
import shapely.ops
from ezdxf.enums import TextEntityAlignment as TA
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

import els_calc as calc
import els_draw as draw
import els_site as es

EXTRA = "wall_line soil_cases groundwater_level backfill_level berm_level strut_level utilities sections notes wall_notes".split()
PAR = dict(wall_offset=1.0, main_strut_spacing=5.9, waling_span=2.5, strut_length=6.0, toe_step=0.5)
SQ = lambda a: [[-a, -a], [a, -a], [a, a], [-a, a]]


class Plan(es.SitePlan):
    def __init__(self, d):
        par = d.get("parameters", {})
        base = {k: v for k, v in d.items() if k not in EXTRA}
        base["parameters"] = {k: v for k, v in par.items() if k not in PAR}
        super().__init__(base)
        for k in ("soil_cases", "groundwater_level", "backfill_level"):
            if d.get(k) is None: raise ValueError("Missing input: " + k)
        self.d, self.q = d, {**PAR, **par}
        self.egl = float(self.g[0, 2])
        if np.ptp(self.g[:, 2]) > 0: raise ValueError("els_stage.py works with one platform level; give one ground point")
        for c, s in zip(self.caps, d["pile_caps"]): c.update(top=s.get("top"), backfill=s.get("backfill", d["backfill_level"]))
        self.line = d.get("wall_line", [])
        self.util = [dict(u, geom=LineString(u["line"])) for u in d.get("utilities", [])]
        self.sec = [dict(s, geom=LineString(s["line"])) for s in d.get("sections", [])]
        self.fel = unary_union([c["poly"] for c in self.caps])
        self.strutted = any(t["layers"] for t in self.types)
        if self.strutted and (d.get("berm_level") is None or d.get("strut_level") is None): raise ValueError("Wall types with struts need berm_level and strut_level")

    def run(self, c): return (self.egl - c["fl"]) / self.t

    def layers(self, ty): return next(t["layers"] for t in self.types if t["type"] == ty)


def _side(line, fel):
    """+1 if the excavation is on the left of the line."""
    return 1 if line.buffer(2, single_sided=True).intersection(fel).area >= line.buffer(-2, single_sided=True).intersection(fel).area else -1


def _normal(line, s, sg):
    a, b = line.interpolate(max(s - .05, 0)), line.interpolate(min(s + .05, line.length))
    L = a.distance(b)
    p = line.interpolate(s)
    return (p.x, p.y), (-(b.y - a.y) / L * sg, (b.x - a.x) / L * sg)


class Option:
    def __init__(self, site, key, title, limit, walls):
        self.site, self.key, self.title, self.limit = site, key, title, limit
        self.walls = walls            # [{"name", "line", "side", "pts": [(name, s)], "runs": [...]}]
        full = unary_union([c["poly"].buffer(site.run(c), quad_segs=24) for c in site.caps])
        self.flat = []                # floor carried to the wall face
        back = []
        for w in walls:
            back.append(w["line"].buffer(-w["side"] * 40, single_sided=True, join_style=2))
        self.crest = full.difference(unary_union(back)) if back else full
        if self.crest.geom_type == "MultiPolygon":     # slivers beyond the wall ends
            self.crest = unary_union([g for g in self.crest.geoms if g.intersects(site.fel.buffer(-.5))])
        self.berm = Polygon()

    def level(self, x, y, stage=2):
        """Excavated level: stage 1 keeps the berms in front of strutted walls, stage 2 is final."""
        x, y = np.atleast_1d(x).astype(float), np.atleast_1d(y).astype(float)
        P = shapely.points(x, y)
        z = np.minimum(self.site.surface(x, y)[0], self.site.egl)
        for poly, fl in self.flat: z = np.where(shapely.intersects(P, poly), np.minimum(z, fl), z)
        z = np.where(shapely.intersects(P, self.crest), z, self.site.egl)
        if stage == 1:
            for w in self.walls:
                for r in w["runs"]:
                    if self.site.layers(r["type"]):
                        d = shapely.distance(P, r["line"])
                        b = self.site.d["berm_level"] - d * self.site.t
                        z = np.where(shapely.intersects(P, self.crest) & shapely.intersects(P, r["zone"]), np.maximum(z, np.minimum(b, self.site.d["berm_level"])), z)
        return z


def _runs(site, o, w):
    """Lengths of one wall type between the named points, with the lowest level next to the wall."""
    n = max(2, int(w["line"].length / .25))
    st = np.linspace(0, w["line"].length, n + 1)
    x, y = [], []
    for s in st:
        (px, py), (nx, ny) = _normal(w["line"], s, w["side"])
        x.append((px + nx * .3, py + ny * .3)); y.append([(px + nx * t, py + ny * t) for t in np.arange(.05, 1.06, .2)])
    face = o.level([a for a, _ in x], [b for _, b in x])
    q = np.array(y)
    low = o.level(q[:, :, 0].ravel(), q[:, :, 1].ravel()).reshape(q.shape[:2]).min(1)
    return st, face, low


def _passive_drop(site, o, w, s, zf, L):
    """Lowest equivalent level in front of the wall. A lower floor or slope at distance x < L (the passive wedge)
    counts by the fraction (1 - x/L) of its depth."""
    (px, py), (nx, ny) = _normal(w["line"], s, w["side"])
    x = np.arange(.3, max(L, .6), .4)
    z = o.level(px + nx * x, py + ny * x)
    return float(min((zf - np.maximum(zf - z, 0) * (1 - x / L)).min(), zf))


def _calc_site(site, case, fel, layers, over):
    d = site.d
    return calc.Site(dict(site_boundary=SQ(60), pile_caps=[dict(name="C", polygon=SQ(3))], ground_level=site.egl, formation_level=fel,
                          groundwater_high=min(d["groundwater_level"], site.egl), surcharge=d.get("surcharge", 10), cap_thickness=0,
                          strata=[dict({k: v for k, v in l.items() if k != "depth"}, top=site.egl - l["depth"]) for l in case["strata"]],
                          parameters=dict(strut_layers=layers, gwl_rise=0, wall_type="sheet", over_excavation=over, strut_spacing=site.q["waling_span"],
                                          first_strut_depth=site.egl - d.get("strut_level", site.egl - 1), below_strut=d.get("strut_level", 0) - d.get("berm_level", 0))))


def _design(site, o, w, r):
    """Toe level of one wall length for every soil case."""
    lay = site.layers(r["type"])
    ss = np.linspace(r["s0"], r["s1"], max(3, int((r["s1"] - r["s0"]) / 1.5)))
    out = []
    for case in site.d["soil_cases"]:
        kp = math.tan(math.pi / 4 + math.radians(min(l["phi"] for l in case["strata"])) / 2)
        def solve(level, stage_layers, over):
            """Iterate because the reach of the passive wedge depends on the embedment."""
            d, eff = 4.0, level
            for _ in range(8):
                eff = min(_passive_drop(site, o, w, s, level, d * kp) for s in ss) if stage_layers == lay else min(
                    _berm_drop(site, o, w, s, d * kp) for s in ss)
                cs = _calc_site(site, case, round(eff, 2), stage_layers, over)
                cs.gwl = min(site.d["groundwater_level"], site.egl)
                wd = calc.wall_design(cs, cs.cap, cs.egl, cs.q)
                new = level - wd["toe"]
                if abs(new - d) < .1: break
                d = new
            return wd, eff
        wd, eff = solve(r["fel"], lay, .5)
        row = dict(case=case["name"], toe=wd["toe"], eff=round(eff, 2), M=wd["M"], section=wd["section"]["name"], util=wd["util"], governs="final excavation")
        if lay:
            row["T"] = max(x["T"] for x in wd["supports"])
            row["waling"] = max(wd["supports"], key=lambda x: x["waling_kg"])["waling"]
            c, e1 = solve(site.d["berm_level"], 0, 0.0)          # free-standing over the berm before the strut goes in
            row["berm_eff"] = round(e1, 2)
            if c["toe"] < row["toe"]: row.update(toe=c["toe"], governs="berm stage, before strutting")
            if c["M"] > row["M"]: row.update(M=c["M"], section=c["section"]["name"], util=c["util"])
        out.append(row)
    st = site.q["toe_step"]
    down = lambda z: math.floor(z / st + 1e-6) * st
    worst = out[0]
    r.update(cases=out, toe=down(worst["toe"]), toe_alt=[(k["case"], down(k["toe"])) for k in out[1:]], governs=worst["governs"], section=worst["section"], M=worst["M"], util=worst["util"])
    if lay:
        T = worst["T"]
        N = calc.F_STRUCT * T * site.q["main_strut_spacing"]
        m = next((x for x in calc.STRUT if x[1] * calc._pc(site.q["strut_length"] * 100 / x[2], 345) / 10 * .85 >= N), None)
        r.update(T=T, N=round(N), strut=m[0] if m else "ABOVE LIST", waling=worst["waling"])


def _berm_drop(site, o, w, s, L):
    (px, py), (nx, ny) = _normal(w["line"], s, w["side"])
    x = np.arange(.3, max(L, .6), .4)
    z = o.level(px + nx * x, py + ny * x, 1)
    zf = site.d["berm_level"]
    return float(min((zf - np.maximum(zf - z, 0) * (1 - x / L)).min(), zf))


def _fixed_wall(site):
    L = LineString([(p["x"], p["y"]) for p in site.line])
    pts, s = [], 0.0
    for i, p in enumerate(site.line):
        if i: s += math.dist((p["x"], p["y"]), (site.line[i - 1]["x"], site.line[i - 1]["y"]))
        pts.append((p["name"], s))
    spans = []
    for (n0, a), (n1, b), p in zip(pts, pts[1:], site.line):
        spans.append({"type": p["type"], "s0": a, "s1": b, "from": n0, "to": n1})
    return dict(name="WALL 1", line=L, side=_side(L, site.fel), pts=pts, spans=spans, fixed=True)


def _other_walls(site, limit, fixed):
    """Walls along the excavation outline, only where the slope would pass `limit`."""
    k = site.q["wall_offset"]
    out = []
    for g in getattr(site.fel, "geoms", [site.fel]):
        ring = LineString(g.buffer(k, join_style=2, mitre_limit=2).exterior.coords)
        n = int(ring.length / .5)
        P = [ring.interpolate(i * ring.length / n) for i in range(n)]
        h = np.zeros(n)
        for i, p in enumerate(P):
            if fixed is not None and p.distance(fixed["line"]) < 12: continue
            for c in site.caps:
                e = c["poly"].distance(p)
                if e > k * 1.6: continue
                near = shapely.shortest_line(c["poly"], p).coords[0]
                if limit.exterior.distance(Point(near)) < site.run(c) - .05 or not limit.contains(p): h[i] = max(h[i], site.egl - c["fl"])
        for r in es._runs(ring, h, site, gap=6.0): out.append(r)
    # join lengths that touch into walls
    walls = []
    for r in out:
        a = list(r["line"].coords)
        for w in walls:
            if math.dist(w["c"][-1], a[0]) < 1.2: w["c"] += a; w["r"].append(r); break
            if math.dist(a[-1], w["c"][0]) < 1.2: w["c"] = a + w["c"]; w["r"].insert(0, r); break
        else: walls.append(dict(c=a, r=[r]))
    return walls


def make(site):
    fixed = _fixed_wall(site) if site.line else None
    allland = unary_union([site.b] + [a["poly"].buffer(.02) for a in site.land])
    agreed = unary_union([site.b] + [a["poly"].buffer(.02) for a in site.land if a.get("borrow") == "agreed"])
    if agreed.geom_type != "Polygon": agreed = max(agreed.geoms, key=lambda g: g.area)
    opts = []
    for key, title, limit in (("A", "Pile wall on every side where the slope would leave the site", site.b),
                              ("B", f"Open cut at {site.a:g} degrees on every side, on borrowed land", None),
                              ("C", "Open cut on the agreed land, pile wall on the other side", agreed)):
        walls = []
        if limit is not None:
            if fixed: walls.append(dict(fixed, pts=list(fixed["pts"]), spans=[dict(s) for s in fixed["spans"]]))
            for w in _other_walls(site, limit, fixed):
                c = [w["c"][0]]
                for p in w["c"][1:]:
                    if math.dist(p, c[-1]) > .3: c.append(p)
                L = LineString(c).simplify(.35)
                name = f"WALL {len(walls) + 1}"
                pre = "WP"
                n0 = sum(len(q["pts"]) for q in walls if not q.get("fixed"))
                cut = {round(L.project(Point(q)), 2) for q in L.coords} | {round(L.project(Point(r["line"].coords[0])), 2) for r in w["r"][1:]}
                ss = []
                for s in sorted(cut):
                    if not ss or s - ss[-1] > .6: ss.append(s)
                pts = [(f"{pre}{n0 + i + 1}", s) for i, s in enumerate(ss)]
                sp = []
                for (a, s0), (b, s1) in zip(pts, pts[1:]):
                    m = L.interpolate((s0 + s1) / 2)
                    t = min(w["r"], key=lambda r: r["line"].distance(m))["type"]
                    sp.append({"type": t, "s0": s0, "s1": s1, "from": a, "to": b})
                walls.append(dict(name=name, line=L, side=_side(L, site.fel), pts=pts, spans=sp))
        for w in walls: w["runs"] = []
        o = Option(site, key, title, limit, walls)
        for w in walls:                      # floor carried to the wall face where the wall is offset from the cap
            if w.get("fixed"): continue
            strip = w["line"].buffer(w["side"] * (site.q["wall_offset"] + .1), single_sided=True, join_style=2)
            for c in site.caps:
                g = strip.intersection(c["poly"].buffer(site.q["wall_offset"] + .1, join_style=2))
                if g.area > .1: o.flat.append((g, c["fl"]))
        for w in walls:
            st, face, low = _runs(site, o, w)
            w["profile"] = (st, face)
            for sp in w["spans"]:
                i = (st >= sp["s0"] - .01) & (st <= sp["s1"] + .01)
                H = site.egl - low[i].min()
                lim = next(t["max_height"] for t in site.types if t["type"] == sp["type"])
                line = shapely.ops.substring(w["line"], sp["s0"], sp["s1"])
                r = dict(sp, line=line, fel=round(float(low[i].min()), 3), h=round(float(H), 2), over=H > lim + .05, wall=w["name"], length=sp["s1"] - sp["s0"])
                if site.layers(r["type"]):
                    reach = (site.d["berm_level"] - r["fel"]) / site.t + .5
                    r["zone"] = line.buffer(w["side"] * reach, single_sided=True, join_style=2)
                w["runs"].append(r)
            for r in w["runs"]: _design(site, o, w, r)
        _measure(site, o)
        opts.append(o)
    return opts


def _measure(site, o):
    x0, y0, x1, y1 = o.crest.bounds
    c = .5
    X, Y = np.meshgrid(np.arange(x0 + c / 2, x1, c), np.arange(y0 + c / 2, y1, c))
    x, y = X.ravel(), Y.ravel()
    z1, z2 = o.level(x, y, 1), o.level(x, y)
    P = shapely.points(x, y)
    o.vol = float((site.egl - z2).sum() * c * c)
    o.vol1 = float((site.egl - z1).sum() * c * c)
    top = np.full(len(x), -99.0); fill = np.full(len(x), float(site.d["backfill_level"]))
    for k in sorted(site.caps, key=lambda k: -k["fl"]):
        if k["top"] is None: continue
        i = shapely.intersects(P, k["poly"])
        top[i], fill[i] = k["top"], k["backfill"]
    dug = site.egl - z2 > .02
    o.fill = float((np.where(dug, np.maximum(fill - np.maximum(top, z2), 0), 0)).sum() * c * c)
    o.concrete = float((np.where(dug, np.maximum(top - z2, 0), 0)).sum() * c * c)
    out = o.crest.difference(site.b)
    o.out, o.land = out, []
    left = out
    for a in site.land:
        g = out.intersection(a["poly"])
        if g.area > .5:
            reach = max(Point(q).distance(site.b) for h in getattr(g, "geoms", [g]) if h.geom_type == "Polygon" for q in h.exterior.coords)
            o.land.append(dict(name=a["name"], area=g.area, reach=reach, borrow=a.get("borrow", "unknown"), tenure=a.get("tenure")))
            left = left.difference(a["poly"])
    if sum(g.area for g in getattr(left, "geoms", [left]) if g.area > .5) > 1:
        o.land.append(dict(name="Land not identified", area=left.area, reach=0, borrow="unknown", tenure=None))
    o.utils = []
    for u in site.util:
        d = [u["geom"].distance(w["line"]) for w in o.walls]
        k = u["geom"].intersection(o.crest)
        o.utils.append(dict(name=u["name"], crest=u["geom"].distance(o.crest), wall=min(d) if d else None, inside=k.length,
                            depth=float((site.egl - o.level(*np.array([k.interpolate(t, normalized=True).coords[0] for t in np.linspace(0, 1, 60)]).T)).max()) if k.length > .1 else 0))
    runs = [r for w in o.walls for r in w["runs"]]
    o.runs, o.length = runs, sum(r["length"] for r in runs)
    o.steel = sum(r["length"] * (site.egl - r["toe"]) * next(s[1] for s in calc.SHEET if s[0] == r["section"]) / 1000 for r in runs)
    b = {l["borrow"] for l in o.land}
    o.status = "Not feasible" if "no" in b else "Needs further design" if any(r["over"] or r["util"] > 1 for r in runs) else "Subject to consent" if b - {"agreed"} else "Feasible"


def slopes(site):
    """FoS of the open cut at the drawn angle for each depth and soil case."""
    out = []
    for fl in sorted({c["fl"] for c in site.caps}, reverse=True):
        row = [fl]
        for case in site.d["soil_cases"]:
            s = _calc_site(site, case, fl, 0, 0)
            s.gwl = min(site.d["groundwater_level"], site.egl)
            row.append(round(calc.bishop(s, site.a, site.egl - fl, fl), 2))
        out.append(row)
    return out


if __name__ == "__main__":
    from els_stage_draw import main
    main(sys.argv[1:], __doc__)
