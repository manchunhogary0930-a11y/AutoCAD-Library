"""Detailed ELS options for a site with several excavation levels: toe levels, wall and cut extents, F.E.L. profile
along each wall, sections, and construction stages including backfilling.

    python3 els_stage.py site.json out_dir [--dwg] [--review comments.json]

A  Pile wall wherever the 30 degree slope would pass the site boundary. No land outside the site.
B  Open cut on every side, on borrowed land where it passes the boundary. No wall.
C  Open cut where the adjoining land is agreed for use, pile wall on the other sides.
D  As A, with struts from wall to wall: corner struts between walls that meet near 90 degrees, and struts straight across
   between parallel walls. They sit above the pile cap ("brace_level"). Given only where the walls allow it.

Where a wall stops beside an open cut, a wing of extra piles (type W) follows the edge of the cut until the ground is level.

Input: as for els_site.py, with
  pile_caps    each level of excavation is one polygon; "top" is the top of concrete, "backfill" the fill level over it
  wall_line    [{"name", "x", "y", "type"}, ...] fixed wall alignment from left to right seen from outside; "type" is
               the wall type up to the next point. Other walls are placed "wall_offset" outside the excavation.
  soil_cases   [{"name", "strata"}, ...]; the first is the design case, the others show how far the toe would move
  groundwater_level, backfill_level, berm_level, strut_level (mPD), utilities, sections [{"name", "line"}];
  groundwater_level is the design level for ULS; groundwater_high and groundwater_low are the observed levels (optional);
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
import els_scenario as scen
import els_draw as draw
import els_site as es

EXTRA = "wall_line soil_cases groundwater_level backfill_level berm_level strut_level utilities sections notes wall_notes brace_level groundwater_high groundwater_low".split()
PAR = dict(wall_offset=1.0, main_strut_spacing=5.9, waling_span=2.5, strut_length=6.0, toe_step=0.5, end_overlap=1.2, wing_max_height=4.5)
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

        # 30 degrees is a cap: a floor whose full-height slope misses the target factor of safety gets a flatter cut
        self.fos = {}
        for fl in {c["fl"] for c in self.caps}:
            s = _calc_site(self, d["soil_cases"][0], fl, 0, 0)
            s.gwl = _gwl(self, fl)
            s.p.update(max_cut_angle=self.a, consequence_category=self.p["consequence_category"])
            self.fos[fl] = calc.cut_angle(s, self.egl - fl, fl)
        for c in self.caps: c.update(a=self.fos[c["fl"]]["angle"], tan=math.tan(math.radians(self.fos[c["fl"]]["angle"])))
        tops = [c["top"] for c in self.caps if c["top"]]
        self.brace = d.get("brace_level", min(max(tops, default=self.egl) + .5, self.egl - .3))

    def run(self, c): return (self.egl - c["fl"]) / c["tan"]

    def tan(self, fl): return next((c["tan"] for c in self.caps if c["fl"] == fl), self.t)

    def layers(self, ty): return {"W": 0, "WS": 1}[ty] if ty[0] == "W" else next(t["layers"] for t in self.types if t["type"] == ty)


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
        self.flat = []                # floor carried to the wall face
        full = unary_union([c["poly"].buffer(site.run(c), quad_segs=24) for c in site.caps])
        back = []
        for w in walls:
            back.append(w["line"].buffer(-w["side"] * 40, single_sided=True, join_style=2))
        self.crest = full.difference(unary_union(back)) if back else full
        if self.crest.geom_type == "MultiPolygon":     # slivers beyond the wall ends
            self.crest = unary_union([g for g in self.crest.geoms if g.intersects(site.fel.buffer(-.5))])
        # behind the wing at a free wall end, the cuts of the other caps still run up to their own natural crest
        self.extra = []
        k = site.q["wall_offset"] * 1.6
        for w in walls:
            c = list(w["line"].coords)
            for seg in (c[:2], c[-2:]):
                seg = LineString(seg)
                if w.get("fixed"): continue
                other = [q for q in site.caps if q["poly"].distance(seg) > k]
                g = seg.buffer(-w["side"] * 40, single_sided=True).intersection(unary_union([q["poly"].buffer(site.run(q), quad_segs=24) for q in other])).intersection(limit) if other else Polygon()
                g = unary_union([p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > .3 and p.buffer(.05).intersects(self.crest)])
                if not g.is_empty: self.extra.append((g.buffer(.05), other))
        self.crest = unary_union([self.crest] + [g.buffer(-.03) for g, _ in self.extra])
        self.clash, self.struts, self.cuts, self.remarks, self.brace = [], [], [], [], None

    def level(self, x, y, stage=2):
        """Excavated level: stage 1 keeps the berms in front of strutted walls, stage 2 is final."""
        x, y = np.atleast_1d(x).astype(float), np.atleast_1d(y).astype(float)
        P = shapely.points(x, y)
        z = np.minimum(self.site.surface(x, y)[0], self.site.egl)
        for poly, fl in self.flat: z = np.where(shapely.intersects(P, poly), np.minimum(z, fl), z)
        for g, caps in self.extra:
            i = shapely.intersects(P, g)
            if i.any(): z[i] = np.minimum(np.min([c["fl"] + shapely.distance(P[i], c["poly"]) * c["tan"] for c in caps], axis=0), self.site.egl)
        z = np.where(shapely.intersects(P, self.crest), z, self.site.egl)
        if stage == 1:
            for w in self.walls:
                for r in w["runs"]:
                    if "zone" in r:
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


def _gwl(site, fel):
    """Design water level for ULS. The input is the design level; where it lies below the dig, a third of the excavated
    depth is used instead (GEO 1/2023, 6.5.1)."""
    g = site.d["groundwater_level"]
    return min(g if g >= fel else max(g, fel + (site.egl - fel) / 3), site.egl)


def _calc_site(site, case, fel, layers, over, brace=False):
    d = site.d
    z1, zb = (site.brace, site.brace - .5) if brace else (d.get("strut_level", site.egl - 1), d.get("berm_level", 0))
    return calc.Site(dict(site_boundary=SQ(60), pile_caps=[dict(name="C", polygon=SQ(3))], ground_level=site.egl, formation_level=fel,
                          groundwater_high=min(d["groundwater_level"], site.egl), surcharge=d.get("surcharge", 10), cap_thickness=0,
                          strata=[dict({k: v for k, v in l.items() if k != "depth"}, top=site.egl - l["depth"]) for l in case["strata"]],
                          parameters=dict(strut_layers=layers, min_sheet="FSP IV", gwl_rise=0, wall_type="sheet", over_excavation=over, strut_spacing=site.q["waling_span"],
                                          first_strut_depth=site.egl - z1, below_strut=z1 - zb)))


def _design(site, o, w, r):
    """Toe level of one wall length for every soil case."""
    lay, brace = site.layers(r["type"]), bool(r.get("brace"))
    ss = np.linspace(r["s0"], r["s1"], max(3, int((r["s1"] - r["s0"]) / 1.5)))
    out = []
    for case in site.d["soil_cases"]:
        kp = math.tan(math.pi / 4 + math.radians(min(l["phi"] for l in case["strata"])) / 2)
        def solve(level, stage_layers, over, berm=False, brace=brace):
            """Iterate because the reach of the passive wedge depends on the embedment."""
            d, eff = 4.0, level
            for _ in range(8):
                eff = min(_passive_drop(site, o, w, s, level, d * kp) for s in ss) if not berm else level if brace else min(
                    _berm_drop(site, o, w, s, d * kp) for s in ss)
                cs = _calc_site(site, case, round(eff, 2), stage_layers, over, brace)
                cs.gwl = _gwl(site, cs.fl)
                wd = calc.wall_design(cs, cs.cap, cs.egl, cs.q, full=False)
                new = level - wd["toe"]
                if abs(new - d) < .1: break
                d = new
            return wd, eff
        wd, eff = solve(min(r["fel"], site.egl - 1), lay, .5)
        row = dict(case=case["name"], toe=wd["toe"], eff=round(eff, 2), M=wd["M"], section=wd["section"]["name"], util=wd["util"], governs="final excavation")
        if lay:
            row["T"] = max(x["T"] for x in wd["supports"])
            row["waling"] = max(wd["supports"], key=lambda x: x["waling_kg"])["waling"]
            c, e1 = solve(site.brace - .5 if brace else site.d["berm_level"], 0, 0.0, True)          # free-standing over the berm before the strut goes in
            row["berm_eff"] = round(e1, 2)
            if c["toe"] < row["toe"]: row.update(toe=c["toe"], governs="first dig, before strutting")
            if c["M"] > row["M"]: row.update(M=c["M"], section=c["section"]["name"], util=c["util"])
        if r.get("corner") and not out: r["Tc"] = max(x["T"] for x in solve(r["fel"], 1, .5, False, True)[0]["supports"])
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


def _box(site, w, limit):
    """Bring the two side walls of a three-sided strutted wall to one length, so that struts can span between them."""
    sp = w["spans"]
    if len(sp) != 3 or not all(site.layers(t["type"]) for t in sp): return False
    L = w["line"]
    rs = [dict(line=shapely.ops.substring(L, t["s0"], t["s1"])) for t in sp]
    if not all(60 <= _corner(w, a, b) <= 120 for a, b in zip(rs, rs[1:])): return False
    a = [t["s1"] - t["s0"] for t in sp]
    c = list(L.coords)
    k = site.q["wall_offset"]
    low = min(site.caps, key=lambda q: (round(q["poly"].distance(L), 1), q["fl"]))["poly"]
    end = 0 if a[0] < a[2] else -1
    p, o = np.array(c[end]), np.array(L.interpolate(1.0 if end == 0 else L.length - 1.0).coords[0])
    u, add = (p - o) / np.linalg.norm(p - o), 0.0
    while add < abs(a[0] - a[2]):
        q = Point(p + u * (add + .25))
        if abs(low.distance(q) - k) > .35 or not limit.contains(q): break
        add += .25
    q = tuple(p + u * add)
    w["line"] = LineString([q] + c[1:] if end == 0 else c[:-1] + [q])
    if end == 0:
        w["pts"] = [(n, s + add if i else 0.0) for i, (n, s) in enumerate(w["pts"])]
        for i, t in enumerate(sp): t.update(s0=t["s0"] + add if i else 0.0, s1=t["s1"] + add)
    else:
        w["pts"][-1] = (w["pts"][-1][0], w["line"].length); sp[-1]["s1"] = w["line"].length
    for t in sp: t["brace"] = True
    return True


def _wing(site, o, w, start, limit):
    """More piles at a free wall end. The cut beside the wall leaves an upright face behind the wall end; the wing
    follows that face until the ground is level, plus an overlap. If there is no face the wall runs on by the overlap."""
    L = w["line"]
    s = 0 if start else L.length
    (ex, ey), n = _normal(L, s, w["side"])
    a, b = L.interpolate(.6 if start else L.length - .6), Point(ex, ey)
    u = ((b.x - a.x) / a.distance(b), (b.y - a.y) / a.distance(b))
    d = (-n[0], -n[1])
    st = np.arange(0, 14, .1)
    h = site.egl - o.level(ex + d[0] * st + u[0] * .3, ey + d[1] * st + u[1] * .3)
    fall = h - np.r_[h[5:], np.full(5, h[-1])]                # drop over the next 0.5 m
    up = np.nonzero((h < .1) | ((h < .7) & (fall < .05)))[0]  # level ground, or the shallow top of another slope
    face = float(st[up[0]]) if len(up) else float(st[-1])
    if face < .4: face, d = 0.0, u
    want = face + site.q["end_overlap"]
    room = limit.buffer(.02)
    got = 0.0
    while got < want - 1e-6 and room.contains(Point(ex + d[0] * (got + .05), ey + d[1] * (got + .05))): got += .05
    name = w["pts"][0 if start else -1][0]
    if got < face - .3: o.remarks.append(f"The wing at {name} stops at the boundary with {h[min(int(got / .1), len(h) - 1)]:.1f} m still retained.")
    elif got < want - .3: o.remarks.append(f"There is no room inside the boundary for the {site.q['end_overlap']:g} m overlap beyond the cut at {name}.")
    if got < .4: return
    cut = [0.0]
    deep = np.nonzero(h < 2.5)[0]
    if face and h[0] > 3 and .8 < st[deep[0]] < got - .8: cut.append(float(st[deep[0]]))     # step the toe where the height drops
    cut.append(got)
    q = [(ex + d[0] * c, ey + d[1] * c) for c in cut]
    P = [(f"{name}{'ABC'[i]}", c) for i, c in enumerate(cut[1:])]
    new = [{"type": "W", "s0": c0, "s1": c1, "from": m0, "to": m1, "inline": not face} for c0, c1, m0, m1 in zip(cut, cut[1:], [name] + [p[0] for p in P], [p[0] for p in P])]
    c = list(L.coords)
    main = w["spans"][0 if start else -1]
    if len(cut) > 2 and site.layers(main["type"]): new[0].update({"type": "WS", "brace": main.get("brace", False)})
    if start:
        w["line"] = LineString(q[:0:-1] + c)
        w["pts"] = [(m, got - e) for m, e in P[::-1]] + [(m, e + got) for m, e in w["pts"]]
        for t in w["spans"]: t.update(s0=t["s0"] + got, s1=t["s1"] + got)
        w["spans"] = [dict(t, s0=got - t["s1"], s1=got - t["s0"], **{"from": t["to"], "to": t["from"]}) for t in new[::-1]] + w["spans"]
    else:
        T = L.length
        w["line"] = LineString(c + q[1:])
        w["pts"] = w["pts"] + [(m, T + e) for m, e in P]
        w["spans"] = w["spans"] + [dict(t, s0=T + t["s0"], s1=T + t["s1"]) for t in new]


def make(site):
    fixed = _fixed_wall(site) if site.line else None
    allland = unary_union([site.b] + [a["poly"].buffer(.02) for a in site.land])
    agreed = unary_union([site.b] + [a["poly"].buffer(.02) for a in site.land if a.get("borrow") == "agreed"])
    if agreed.geom_type != "Polygon": agreed = max(agreed.geoms, key=lambda g: g.area)
    opts = []
    for key, title, limit in (("A", "Pile wall on every side where the slope would leave the site", site.b),
                              ("B", f"Open cut at not more than {site.a:g} degrees on every side, on borrowed land", None),
                              ("C", "Open cut on the agreed land, pile wall on the other side", agreed),
                              ("D", "As option A, with corner struts and cross struts from wall to wall", site.b)):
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
        if key == "D":
            box = [_box(site, w, limit) for w in walls if not w.get("fixed")]
        for w in walls: w["runs"] = []
        o = Option(site, key, title, limit, walls)
        for w in walls:                      # floor carried to the wall face where the wall is offset from the cap
            if w.get("fixed"): continue
            strip = w["line"].buffer(w["side"] * (site.q["wall_offset"] + .1), single_sided=True, join_style=2)
            for c in site.caps:
                g = strip.intersection(c["poly"].buffer(site.q["wall_offset"] + .1, join_style=2))
                if g.area > .1: o.flat.append((g, c["fl"]))
        for w in walls:
            for start in (True, False): _wing(site, o, w, start, limit)
        for w in walls:
            st, face, low = _runs(site, o, w)
            w["profile"] = (st, face)
            for sp in w["spans"]:
                i = (st >= sp["s0"] - .01) & (st <= sp["s1"] + .01)
                H = site.egl - low[i].min()
                lim = site.q["wing_max_height"] if sp["type"][0] == "W" else next(t["max_height"] for t in site.types if t["type"] == sp["type"])
                line = shapely.ops.substring(w["line"], sp["s0"], sp["s1"])
                r = dict(sp, line=line, fel=round(float(low[i].min()), 3), h=round(float(H), 2), over=H > lim + .05, wall=w["name"], length=sp["s1"] - sp["s0"])
                if site.layers(r["type"]) and not r.get("brace"):
                    reach = (site.d["berm_level"] - r["fel"]) / site.t + .5
                    r["zone"] = line.buffer(w["side"] * reach, single_sided=True, join_style=2)
                w["runs"].append(r)
            if key == "D":
                for a, b in zip(w["runs"], w["runs"][1:]):
                    if "W" not in a["type"] + b["type"] and not (site.layers(a["type"]) or site.layers(b["type"])) and min(a["length"], b["length"]) > 2 and 60 <= _corner(w, a, b) <= 120: a["corner"] = b["corner"] = True
            for r in w["runs"]: _design(site, o, w, r)
            for a, b in list(zip(w["runs"], w["runs"][1:])) + list(zip(w["runs"][1:], w["runs"])):
                if b.get("inline"): b["toe"] = min(a["toe"], b["toe"]); b["section"] = a["section"]; b["toe_alt"] = [(n, min(x, y)) for (n, x), (_, y) in zip(a["toe_alt"], b["toe_alt"])]
        o.runs = [r for w in o.walls for r in w["runs"]]
        if key == "D" and not any(r.get("brace") or r.get("corner") for r in o.runs): continue
        layout_struts(site, o)
        if key == "D": brace_struts(site, o)
        size_struts(o)
        o.cuts = cut_levels(site, o)
        scen.stage(site, o)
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
    runs = o.runs
    o.length = sum(r["length"] for r in runs)
    o.steel = sum(r["length"] * (site.egl - r["toe"]) * next(s[1] for s in calc.SHEET if s[0] == r["section"]) / 1000 for r in runs)
    b = {l["borrow"] for l in o.land}
    o.status = "Not feasible" if "no" in b else "Needs further design" if o.clash or any(r["over"] or r["util"] > 1 for r in runs) or any(t["section"] == "ABOVE LIST" for t in o.struts) or o.unmet else "Subject to consent" if b - {"agreed"} else "Feasible"


def _members(st):
    """Centre lines of one strut set as LineStrings."""
    return [LineString([a, b]) for a, b, _ in st["members"]]


def _corner(w, r0, r1):
    """Turn at the joint of two strutted lengths, in degrees; positive where the struts would converge."""
    a, b = r0["line"], r1["line"]
    d0, d1 = min(1, a.length / 2), min(1, b.length / 2)      # over a metre: line ends can hold near-duplicate points
    p, q, g, h = a.interpolate(a.length - d0), a.interpolate(a.length), b.interpolate(0), b.interpolate(d1)
    u, v = (q.x - p.x, q.y - p.y), (h.x - g.x, h.y - g.y)
    return math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])) * w["side"]


def layout_struts(site, o):
    """Struts from the waling to the partial cap cast in stage 1.

    Straight lengths: main strut MS square to the wall with two splays KS. Where the wall turns towards the excavation,
    square struts from both walls would cross, so each corner gets one diagonal strut DS on the bisector, with splays to
    both walings, bearing on a chamfer of the partial cap. Each corner strut takes the wall near the corner, and the
    square struts start beyond that length.
    """
    caps = unary_union([c["poly"] for c in site.caps if c["top"]])
    o.cast, o.struts = caps, []
    zones = [r["zone"] for r in o.runs if "zone" in r]
    if not zones: return
    o.cast = caps.difference(unary_union(zones))
    MS = lambda r: "zone" in r and r["type"] != "WS"        # the waling carries the first length of a wing round the corner
    big = site.q["main_strut_spacing"]
    cmax = 5.0
    chamfer = []
    for w in o.walls:
        rs = w["runs"]
        turn = [i for i in range(len(rs) - 1) if MS(rs[i]) and MS(rs[i + 1]) and _corner(w, rs[i], rs[i + 1]) > 30]
        used = {i: [0.0, 0.0] for i in range(len(rs))}
        for i in turn:
            r0, r1 = rs[i], rs[i + 1]
            # a length with a corner at both ends is shared
            c = min(r0["length"] / (2 if i - 1 in turn else 1), r1["length"] / (2 if i + 1 in turn else 1), cmax)
            cov = [r["length"] if not both and r["length"] - c < 2.5 else c for r, both in ((r0, i - 1 in turn), (r1, i + 1 in turn))]
            # the diagonal crosses in front of a longer wall, so its square struts start at least 4 m from the corner
            cov = [max(q, 4.0) if r["length"] - q > 6 else q for q, r in zip(cov, (r0, r1))]
            used[i][1], used[i + 1][0] = cov
            P = r1["line"].coords[0]
            n0, n1 = (_square(w, r["s0"] + r["length"] / 2) for r in (r0, r1))
            v = (n0[0] + n1[0], n0[1] + n1[1]); k = math.hypot(*v); v = (v[0] / k, v[1] / k)
            hit = LineString([P, (P[0] + v[0] * 20, P[1] + v[1] * 20)]).intersection(o.cast)
            if hit.is_empty: o.clash.append(f"no partial cap in line with the corner at {r0['to']}"); continue
            L = Point(P).distance(hit) + .35
            end = (P[0] + v[0] * L, P[1] + v[1] * L)
            m = [(P, end, "DS")]
            cs = max(v[0] * n0[0] + v[1] * n0[1], .3)      # square distance from the wall per metre of diagonal
            for j, (side, q, sg) in enumerate(((r0, cov[0], -1), (r1, cov[1], 1))):
                for f in ((.4, .8) if max(cov) > 3.5 else (.65,)):
                    t = w["line"].interpolate(r1["s0"] + sg * f * q)
                    d = min((f * max(cov) + .2) / cs, L - .9)
                    m.append(((t.x, t.y), (P[0] + v[0] * d, P[1] + v[1] * d), "KS"))
            # both walings loaded as the heavier side; any difference goes along the waling as a thrust
            F = calc.F_STRUCT * 2 * cs * max(r0["T"] * cov[0], r1["T"] * cov[1])
            o.struts.append(dict(kind="DS", at=r0["to"], members=m, N=F, L=L, takes=sum(cov)))
            p = (-v[1], v[0])
            c0, c1 = (end[0] + p[0], end[1] + p[1]), (end[0] - p[0], end[1] - p[1])
            chamfer.append(Polygon([c0, c1, (c1[0] - v[0], c1[1] - v[1]), (c0[0] - v[0], c0[1] - v[1])]))
        for i, r in enumerate(rs):
            if not MS(r): continue
            a, b = used[i]
            M = r["length"] - a - b
            if M < 1.2: continue
            n = max(1, math.ceil(M / big - .05))
            for j in range(n):
                s = r["s0"] + a + M * (j + .5) / n
                p, v = _normal(w["line"], s, w["side"])
                hit = LineString([p, (p[0] + v[0] * 14, p[1] + v[1] * 14)]).intersection(o.cast)
                if hit.is_empty:
                    q = shapely.shortest_line(Point(p), o.cast).coords[1]
                    L = math.dist(p, q); v = ((q[0] - p[0]) / L, (q[1] - p[1]) / L)
                else: L = Point(p).distance(hit)
                k = (p[0] + v[0] * L * .5, p[1] + v[1] * L * .5)
                m = [(p, (p[0] + v[0] * L, p[1] + v[1] * L), "MS")]
                h = min(site.q["waling_span"], M / n * .42)
                for d in (-h, h):
                    t = w["line"].interpolate(s + d)
                    m.append(((t.x, t.y), k, "KS"))
                sq = abs(v[0] * _normal(w["line"], s, w["side"])[1][0] + v[1] * _normal(w["line"], s, w["side"])[1][1])
                o.struts.append(dict(kind="MS", at=f"{r['from']}-{r['to']}", members=m, N=calc.F_STRUCT * r["T"] * M / n / max(sq, .5), L=L, takes=M / n))
    if chamfer: o.cast = o.cast.difference(unary_union(chamfer))
    if o.cast.geom_type != "Polygon": o.cast = shapely.MultiPolygon([g for g in o.cast.geoms if g.geom_type == "Polygon" and g.area > .5])


def size_struts(o):
    count = {}
    for t in o.struts:
        count[t["kind"]] = count.get(t["kind"], 0) + 1
        t["id"] = f"{t['kind']}{count[t['kind']]}"
        m = next((x for x in calc.STRUT if x[1] * calc._pc(t["L"] * 100 / x[2], 345) / 10 * .85 >= t["N"]), None)
        t["section"] = m[0] if m else "ABOVE LIST"
    o.clash += clashes(o)


def brace_struts(site, o):
    """Wall-to-wall struts of option D at site.brace: corner struts CS between walls that meet near 90 degrees, cross
    struts XS between parallel side walls. The force is the larger of what its two ends collect."""
    o.brace = dict(level=site.brace, waling=[], shear=None)
    for w in o.walls:
        rs = w["runs"]
        feet = {i: [] for i in range(len(rs))}
        sets = []
        def strut(kind, i, a, j, b, at):
            p, q = w["line"].interpolate(a), w["line"].interpolate(b)
            L = p.distance(q)
            v = ((q.x - p.x) / L, (q.y - p.y) / L)
            sin = [abs(v[0] * n[0] + v[1] * n[1]) for n in (_square(w, a), _square(w, b))]
            t = dict(kind=kind, at=at, members=[((p.x, p.y), (q.x, q.y), kind)], L=L, level=site.brace, N=0, takes=0)
            feet[i].append((a, t, sin[0])); feet[j].append((b, t, sin[1])); sets.append(t)
        for i in range(len(rs) - 1):
            a, b = rs[i], rs[i + 1]
            if not (60 <= _corner(w, a, b) <= 120): continue
            both = a.get("brace") and b.get("brace")
            if both:
                side = min(a["length"], b["length"], max(a["length"], b["length"]) / 2)
                legs = [side * .35, side * .7] if side > 4 else [side * .6]
            elif a.get("corner") and b.get("corner"): legs = [min(3.5, .8 * min(a["length"], b["length"]))]
            else: continue
            for g in legs: strut("CS", i, a["s1"] - g, i + 1, b["s0"] + g, a["to"])
        for i in range(len(rs) - 2):
            a, m, b = rs[i:i + 3]
            if not all(x.get("brace") and x["type"] != "WS" for x in (a, m, b)): continue
            g = .9 * min(a["length"], b["length"])
            strut("XS", i, a["s1"] - g, i + 2, b["s0"] + g, f"{a['from']}-{b['to']}")
            # the end wall's load leaves the open box as shear along the two side walls
            case = site.d["soil_cases"][0]["strata"]
            tan = lambda l: math.tan(math.radians(l["phi"] * 2 / 3)) * math.tan(math.pi / 4 - math.radians(l["phi"]) / 2) ** 2
            def sig(top, z):
                v = sum(l["gamma"] * max(min(top, site.egl - l["depth"]) - max(z, site.egl - (case[k + 1]["depth"] if k + 1 < len(case) else 99)), 0) for k, l in enumerate(case))
                return max(v - calc.GW * max(min(site.d["groundwater_level"], top) - z, 0), 0)
            def hold(toe=None):
                Q = 0.0
                for r in (a, b):
                    for z in np.arange(r["toe"] if toe is None else toe, site.egl, .1):
                        l = [l for l in case if site.egl - l["depth"] >= z][-1]
                        Q += tan(l) * .1 * r["length"] * (sig(site.egl, z) + (sig(r["fel"], z) if z < r["fel"] else 0))
                return Q
            push = m["T"] * m["length"] + sum(r["T"] * r["length"] for r in rs if r["type"] == "WS")
            while hold() < 1.5 * push and a["toe"] > a["fel"] - 14: a["toe"] = b["toe"] = min(a["toe"], b["toe"]) - site.q["toe_step"]
            o.brace["shear"] = float(hold() / push)
            main = case
            for k, c in enumerate(site.d["soil_cases"][1:]):          # the same rule for the other soil cases
                case, z = c["strata"], min(a["toe_alt"][k][1], b["toe_alt"][k][1])
                p_k = push * m["cases"][k + 1]["T"] / m["cases"][0]["T"]
                while hold(z) < 1.5 * p_k and z > a["fel"] - 14: z -= site.q["toe_step"]
                a["toe_alt"][k] = b["toe_alt"][k] = (c["name"], z)
            case = main
            a["governs"] = b["governs"] = "friction along the side walls"
            if o.brace["shear"] < 1.5: o.clash.append(f"the side walls cannot hold the load from {m['from']}-{m['to']} by friction")
        for i, f in feet.items():
            if not f: continue
            r, f = rs[i], sorted(f, key=lambda x: x[0])
            box = r.get("brace")
            T = r["T"] if box else r["Tc"]
            s = [x[0] for x in f]
            M = max(([(b - a) ** 2 / 8 for a, b in zip(s, s[1:])] if box else [min(a - r["s0"], r["s1"] - a) ** 2 / 2 for a in s]) + ([(s[0] - r["s0"]) ** 2 / 2, (r["s1"] - s[-1]) ** 2 / 2] if box and i in (0, len(rs) - 1) else []) + [2.0 ** 2 / 8]) * calc.F_STRUCT * T
            for k, (a, t, sin) in enumerate(f):
                if box: lo, hi = (s[k - 1] + a) / 2 if k else r["s0"], (s[k + 1] + a) / 2 if k + 1 < len(s) else r["s1"]
                else: lo, hi = 0, 2 * min(a - r["s0"], r["s1"] - a)
                t["takes"] = max(t["takes"], hi - lo)
                t["N"] = max(t["N"], calc.F_STRUCT * T * (hi - lo) / sin)
            m = next((x for x in calc.WALING if x[2] * 345 / 1000 >= M), None)
            o.brace["waling"].append(dict(at=f"{r['from']}-{r['to']}", M=round(M), section=m[0] if m else "ABOVE LIST", length=r["length"] if box else 2 * max(min(a - r["s0"], r["s1"] - a) for a in s)))
            if not m: o.clash.append(f"waling {r['from']}-{r['to']} is overstressed")
        o.struts += sets


def _square(w, s): return _normal(w["line"], s, w["side"])[1]


def clashes(o, gap=.5):
    """Pairs of strut sets closer than `gap` (centre lines), and struts that cross a wall."""
    out = []
    for i, a in enumerate(o.struts):
        A = unary_union(_members(a))
        for b in o.struts[i + 1:]:
            if A.distance(unary_union(_members(b))) < gap: out.append(f"{a['id']} with {b['id']}")
        for w in o.walls:
            for l in _members(a):
                x = l.intersection(w["line"])
                if not x.is_empty and any(min(Point(q).distance(Point(e)) for e in l.coords) > .05 for g in getattr(x, "geoms", [x]) for q in g.coords): out.append(f"{a['id']} with {w['name']}")
    return out


def cut_levels(site, o, step=.25):
    """Open cut extent of every floor level: the ground cut back at the slope angle from that floor up to the next floor,
    or up to the platform. Each point of the excavation belongs to one cut only, the one that sets its level. Returns, deepest first, dict(fl, names, toe, area, up)."""
    import contourpy
    x0, y0, x1, y1 = o.crest.buffer(2).bounds
    x, y = np.arange(x0, x1, step), np.arange(y0, y1, step)
    X, Y = np.meshgrid(x, y)
    P = shapely.points(X.ravel(), Y.ravel())
    floors = [(c["fl"], c["poly"]) for c in site.caps] + [(fl, g) for g, fl in o.flat]
    levels = sorted({f for f, _ in floors})
    toe = {f: unary_union([g for h, g in floors if h == f]) for f in levels}
    z = {f: f + shapely.distance(P, toe[f]) * site.tan(f) for f in levels}
    for g, caps in o.extra:
        i = shapely.intersects(P, g)
        for f in levels:
            if f not in {c["fl"] for c in caps}: z[f][i] = 99
    out = []
    for i, f in enumerate(levels):
        up = np.min([z[h] for h in levels if h != f] + [np.full(len(P), site.egl)], axis=0)
        lines = contourpy.contour_generator(x, y, (up - z[f]).reshape(X.shape)).lines(0.0)
        rings = [Polygon(l) for l in lines if len(l) > 3]
        area = Polygon()
        for g in sorted((g.buffer(0) for g in rings), key=lambda g: -g.area): area = area.symmetric_difference(g)
        area = area.intersection(o.crest)
        area = unary_union([g for g in getattr(area, "geoms", [area]) if g.geom_type == "Polygon" and g.area > 1]).buffer(.02).buffer(-.02)
        parts = []
        for g in sorted(getattr(area, "geoms", [area]), key=lambda g: -g.centroid.y):
            parts.append(dict(names=[c["name"] for c in site.caps if c["fl"] == f and c["poly"].intersection(g).area > 1], area=g.simplify(.04)))
        out.append(dict(fl=f, toe=toe[f], area=area.simplify(.04), parts=parts, up=levels[i + 1:] + [site.egl]))
    return out


def crest_level(site, cut, x, y):
    """Level where the cut of one floor meets the next floor, slope or platform."""
    return round(min(cut["fl"] + cut["toe"].distance(Point(x, y)) * site.tan(cut["fl"]), site.egl), 3)


def slopes(site):
    """Per floor level: level, angle used, FoS at that angle for each soil case, FoS at the angle cap (design case)."""
    out = []
    for fl in sorted({c["fl"] for c in site.caps}, reverse=True):
        row = [fl, site.fos[fl]["angle"]]
        for case in site.d["soil_cases"]:
            s = _calc_site(site, case, fl, 0, 0)
            s.gwl = _gwl(site, fl)
            row.append(round(calc.bishop(s, row[1], site.egl - fl, fl), 2))
        out.append(row + [site.fos[fl]["fos_at_limit"]])
    return out


def monitor(site, o):
    """Instruments: [(code, name, x, y)]. GS ground settlement, US service settlement, SP standpipe or piezometer,
    IN inclinometer in the wall, WT wall top survey point."""
    out = []
    def add(code, pts):
        for p in pts: out.append((code, f"{code}{sum(q[0] == code for q in out) + 1}", float(p[0]), float(p[1])))
    ring = o.crest.union(unary_union([w["line"].buffer(.3) for w in o.walls]) if o.walls else Polygon()).buffer(2, join_style=2).simplify(.5)
    g = max(getattr(ring, "geoms", [ring]), key=lambda p: p.area).exterior
    n = max(6, math.ceil(g.length / 20))
    add("GS", [g.interpolate((i + .5) / n, normalized=True).coords[0] for i in range(n)])
    far = max(getattr(ring, "geoms", [ring]), key=lambda p: p.area).buffer(1.5, join_style=2).exterior
    add("SP", [far.interpolate((i + .25) / 6, normalized=True).coords[0] for i in range(6)])
    H = site.egl - min(c["fl"] for c in site.caps)
    for u in site.util:
        q = u["geom"].intersection(ring.buffer(3 * H))
        for q in getattr(q, "geoms", [q]):
            if q.geom_type == "LineString" and q.length > 5:
                m = max(2, math.ceil(q.length / 20))
                add("US", [q.interpolate((i + .5) / m, normalized=True).coords[0] for i in range(m)])
    for w in o.walls:
        L = w["line"].length
        big = sorted((r for r in w["runs"] if r["type"][0] != "W"), key=lambda r: -r["h"] * 100 - r["length"])[:2 if L > 60 else 1]
        add("IN", [w["line"].interpolate((r["s0"] + r["s1"]) / 2 + min(3, r["length"] / 4)).coords[0] for r in big])
        m = max(2, math.ceil(L / 15))
        add("WT", [w["line"].interpolate((i + .5) * L / m).coords[0] for i in range(m)])
    return out


if __name__ == "__main__":
    from els_stage_draw import main
    main(sys.argv[1:], __doc__)
