"""Sheets for els_stage.py: layout, wall elevations with the F.E.L. profile, sections, and construction stages."""
import json
import math
import os

import numpy as np
import shapely
import shapely.affinity
import shapely.ops
from ezdxf.enums import TextEntityAlignment as TA
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

import els_calc as calc
import els_scenario as scen
import els_draw as draw
import els_stage as S

lv = lambda z, n=3: f"{z:+.{n}f}"
KIND = {"GS": ("Ground settlement marker", "Level survey"), "US": ("Settlement marker on a service", "Level survey"), "SP": ("Standpipe or piezometer", "Water level"),
        "IN": ("Inclinometer in the sheet pile wall", "Deflected shape"), "WT": ("Survey point on the wall top", "Line and level")}
CUTCOL = [94, 200, 32, 140, 12]      # one colour for each floor level, deepest first
WALLCOL = {0: 6, 1: 5, 2: 30}


def _col(site, r): return 14 if r["type"][0] == "W" else WALLCOL[site.layers(r["type"])]


def _strut_level(site, r): return site.brace if r.get("brace") else site.d["strut_level"]


def _polys(g, a=.5): return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > a]


def _cap_levels(site):
    """Outline of every floor level with deeper floors taken out."""
    out = []
    for c in sorted(site.caps, key=lambda c: c["fl"]):
        g = c["poly"]
        for q in out: g = g.difference(q[1])
        out.append((c, g))
    return out


def _cut_lines(site, o, cut):
    """Top edge of the cut of one floor level: the outline of its extent, less the lower edge and the wall face."""
    if "lines" in cut: return cut["lines"]
    low = [c["area"].buffer(.3) for c in o.cuts if c["fl"] < cut["fl"]]      # a shared line belongs to the deeper cut
    keep = cut["area"].boundary.difference(unary_union([cut["toe"].buffer(.3)] + low))
    if o.walls: keep = keep.difference(unary_union([w["line"].buffer(.45) for w in o.walls]))
    g = shapely.ops.linemerge(keep) if keep.geom_type == "MultiLineString" else keep
    cut["lines"] = [l for l in getattr(g, "geoms", [g]) if l.geom_type == "LineString" and l.length > .5]
    return cut["lines"]


def cut_points(o):
    """Setting-out points of each cut extent: [(cut, [(number, x, y)])]. Number is the level index and a count."""
    out, seen = [], []
    for i, c in enumerate(o.cuts):
        pts = [q for p in sorted(_polys(c["area"], 5), key=lambda p: -p.area) for q in list(p.exterior.simplify(.5).coords)[:-1]]
        new = [q for q in pts if all(math.dist(q, z) > .8 for z in seen)]      # a corner shared with a deeper cut is listed there
        seen += new
        out.append((c, [(f"{'PQRSTUVW'[i]}{n}", x, y) for n, (x, y) in enumerate(new, 1)]))
    return out


def cut_rows(site, o):
    rows = [["Cut", "F.E.L. (mPD)", "Angle", "Pile cap / floor", "Cut up to (mPD)", "Slope on plan, max. (m)", "Extent (m2)"]]
    for i, c in enumerate(o.cuts):
        for p in c["parts"]:
            q = [a.interpolate(d) for l in _cut_lines(site, o, dict(fl=c["fl"], toe=c["toe"], area=p["area"])) for a in [l] for d in np.arange(0, l.length, .5)]
            z = [S.crest_level(site, c, a.x, a.y) for a in q]
            tops = [lv(u) for u in c["up"] if any(abs(v - u) < .06 for v in z)]
            rows.append(["PQRSTUVW"[i], lv(c["fl"]), f"{next((q['a'] for q in site.caps if q['fl'] == c['fl']), site.a):g} deg", ", ".join(p["names"]) or "Level strip at the wall", " / ".join(tops) or "Wall", f"{max([a.distance(c['toe']) for a in q] or [0]):.2f}", f"{p['area'].area:.0f}"])
    return rows


def plan(M, site, o, stage=2, detail=True, off=(0, 0), cuts=False):
    """cuts shades and labels the cut extent of each floor level. stage 1, 2 or 3; off moves a copy of the plan within model space."""
    T = lambda g: shapely.affinity.translate(g, *off)
    sh = lambda g, *a, **k: M.shape(T(g), *a, **k)
    tx = lambda x, y, *a, **k: M.text(x + off[0], y + off[1], *a, **k)
    for a in site.land:
        sh(a["poly"], "ELS-LAND")
        if detail:
            lines = unary_union([q["geom"].buffer(5 * M.k) for q in site.util + site.sec] + [site.b.buffer(3 * M.k), o.out.buffer(M.k)] + [w["line"].buffer(10 * M.k) for w in o.walls])
            free = _polys(a["poly"].difference(lines), 0)
            if free:
                # the widest place for a level label
                half = draw.width(a["name"], 2) * M.k / 2
                x0, y0, x1, y1 = a["poly"].bounds
                spots = [(x, y) for x in np.arange(x0, x1, 2) for y in np.arange(y0, y1, 1) if any(g.contains(box(x - half, y - 1.2 * M.k, x + half, y + 1.2 * M.k)) for g in free)]
                mid = (site.b.centroid.x, site.b.centroid.y)
                c = min(spots, key=lambda q: math.dist(q, mid)) if spots else (free[0].representative_point().x, free[0].representative_point().y)
                tx(*c, a["name"], 2)
    M.hatch(T(o.out), "ELS-OUTSIDE", "ANSI31", 3, 1)
    sh(site.b, "ELS-BOUNDARY")
    for u in site.util:
        sh(u["geom"], "ELS-UTILITY")
        if detail:
            i = u["geom"].interpolate(.55 if "MAIN" in u["name"] else .3, normalized=True)
            j = u["geom"].interpolate(.6 if "MAIN" in u["name"] else .35, normalized=True)
            a = math.degrees(math.atan2(j.y - i.y, j.x - i.x))
            if a > 90 or a <= -90: a += 180
            tx(i.x - 2 * M.k * math.sin(math.radians(a)), i.y + 2 * M.k * math.cos(math.radians(a)), u["name"], 1.8, rot=a, layer="ELS-UTILITY")
    sh(o.crest, "ELS-CUT")
    if stage < 3:
        for i, c in enumerate(o.cuts):
            col = CUTCOL[i % len(CUTCOL)]
            if cuts: M.hatch(T(c["area"].difference(c["toe"])), "ELS-CUT", "ANSI31" if i % 2 else "ANSI37", 4, col)
            for l in _cut_lines(site, o, c):
                sh(l, "ELS-CUT", color=col, lineweight=35)
                # slope ticks from the top edge towards the floor
                for n in range(int(l.length / (4 * M.k))):
                    a = l.interpolate(n * 4 * M.k)
                    b = shapely.shortest_line(a, c["toe"]).coords[1]
                    f = .5 if n % 2 else .22
                    if a.distance(Point(b)) > .5: M.poly([(a.x + off[0], a.y + off[1]), (a.x + (b[0] - a.x) * f + off[0], a.y + (b[1] - a.y) * f + off[1])], "ELS-CUT", lineweight=13, color=col)
    lev = _cap_levels(site)
    zones = unary_union([r["zone"] for r in o.runs if "zone" in r] or [Polygon()])
    for c, g in lev:
        if stage == 3 and not c["top"]: continue
        sh(g, "ELS-CAP", lineweight=35 if c["top"] else 18, color=5 if c["top"] else 8)
    if stage < 3:
        caps = unary_union([g for c, g in lev if c["top"]])
        if cuts: pass
        elif stage == 1:
            M.hatch(T(o.cast), "ELS-CAP", "ANSI31", 6, 5)
            M.hatch(T(zones.intersection(o.crest)), "ELS-CUT", "ANSI37", 4, 30)
        elif not detail:
            M.hatch(T(caps), "ELS-CAP", "ANSI31", 6, 5)
        for c, g in lev:
            p = max(_polys(g), key=lambda q: q.area)
            busy = unary_union([Point(q).buffer(5 * M.k) for z in site.sec for q in (z["geom"].coords[0], z["geom"].coords[-1])] or [Polygon()])
            q = shapely.maximum_inscribed_circle(max(_polys(p.difference(busy), 0), key=lambda g: g.area)).coords[0]
            mm = 2.6 if detail else 2.2
            tx(q[0], q[1], lv(c["fl"]), mm)
            w = draw.width(lv(c["fl"]), mm) * M.k * .62 + 1 * M.k
            M.m.add_ellipse((q[0] + off[0], q[1] + off[1]), (w, 0), .5, dxfattribs={"layer": "ELS-DIM"})
    else:
        caps = unary_union([g for c, g in lev if c["top"]])
        M.hatch(T(o.crest.difference(caps)), "ELS-GROUND", "DOTS", 5, 32)
        M.hatch(T(caps), "ELS-CAP", "ANSI37", 8, 5)
        for z in sorted({c["backfill"] for c in site.caps}):
            for p in _polys(unary_union([c["poly"] for c in site.caps if c["top"] and c["backfill"] == z]), 50):
                q = shapely.maximum_inscribed_circle(p).coords[0]
                tx(q[0], q[1], "FILL " + lv(z, 2), 2.4)
        for p in _polys(o.crest.difference(caps), 200):
            q = shapely.maximum_inscribed_circle(p).coords[0]
            tx(q[0], q[1], "FILL " + lv(site.d["backfill_level"], 2), 2.4)
    if stage < 3 or detail:
        for w in o.walls:
            for r in w["runs"]:
                M.poly(list(T(r["line"]).coords), "ELS-WALL", color=_col(site, r), const_width=.8 * M.k)
        if stage < 3:
            for t in o.struts:
                if stage == 1 and "level" not in t: continue      # struts onto the partial cap go in at stage 2
                for n, (a, b, k) in enumerate(t["members"]): M.poly([(a[0] + off[0], a[1] + off[1]), (b[0] + off[0], b[1] + off[1])], "ELS-STRUT", lineweight=25 if n else 50)
                if detail:
                    a, b, _ = t["members"][0]
                    L = math.dist(a, b) / (2.4 if t["kind"] == "DS" else 1)
                    if "level" in t:         # wall to wall: label beside the middle of the strut
                        M.text((a[0] + b[0]) / 2 - (b[1] - a[1]) / L * 1.6 * M.k, (a[1] + b[1]) / 2 + (b[0] - a[0]) / L * 1.6 * M.k, t["id"], 1.6, layer="ELS-STRUT")
                        continue
                    M.text(b[0] + (b[0] - a[0]) / L * 2.2 * M.k, b[1] + (b[1] - a[1]) / L * 2.4 * M.k, t["id"], 1.6, layer="ELS-STRUT")
            # face of the cap cast in stage 1, which the struts bear on
            if o.struts: sh(o.cast.boundary.intersection(unary_union([r["zone"] for r in o.runs if "zone" in r]).buffer(1)).difference(unary_union([c["poly"] for c in site.caps if c["top"]]).boundary.buffer(.05)), "ELS-CAP", linetype="DASHED", ltscale=2)
    if not detail: return
    for w in o.walls:
        for i, (n, s) in enumerate(w["pts"]):
            p, v = S._normal(w["line"], s, w["side"])
            M.m.add_circle(p, .9 * M.k, {"layer": "ELS-WALL", "lineweight": 13})
            far = 5.5 if any(r.get("inline") and n in (r["from"], r["to"]) and n[-1] in "ABC" for r in w["runs"]) else 3
            M.text(p[0] - v[0] * far * M.k, p[1] - v[1] * far * M.k, n, 1.8)
        # one label for each group of lengths of one type
        grp = []
        for r in w["runs"]:
            if r["type"][0] == "W": continue            # wings are named in the legend and the schedule
            if grp and (grp[-1][0]["type"] == r["type"]): grp[-1].append(r)
            else: grp.append([r])
        for g in grp:
            p, v = S._normal(w["line"], (g[0]["s0"] + g[-1]["s1"]) / 2, w["side"])
            u = S._normal(w["line"], (g[0]["s0"] + g[-1]["s1"]) / 2, 1)[1]
            a = math.degrees(math.atan2(-u[0], u[1]))
            if a > 90 or a <= -90: a += 180
            t = sorted({r["toe"] for r in g})
            s = f"TYPE {g[0]['type']}  TOE {lv(t[0], 1)}" + (f" TO {lv(t[-1], 1)}" if len(t) > 1 else "")
            M.text(p[0] - v[0] * 6.5 * M.k, p[1] - v[1] * 6.5 * M.k, s, 2, rot=a)
    for s in site.sec:
        g = s["geom"].intersection(o.crest.union(site.b).buffer(6))
        g = max(getattr(g, "geoms", [g]), key=lambda q: q.length)
        M.poly(list(g.coords), "ELS-DIM", linetype="DASHDOT", ltscale=8)
        for p in (g.coords[0], g.coords[-1]):
            M.m.add_circle(p, 3 * M.k, {"layer": "ELS-DIM"})
            M.text(p[0], p[1], s["name"], 3)


def crest_points(o):
    """Numbered corners of the open cut crest, arcs reduced to about 0.5 m."""
    pts = []
    for p in sorted(_polys(o.crest, 5), key=lambda p: -p.area):
        for x, y in list(p.exterior.simplify(.6).coords)[:-1]: pts.append((x, y))
    return pts


def wall_rows(site, o):
    alt = [k for k, _ in o.runs[0]["toe_alt"]]
    rows = [["Wall length", "Type", "Length (m)", "Wall top (mPD)", "F.E.L. at wall (mPD)", "Retained height (m)", "TOE LEVEL (mPD)", "Embed- ment (m)", "Pile length (m)", "Section"] + [f"Toe if {k}" for k in alt]]
    for r in o.runs:
        rows.append([f"{r['from']} to {r['to']}", r["type"], f"{r['length']:.1f}", lv(site.egl), lv(r["fel"]), f"{r['h']:.2f}", lv(r["toe"], 1), f"{r['fel'] - r['toe']:.1f}", f"{site.egl - r['toe']:.1f}", r["section"]] + [lv(z, 1) for _, z in r["toe_alt"]])
    return rows


def elevation(M, site, w, ox, oy):
    """Developed elevation of a wall, seen from the excavation. ox is chainage 0; oy is 0 mPD."""
    k = M.k
    P = lambda s, z: (ox + s, oy + z)
    L = w["line"].length
    toe = min(r["toe"] for r in w["runs"])
    for z in range(math.ceil(toe / 5) * 5, 11, 5):
        M.poly([P(-3, z), P(L + 3, z)], "ELS-SOIL")
        M.text(*P(-3 - 1 * k, z), lv(z, 1), 2.2, TA.MIDDLE_RIGHT)
    M.poly([P(-3, site.egl), P(L + 3, site.egl)], "ELS-GROUND")
    M.text(*P(L + 4, site.egl), f"PLATFORM {lv(site.egl)}", 2.2, TA.MIDDLE_LEFT)
    if site.d["groundwater_level"] < site.egl:
        M.poly([P(-3, site.d["groundwater_level"]), P(L + 3, site.d["groundwater_level"])], "ELS-WATER")
        M.text(*P(L + 4, site.d["groundwater_level"]), f"WATER {lv(site.d['groundwater_level'])}", 2.2, TA.MIDDLE_LEFT)
    for r in w["runs"]:
        col = _col(site, r)
        q = [P(r["s0"], site.egl), P(r["s1"], site.egl), P(r["s1"], r["toe"]), P(r["s0"], r["toe"])]
        M.hatch(Polygon(q), "ELS-WALL", "ANSI31", 10, col)
        M.poly(q, "ELS-WALL", True, color=col)
        if "zone" in r or r.get("brace"):
            z = _strut_level(site, r)
            M.poly([P(r["s0"], z), P(r["s1"], z)], "ELS-WALING", const_width=.7 * k)
            if r["length"] > 8: M.text(*P((r["s0"] + r["s1"]) / 2, z + 1.8 * k), f"W1 AND STRUTS AT {lv(z)}", 1.9)
        m = (r["s0"] + r["s1"]) / 2
        M.text(*P(m, r["toe"] - 2.5 * k), f"TOE {lv(r['toe'], 1)}", 2.4 if r["length"] > 5 else 1.8)
        if r["length"] > 5: M.text(*P(m, (r["toe"] + min(r["fel"], 4)) / 2), f"TYPE {r['type']}  {r['section']}", 2.4)
    st, f = w["profile"]
    M.poly([P(a, b) for a, b in zip(st, f)], "ELS-CUT", const_width=.6 * k, color=1)
    b0 = toe - 7 * k
    for n, s in w["pts"]:
        M.poly([P(s, site.egl), P(s, site.egl + 3 * k)], "ELS-DIM")
        M.text(*P(s, site.egl + (8 if any(r.get("inline") and n in (r["from"], r["to"]) and n[-1] in "ABC" for r in w["runs"]) else 5) * k), n, 2.2)
        i = int(np.argmin(abs(st - s)))
        M.poly([P(s, b0), P(s, b0 - 14 * k)], "ELS-DIM")
        M.text(*P(s, b0 - 2.5 * k), f"{s:.1f}", 1.7); M.text(*P(s, b0 - 6.5 * k), lv(f[i], 2), 1.7)
        z = [r["toe"] for r in w["runs"] if r["s0"] - .01 <= s <= r["s1"] + .01]
        M.text(*P(s, b0 - 10.5 * k), lv(min(z), 1), 1.7)
    for i, t in enumerate(("CHAINAGE (m)", "F.E.L. AT WALL (mPD)", "TOE LEVEL (mPD)")): M.text(*P(-2, b0 - (2.5 + 4 * i) * k), t, 1.8, TA.MIDDLE_RIGHT)


def section(M, site, o, s, ox, oy):
    """Section with ground, stage 1 berm, F.E.L. profile, cap, backfill and wall. Returns its length."""
    k = M.k
    g = s["geom"].intersection(o.crest.union(site.b).buffer(5))
    g = max(getattr(g, "geoms", [g]), key=lambda q: q.length)
    if g.coords[0][0] > g.coords[-1][0] + 1: g = LineString(list(g.coords)[::-1])
    n = int(g.length / .1)
    ss = np.linspace(0, g.length, n + 1)
    pt = np.array([g.interpolate(a).coords[0] for a in ss])
    z2, z1 = o.level(pt[:, 0], pt[:, 1]), o.level(pt[:, 0], pt[:, 1], 1)
    P = lambda a, z: (ox + a, oy + z)
    pts = shapely.points(pt[:, 0], pt[:, 1])
    top, fill, own = np.full(n + 1, -99.0), np.full(n + 1, float(site.d["backfill_level"])), np.full(n + 1, -1)
    for i, c in sorted(enumerate(site.caps), key=lambda q: -q[1]["fl"]):
        m = shapely.intersects(pts, c["poly"])
        own[m] = i
        if c["top"]: top[m], fill[m] = c["top"], c["backfill"]
    con = np.maximum(top, z2)
    dug = z2 < site.egl - .02
    for z in (0, 5, 10): 
        M.poly([P(-2, z), P(g.length + 2, z)], "ELS-SOIL")
        M.text(*P(-2.5, z), lv(z, 1), 2, TA.MIDDLE_RIGHT)
    M.poly([P(-2, site.egl), P(g.length + 2, site.egl)], "ELS-GROUND")
    def band(lo, hi, mask, layer, pat, gap, col):
        i = np.nonzero(np.diff(np.r_[0, mask.astype(int), 0]))[0]
        for a, b in zip(i[::2], i[1::2]):
            if b - a < 4: continue
            q = Polygon([P(ss[j], lo[j]) for j in range(a, b)] + [P(ss[j], hi[j]) for j in range(b - 1, a - 1, -1)]).buffer(0).simplify(.03)
            for x in _polys(q, .05): M.hatch(x, layer, pat, gap, col)
    band(con, fill, dug & (fill > con + .05), "ELS-GROUND", "DOTS", 4, 32)
    band(z2, top, top > z2 + .05, "ELS-CAP", "ANSI31", 4, 5)
    for a, b in zip(range(n), range(1, n + 1)):
        if (top[a] > -90) != (top[b] > -90) or (top[a] > -90 and abs(top[a] - top[b]) > .1):
            M.poly([P(ss[a], max(z2[a], min(top[a], 99)) if top[a] > -90 else z2[a]), P(ss[a], max(top[b], z2[b]))], "ELS-CAP")
    M.poly([(x, y) for x, y in LineString([P(a, z) for a, z in zip(ss, z1)]).simplify(.02).coords], "ELS-WALING", linetype="DASHED", ltscale=4)
    M.poly([(x, y) for x, y in LineString([P(a, z) for a, z in zip(ss, z2)]).simplify(.02).coords], "ELS-CUT", color=1, const_width=.45 * k)
    # level of each floor crossed
    i = 0
    while i <= n:
        j = i
        while j < n and own[j + 1] == own[i]: j += 1
        if own[i] >= 0 and ss[j] - ss[i] > 5:
            f = np.nonzero(abs(z2[i:j + 1] - site.caps[own[i]]["fl"]) < .01)[0]
            if len(f):
                a = ss[i + f[len(f) // 2]]
                M.text(*P(a, site.caps[own[i]]["fl"] - 2.6 * k), f"F.E.L. {lv(site.caps[own[i]]['fl'])}", 2)
        i = j + 1
    for z in (fill[top > -90] if (top > -90).any() else [])[:1]:
        a = ss[np.nonzero(top > -90)[0][len(np.nonzero(top > -90)[0]) // 2]]
        M.text(*P(a, site.egl + 2.2 * k), f"BACKFILL {lv(z, 2)}", 2)
    marks = []
    for w in o.walls:
        x = g.intersection(w["line"])
        for q in getattr(x, "geoms", [x]):
            if q.is_empty: continue
            a, b = g.project(Point(q.coords[0])), w["line"].project(Point(q.coords[0]))
            r = next(r for r in w["runs"] if r["s0"] - .01 <= b <= r["s1"] + .01)
            M.poly([P(a, site.egl), P(a, r["toe"])], "ELS-WALL", const_width=.9 * k, color=_col(site, r))
            right = a < g.length / 2
            M.text(*P(a + (2 if right else -2) * k, r["toe"] + 1.5 * k), f"TYPE {r['type']}, TOE {lv(r['toe'], 1)}", 2, TA.MIDDLE_LEFT if right else TA.MIDDLE_RIGHT)
            marks.append((a, f"WALL ({r['from']}-{r['to']})"))
            if "zone" in r:
                c = np.nonzero((top >= site.d["strut_level"]))[0]
                c = [j for j in c if o.cast.intersects(pts[j]) and abs(ss[j] - a) < 14]
                if c:
                    j = min(c, key=lambda j: abs(ss[j] - a))
                    M.poly([P(a, site.d["strut_level"]), P(ss[j], site.d["strut_level"])], "ELS-STRUT", const_width=.8 * k)
    for t in o.struts:                  # wall-to-wall struts cut by the section
        if "level" in t:
            q = g.intersection(LineString(t["members"][0][:2]))
            if not q.is_empty:
                a, z = g.project(Point(q.coords[0])), t["level"]
                M.poly([P(a - .15, z - .15), P(a + .15, z - .15), P(a + .15, z + .15), P(a - .15, z + .15)], "ELS-STRUT", True, lineweight=40)
    x = g.intersection(site.b.exterior)
    for q in getattr(x, "geoms", [x]):
        if not q.is_empty: marks.append((g.project(Point(q.coords[0])), "SITE BOUNDARY"))
    for u in site.util:
        q = g.intersection(u["geom"])
        if not q.is_empty: marks.append((g.project(Point(getattr(q, "geoms", [q])[0].coords[0])), u["name"]))
    marks.sort()
    last, row = -99, 0
    for a, t in marks:
        row = row + 1 if a - last < 30 * k else 0
        last = a
        h = site.egl + (5 + 3 * row) * k
        M.poly([P(a, site.egl), P(a, h - 1 * k)], "ELS-BOUNDARY" if "BOUND" in t else "ELS-DIM")
        r = a > g.length - 25 * k
        M.text(*P(a + (-.8 if r else .8) * k, h), t, 1.7, TA.MIDDLE_RIGHT if r else TA.MIDDLE_LEFT)
    return g.length


def _angles(site):
    low = sorted({(c["fl"], c["a"]) for c in site.caps if c["a"] < site.a})
    return "; ".join(f"{a:g} degrees from the {lv(f)} floor" for f, a in low) or "all floors"


def stage_text(site, o):
    d = site.d
    zone = [r for r in o.runs if "zone" in r]
    a = ["Set up monitoring and take initial readings. Lower the groundwater to 0.5 m below each floor before digging to it." if d["groundwater_level"] > min(c["fl"] for c in site.caps) else "Set up monitoring and take initial readings."]
    if o.walls: a.append(f"Install the sheet piles to the toe levels in the schedule ({o.length:.0f} m).")
    if o.land: a.append("Take possession of " + " and ".join(l["name"].title() for l in o.land) + " and locate the utilities by inspection pits.")
    a.append(f"Cut the slopes at {site.a:g} degrees at most ({_angles(site)}) and dig to the F.E.L. shown" + (f", leaving a berm from {lv(d['berm_level'], 2)} at the wall face in front of the Type {zone[0]['type']} wall." if zone else "."))
    if o.brace:
        a.append(f"Between the braced walls: dig to {lv(o.brace['level'] - .5, 2)}, fix the waling, corner struts CS and cross struts XS at {lv(o.brace['level'], 2)}, then dig to the F.E.L. No berm is needed there, and the cap is cast in one pour under the struts.")
    if o.walls: a += d.get("wall_notes", [])
    a.append("Cast the pile caps" + (" outside the berms." if zone else "."))
    b = []
    if zone:
        b += [f"Fix waling W1 and struts at {lv(d['strut_level'], 2)}, bearing on the cast pile cap." + (" At a turning corner fix the diagonal strut DS first, against the chamfer left in the cap." if any(t["kind"] == "DS" for t in o.struts) else ""), "Remove the berms and dig to the F.E.L. at the wall.", "Cast the rest of the pile cap."]
    else: b.append("No struts. Complete the caps and podium foundations, starting at the lowest floor.")
    c = [f"Backfill in compacted layers not thicker than 300 mm, bringing both sides of a cap up together."]
    if zone: c += [f"Stop at {lv(d['berm_level'], 2)} in front of the strutted wall. Remove the struts and waling only when the fill there is complete."]
    if o.brace: c.append(f"Between the braced walls, fill the gap beside the cap to {lv(o.brace['level'] - .5, 2)} before removing struts CS and XS.")
    c += ["Finish the fill at " + " and ".join(f"{lv(z, 2)} {'over the pile caps' if z != d['backfill_level'] else 'elsewhere'}" for z in sorted({q["backfill"] for q in site.caps})) + "."]
    if o.walls: c.append("Extract the sheet piles after backfilling and grout the voids, or cut them off below ground if extraction would disturb the utilities.")
    if any(l["borrow"] for l in o.land): c.append("Reinstate and hand back the land outside the boundary.")
    return a, b, c


def build(site, out, comments=()):
    opts = S.make(site)
    fos = S.slopes(site)
    d = site.d
    pre = d.get("drawing_prefix", "ELS")
    meta = dict(project=d.get("project", ""), address=d.get("address", ""), date=d.get("date", ""), rev=d.get("revision", "-"), rev_note=d.get("revision_note", "First draft for review"))
    os.makedirs(out, exist_ok=True)
    files, pdfs = [], []
    cases = [c["name"] for c in d["soil_cases"]]
    soil = "; ".join(f"{s['name'].lower()} from {s['depth']:g} m, {s['gamma']:g} kN/m3, phi' {s['phi']:g}, c' {s.get('c', 0):g}" for s in d["soil_cases"][0]["strata"])
    basis = [f"Design soil: {soil}. Design groundwater {lv(d['groundwater_level'], 1)}. Surcharge {d.get('surcharge', 10):g} kPa. " + d.get("notes", "These are assumptions: no ground investigation data was given."),
             "Toe levels: free-standing or propped wall, FoS 1.5 on passive resistance, 0.5 m unplanned excavation, 20% extra embedment without struts, rounded down to 0.5 m. Lower floors in front of the wall reduce the passive resistance.",
             "Design scenarios and factors of safety: GEO Publication No. 1/2023, Global Factor Method. The last sheet of each option lists every scenario with its result. Strut loads include 25% for arching (7.6.2).",
             "F.E.L. means final excavation level. Levels in mPD, coordinates in HK1980 Grid."]
    def finish(doc, name, sheets):
        p = os.path.join(out, name + ".dxf")
        doc.saveas(p)
        if doc.audit().has_errors: raise RuntimeError(name + ": DXF audit found errors")
        files.append(p); pdfs.append(p[:-4] + ".pdf")
        draw.to_pdf(doc, sheets, pdfs[-1])

    # comparison sheet
    doc = draw.new_doc()
    no = f"{pre}-00"
    sh = draw.Sheet(doc, meta, no, "COMPARISON OF ELS OPTIONS AND DESIGN BASIS", "NONE")
    y = 568
    sh.head(30, y, "COMPARISON OF OPTIONS", 5)
    n = lambda v, f=0: f"{v:,.{f}f}"
    y = sh.table(30, y - 10, [16, 112, 42, 32, 38, 42, 42, 42, 40, 40, 40][:11], [["Option", "Scheme", "Status", "Wall (m)", "Toe levels (mPD)", "Cut outside the site (m2)", "Farthest cut from boundary (m)", "Excavation (m3)", "Backfill (m3)", "Sheet pile (t)", "Struts"]] + [
        [o.key, o.title, o.status, n(o.length) if o.runs else "-", f"{lv(max(r['toe'] for r in o.runs), 1)} to {lv(min(r['toe'] for r in o.runs), 1)}" if o.runs else "-", n(o.out.area),
         n(max([l["reach"] for l in o.land] or [0]), 1), n(o.vol, 0), n(o.fill, 0), n(o.steel, 0), ("Wall to wall, and to the cap" if any("zone" in r for r in o.runs) else "Wall to wall") if o.brace else "To the partial cap" if any("zone" in r for r in o.runs) else "None"] for o in opts], 2.6) - 14
    sh.head(30, y, "LAND AND UTILITIES")
    rows = [["Option", "Land used outside the boundary", "Clear distance to utilities from the crest of the cut"]]
    for o in opts:
        rows.append([o.key, "; ".join(f"{l['name']}: {l['area']:.0f} m2, up to {l['reach']:.1f} m, {'agreed' if l['borrow'] == 'agreed' else 'to be agreed. ' + calc.consent(l['tenure'])}" for l in o.land) or "None",
                     "; ".join(f"{u['name']}: " + (f"the crest runs along it for {u['inside']:.0f} m, cut up to {u['depth']:.1f} m deep over it" if u["inside"] > .1 else f"{u['crest']:.1f} m") for u in o.utils)])
    y = sh.table(30, y - 6, [20, 230, 330], rows, 2.6) - 14
    sh.head(30, y, "SLOPE STABILITY")
    cat = int(site.p["consequence_category"])
    y1 = sh.table(30, y - 6, [40, 34, 46] + [45] * len(cases), [["Cut to (mPD)", "Angle used", f"FoS at {site.a:g} degrees"] + [f"FoS used, {c}" for c in cases]] + [[lv(r[0]), f"{r[1]:g} degrees", f"{r[-1]:.2f}"] + [f"{v:.2f}" for v in r[2:-1]] for r in fos], 2.6)
    sh.para(300, y - 10, 380, [f"Target FoS is {calc.SLOPE_FOS[cat]:g} for consequence-to-life category {cat} (GMS Table 5.1), with the design soil. {site.a:g} degrees is the steepest slope allowed; a slope below the target is flattened.",
                              "Each cut is checked as one continuous slope from the platform to its floor."], 2.8)
    y = y1 - 14
    sh.head(30, y, "DESIGN BASIS")
    sh.para(30, y - 9, 640, basis + ["Vertical joints in the pile cap at the edge of the berm, and the cap's capacity to take the strut forces, are for the structural designer."], 2.8)
    finish(doc, no, [no])

    def one(o):
        doc = draw.new_doc()
        name = f"{pre}-{o.key}"
        sheets = []
        def sheet(title, scale):
            sheets.append(f"{name}{len(sheets) + 1}")
            return draw.Sheet(doc, meta, sheets[-1], f"OPTION {o.key}: {title}", scale)
        # 1 layout
        b = site.b.union(o.crest).union(unary_union([a["poly"] for a in site.land if a.get("borrow") == "agreed"] or [Polygon()])).bounds
        vw, vh = 396, 505
        sc = draw.fit(b[2] - b[0] + 6, b[3] - b[1] + 6, vw, vh)
        sh = sheet("LAYOUT PLAN AT F.E.L., WALL AND OPEN CUT EXTENT", f"1:{sc}")
        M = draw.Model(doc, sc)
        plan(M, site, o)
        cp = crest_points(o)
        for i, (x, y) in enumerate(cp, 1):
            q = shapely.shortest_line(o.crest.buffer(-1.5), Point(x, y)).coords
            L = math.dist(*q) or 1
            M.poly([(x - .6 * M.k, y), (x + .6 * M.k, y)], "ELS-CUT"); M.poly([(x, y - .6 * M.k), (x, y + .6 * M.k)], "ELS-CUT")
            if not any(Point(x, y).distance(w["line"]) < 1 for w in o.walls):
                M.text(x + (q[1][0] - q[0][0]) / L * 2.4 * M.k, y + (q[1][1] - q[0][1]) / L * 2.4 * M.k, str(i), 1.6, layer="ELS-CUT")
        sh.view(22, 62, vw, vh, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, sc)
        sh.view_title(28, 48, f"OPTION {o.key}: {o.title.upper()}", sc)
        sh.text(28, 30, "Thick lines with ticks: top of the open cut from each floor level (see the open cut sheet). Small numbers: crest points. Red hatch: cut outside the site boundary.", 2.3)
        sh.text(28, 25.5, "Magenta: wall without struts. Blue: strutted wall. Dark red: extra piles at the wall ends (W, WS). Green: struts.", 2.3)
        x, y = 426, 572
        sh.head(x, y, f"STATUS: {o.status.upper()}", 4)
        y -= 6
        if o.runs: y = sh.table(x, y - 6, [31, 11, 16, 21, 24, 21, 24, 19, 18, 22] + [23] * (len(cases) - 1) + [], wall_rows(site, o), 2, "PILE WALL EXTENT AND TOE LEVELS") - 8
        z = [r for r in o.runs if "zone" in r]
        if z:
            m = max((r for r in z if r["type"] != "WS"), key=lambda r: r["N"])
            rows = [["Strut", "Where", "Wall carried (m)", "Length (m)", "Force (kN)", "Section"]] + [[t["id"], ("Corner " if t["kind"] == "DS" else "") + t["at"], f"{t['takes']:.1f}", f"{t['L']:.1f}", f"{t['N']:.0f}", t["section"]] for t in o.struts if "level" not in t]
            y = sh.table(x, y, [18, 40, 34, 26, 26, 48], rows, 2, f"STRUTS ONTO THE PARTIAL CAP AT {lv(d['strut_level'], 2)}, WALING W1 {m['waling']}") - 6
            if any(t["kind"] == "DS" for t in o.struts):
                y = sh.para(x, y, 285, ["DS is a diagonal corner strut on a chamfer of the partial cap; it replaces square struts at the turning corner so that none cross. The waling is continuous round the corner and carries the out-of-balance thrust."], 2.2, False) - 4
        if o.brace:
            rows = [["Strut", "Between", "Wall carried (m)", "Length (m)", "Force (kN)", "Section"]] + [[t["id"], ("Corner " if t["kind"] == "CS" else "Walls ") + t["at"], f"{t['takes']:.1f}", f"{t['L']:.1f}", f"{t['N']:.0f}", t["section"]] for t in o.struts if "level" in t]
            y0 = y
            y = sh.table(x, y, [14, 34, 28, 22, 22, 36], rows, 2, f"STRUTS FROM WALL TO WALL AT {lv(o.brace['level'], 2)}") - 6
            y1 = sh.table(x + 164, y0, [34, 28, 44], [["Waling", "Moment (kNm)", "Section"]] + [[q["at"], str(q["M"]), q["section"]] for q in o.brace["waling"]], 2, "WALINGS FOR THESE STRUTS") - 6
            y = min(y, y1)
            y = sh.para(x, y, 285, ["The struts pass over the pile cap, so check them against column and wall starter bars."] + ([f"The side walls hold the end wall's load by friction along their length, {o.brace['shear']:.1f} times the load; weld the waling to every pile of the side walls."] if o.brace["shear"] else []), 2.2, False) - 4
        if o.walls:
            q = [(nm, *S._normal(w["line"], s, 1)[0]) for w in o.walls for nm, s in w["pts"]]
            h = (len(q) + 1) // 2
            rows = [["Point", "Easting", "Northing"] * 2] + [[c for e in (q[i], q[i + h] if i + h < len(q) else ("", "", "")) for c in (e[0], f"{e[1]:.2f}" if e[0] else "", f"{e[2]:.2f}" if e[0] else "")] for i in range(h)]
            y = sh.table(x, y, [17, 28, 28] * 2, rows, 2, "WALL SETTING-OUT POINTS") - 8
        k = 4 if len(cp) > 40 else 3
        h = math.ceil(len(cp) / k)
        rows = [["Crest", "Easting", "Northing"] * k] + [[c for j in range(k) for c in ((str(i + j * h + 1), f"{cp[i + j * h][0]:.1f}", f"{cp[i + j * h][1]:.1f}") if i + j * h < len(cp) else ("", "", ""))] for i in range(h)]
        y = sh.table(x, y, [14, 29, 29] * k, rows, 2, f"OPEN CUT EXTENT: CREST POINTS AT {lv(site.egl)}") - 8
        bad = [r for r in fos if r[2] < calc.SLOPE_FOS[cat]]
        flat = [r for r in fos if r[1] < site.a and r not in bad]
        notes = [f"The slope from the {lv(r[0])} floor is cut at {r[1]:g} degrees: FoS {r[2]:.2f}. At {site.a:g} degrees it is only {r[-1]:.2f}." for r in flat] + [f"The slope down to {lv(r[0])} has FoS {r[2]:.2f} with the design soil, below the target." for r in bad] + o.remarks + (["Type W is a wing of extra piles along the edge of the open cut at a free wall end, free-standing. Type WS is its first length next to a strutted wall, held by the waling carried round the corner."] if any(r["type"][0] == "W" for r in o.runs) else []) + basis
        if y > 90: sh.head(x, y, "NOTES"); y = sh.para(x, y - 8, 285, notes, 2.3)
        # 2 open cut extent of each level
        sh = sheet("OPEN CUT EXTENT AT EACH PILE CAP LEVEL", f"1:{sc}")
        M = draw.Model(doc, sc)
        off = (0, 400)
        plan(M, site, o, 2, False, off, True)
        cut = cut_points(o)
        for i, (c, q) in enumerate(cut):
            for nm, px, py in q:
                M.m.add_circle((px, py + 400), .5 * M.k, {"layer": "ELS-CUT", "color": CUTCOL[i % len(CUTCOL)]})
                e = shapely.shortest_line(c["toe"], Point(px, py)).coords
                L = math.dist(*e)
                w = ((e[1][0] - e[0][0]) / L, (e[1][1] - e[0][1]) / L) if L > .05 else (.7, .7)
                M.text(px + w[0] * 2 * M.k, py + 400 + w[1] * 2 * M.k, nm, 1.6, layer="ELS-CUT")
        sh.view(22, 62, vw, vh, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2 + 400, sc)
        sh.view_title(28, 48, f"OPTION {o.key}: OPEN CUT FROM EACH FLOOR LEVEL", sc)
        sh.text(28, 30, "Green, violet, brown: cut from the lowest (P), next (Q) and highest (R) floor level. White: flat floor at the F.E.L. shown. Ticks point down the slope.", 2.3)
        x, y = 426, 572
        y = sh.table(x, y, [14, 30, 22, 90, 52, 46, 34], cut_rows(site, o), 2, "OPEN CUT EXTENT OF EACH PILE CAP LEVEL") - 6
        y = sh.para(x, y, 285, ["Each cut starts at the edge of its own floor and rises to the next floor, or to the platform. Slope on plan = (top level - F.E.L.) / tan(angle): " + "; ".join(f"{lv(c['fl'])} to {lv(u)} {(u - c['fl']) / site.tan(c['fl']):.2f} m" for c, _ in cut for u in c["up"]) + "."], 2.2, False) - 6
        allp = [(nm, f"{px:.1f}", f"{py:.1f}") for _, q in cut for nm, px, py in q]
        k = 4
        h = math.ceil(len(allp) / k)
        y = sh.table(x, y, [14, 29, 29] * k, [["Point", "Easting", "Northing"] * k] + [[v for j in range(k) for v in (allp[i + j * h] if i + j * h < len(allp) else ("", "", ""))] for i in range(h)], 2, "SETTING-OUT POINTS OF EACH CUT EXTENT (LETTER = CUT; SHARED CORNERS ARE LISTED WITH THE DEEPER CUT)") - 14
        cor = [Point(t["members"][0][0]) for t in o.struts if t["kind"] in ("DS", "CS") and t["N"] > 350]
        if cor:                                # enlarged view of the layout plan
            e = unary_union([w["line"] for w in o.walls if any(w["line"].distance(p) < .1 for p in cor)]).bounds
            for ds in (100, 150, 200, 250):
                h = (e[3] - e[1] + 10) * 1000 / ds
                if (e[2] - e[0] + 6) * 1000 / ds < 280 and h < y - 50:
                    sh.view(x, y - h, 282, h, (e[0] + e[2]) / 2, (e[1] + e[3]) / 2 - 1, ds)
                    sh.view_title(x + 4, y - 10 - h, "DETAIL: STRUTS AT THE TURNING CORNERS", ds)
                    break
        # 3 elevations
        if o.walls:
            tall = lambda s: sum((site.egl - min(r["toe"] for r in w["runs"])) * 1000 / s + 64 for w in o.walls)
            sc = next(s for s in draw.SCALES if max(w["line"].length for w in o.walls) * 1000 / s < 590 and tall(s) < 525)
            sh = sheet("WALL ELEVATIONS WITH F.E.L. AND TOE LEVEL PROFILE", f"1:{sc}")
            M = draw.Model(doc, sc)
            y, X0 = 572, b[2] + 200
            oy = b[1]
            for i, w in enumerate(o.walls):
                lo = min(r["toe"] for r in w["runs"])
                hgt = (site.egl - lo) * 1000 / sc + 42
                elevation(M, site, w, X0, oy)
                y -= hgt
                L = w["line"].length
                sh.view(24, y, 700, hgt, X0 - 48 * M.k + 350 * M.k, oy + lo - 24 * M.k + hgt / 2 * M.k, sc)
                sh.view_title(28, y - 6, f"{w['name']} ({w['pts'][0][0]} TO {w['pts'][-1][0]}), {L:.1f} m", sc)
                y -= 22
                oy -= 60
            sh.text(28, y - 2, "Red line: F.E.L. profile 0.3 m in front of the wall. Levels in the strip under each elevation are read at the setting-out points.", 2.5)
        # 4 sections
        if site.sec:
            sc = 250
            sh = sheet("SECTIONS: F.E.L. PROFILE, TOE LEVEL AND BACKFILL", f"1:{sc}")
            M = draw.Model(doc, sc)
            y, X0, oy, x = 578, b[2] + 500, b[1], 40
            lo = min([r["toe"] for r in o.runs] + [0]) - 1
            hgt = (site.egl - lo) * 1000 / sc + 17
            for s in site.sec:
                g = s["geom"].intersection(o.crest.union(site.b).buffer(5))
                s["w"] = g.length * 1000 / sc + 30
            row = []
            for s in sorted(site.sec, key=lambda s: -s["w"]):
                r = next((r for r in row if sum(q["w"] for q in r) + s["w"] < 700), None)
                if r: r.append(s)
                else: row.append([s])
            for r in row:
                y -= hgt; x = 24
                for s in r:
                    section(M, site, o, s, X0, oy)
                    sh.view(x, y, s["w"], hgt, X0 - 18 * M.k + s["w"] / 2 * M.k, oy + lo + hgt / 2 * M.k, sc)
                    g = s["geom"]
                    p, q = sorted((g.coords[0], g.coords[-1]))
                    way = lambda u, v: ("N" if v[1] - u[1] > abs(v[0] - u[0]) * .4 else "S" if u[1] - v[1] > abs(v[0] - u[0]) * .4 else "") + ("E" if v[0] - u[0] > abs(v[1] - u[1]) * .4 else "W" if u[0] - v[0] > abs(v[1] - u[1]) * .4 else "")
                    sh.view_title(x + 4, y - 6, f"SECTION {s['name']}, {way(q, p)} (LEFT) TO {way(p, q)} (RIGHT)" if s["w"] > 200 else f"SECTION {s['name']}", sc)
                    x += s["w"] + 4; oy -= 60
                y -= 17
            sh.para(30, y - 4, 660, ["Red: F.E.L. profile. Green dashes: stage 1 profile with the berm. Blue hatch: pile cap concrete. Dots: compacted backfill. Podium foundations are not drawn in section."], 2.5, False)
        # 5 stages
        sc = next(s for s in draw.SCALES + [1250, 1500, 2000] if (b[2] - b[0] + 6) * 1000 / s <= 226 and (b[3] - b[1] + 6) * 1000 / s <= 300)
        sh = sheet("CONSTRUCTION AND BACKFILLING STAGES", f"1:{sc}")
        M = draw.Model(doc, sc)
        txt = stage_text(site, o)
        for i in range(3):
            off = (0, -400 * (i + 1))
            plan(M, site, o, i + 1, False, off)
            x = 24 + i * 233
            sh.view(x, 330, 229, 245, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2 + off[1], sc)
            sh.view_title(x + 4, 320, f"STAGE {i + 1}: " + ("EXCAVATE AND CAST THE MAIN CAPS" if i == 0 else ("STRUT, DIG AT THE WALL, FINISH THE CAPS" if any("zone" in r for r in o.runs) else "COMPLETE THE FOUNDATIONS") if i == 1 else "BACKFILL"), sc)
            sh.para(x + 4, 303, 218, txt[i], 2.6)
        y = sh.table(28, 200, [90, 50, 50], [["Quantity (m3, bulk)", "Stage", "Volume"], ["Main excavation" + (", berms left in place" if o.vol - o.vol1 > 1 else ""), "1", n(o.vol1)], ["Berm removal", "2", n(o.vol - o.vol1)], ["Pile cap concrete", "1 and 2", n(o.concrete)], ["Compacted backfill", "3", n(o.fill)]], 2.6, "VOLUMES")
        sh.para(260, 196, 440, ["Backfill is the excavated volume less the pile caps. Podium foundations and lift pit voids are not deducted.",
                               "Compaction: at least 95% of maximum dry density, tested to the project specification."] + basis[:1], 2.6)
        # 6 monitoring
        pts = S.monitor(site, o)
        b = [min([b[0]] + [p[2] for p in pts]) - 2, min([b[1]] + [p[3] for p in pts]) - 2, max([b[2]] + [p[2] for p in pts]) + 2, max([b[3]] + [p[3] for p in pts]) + 2]
        sc = draw.fit(b[2] - b[0] + 6, b[3] - b[1] + 6, vw, vh)
        sh = sheet("MONITORING PLAN AND TRIGGER LEVELS", f"1:{sc}")
        M = draw.Model(doc, sc)
        off = (0, 800)
        plan(M, site, o, 3, False, off)
        for w in o.walls:
            for r in w["runs"]: M.poly([(p[0], p[1] + 800) for p in r["line"].coords], "ELS-WALL", color=_col(site, r), const_width=.8 * M.k)
        draw.draw_monitor(M, [(c, n_, px, py + 800) for c, n_, px, py in pts])
        sh.view(22, 62, vw, vh, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2 + 800, sc)
        sh.view_title(28, 48, f"OPTION {o.key}: MONITORING PLAN", sc)
        x, y = 426, 572
        rows = [["Mark", "Instrument", "Reading", "Number"]] + [[c, *KIND[c], str(sum(p[0] == c for p in pts))] for c in KIND if any(p[0] == c for p in pts)]
        y = sh.table(x, y, [18, 106, 110, 24], rows, 2.3, "INSTRUMENTS") - 10
        from els import RESP, TRIG
        y = sh.table(x, y, [82, 40, 40, 40, 40, 40], TRIG[:3] + [scen.trigger_row(site.egl - min(c["fl"] for c in site.caps))], 2.3, "TRIGGER LEVELS (PNAP APP-137, NOVEMBER 2024, PROVISIONAL; LAST ROW ONLY IF THE ROAD AUTHORITY AGREES)") - 10
        y = sh.table(x, y, [32, 250], RESP, 2.3, "RESPONSE PLAN") - 10
        sh.head(x, y, "NOTES")
        sh.para(x, y - 8, 280, [f"Dewatering: the design water level {lv(d['groundwater_level'], 1)} is above the floors at " + ", ".join(lv(f) for f in sorted({c["fl"] for c in site.caps}) if f < d["groundwater_level"]) + ". A drawdown and settlement assessment (PNAP APP-22) is needed before dewatering, and the lower groundwater trigger comes from it.",
                                f"Upper groundwater trigger: {d['groundwater_level'] - .5:+.2f} mPD, 0.5 m below the design level.",
                                "Agree the limits for the water mains, the storm water pipe and the box culvert with WSD, DSD and CEDD. Their limits may be tighter than the table.",
                                "Limits for wall movement (IN, WT) come from the staged deflection analysis, which is not done yet.",
                                "Read daily while piling, dewatering or digging next to the instrument, and weekly at other times (proposed). Take initial readings before piling starts."], 2.3)
        # 7 design scenarios
        sh = sheet("DESIGN SCENARIOS TO GEO PUBLICATION NO. 1/2023", "NONE")
        y = scen.draw_table(sh, o.scenarios, 30, 566)
        for u in o.unmet: y = sh.para(30, y - 6, 640, [f"NOT MET: {u}. The option is marked Needs further design until this is solved."], 3, False)
        sh.head(30, y - 12, "NOTES")
        sh.para(30, y - 21, 420, scen.NOTES, 2.8)
        scen.sketches(sh, o.scenarios, wall=bool(o.runs), strut=bool(o.struts))
        finish(doc, name, sheets)
    # one process per option, because drawing the PDF is slow
    names = [f"{pre}-{o.key}" for o in opts]
    if hasattr(os, "fork") and (os.cpu_count() or 1) > 1:
        import multiprocessing
        ctx = multiprocessing.get_context("fork")
        jobs = [ctx.Process(target=one, args=(o,)) for o in opts]
        for j in jobs: j.start()
        for j in jobs: j.join()
        if any(j.exitcode for j in jobs): raise RuntimeError("An option could not be drawn; see the message above")
        files += [os.path.join(out, q + ".dxf") for q in names]; pdfs += [os.path.join(out, q + ".pdf") for q in names]
    else:
        for o in opts: one(o)
    import pymupdf
    book = pymupdf.open()
    for f in pdfs:
        with pymupdf.open(f) as q: book.insert_pdf(q)
        os.remove(f)
    pdf = os.path.join(out, f"{pre}_options.pdf")
    book.save(pdf, garbage=4, deflate=True)
    with open(os.path.join(out, f"{pre}_results.json"), "w") as f:
        json.dump(dict(slopes=fos, options=[dict(key=o.key, status=o.status, scenarios=[dict(zip(scen.HEAD, r)) for r in o.scenarios[1:]], length=o.length, steel=o.steel, excavation=o.vol, backfill=o.fill, concrete=o.concrete, land=o.land, utilities=o.utils, crest=crest_points(o), struts=o.struts, brace=o.brace, remarks=o.remarks, cuts=[dict(fl=c["fl"], points=q) for c, q in cut_points(o)], cut_table=cut_rows(site, o),
                                                 runs=[{k: v for k, v in r.items() if k not in ("line", "zone")} for r in o.runs]) for o in opts]), f, indent=1, default=float)
    workbook(site, opts, fos, os.path.join(out, f"{pre}_schedules.xlsx"), comments)
    if comments:
        import els_markup
        miss = els_markup.mark(pdf, comments, os.path.join(out, f"{pre}_review_markup.pdf"))
        if miss: print("\n".join(miss))
    return opts, files, pdf


def workbook(site, opts, fos, path, comments):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    def put(ws, title, rows, widths=()):
        r = ws.max_row + 2 if ws.max_row > 1 else 1
        ws.cell(r, 1, title).font = Font(bold=True, size=12)
        for i, row in enumerate(rows, r + 1):
            for j, v in enumerate(row, 1):
                try: v = float(v) if isinstance(v, str) and v[:1] in "+-0123456789" else v
                except ValueError: pass
                c = ws.cell(i, j, v)
                c.alignment = Alignment(wrap_text=True, vertical="top")
                if i == r + 1: c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="DDE6F0")
        for j, w in enumerate(widths): ws.column_dimensions["ABCDEFGHIJKL"[j]].width = w
    ws = wb.active; ws.title = "Options"
    put(ws, "COMPARISON OF OPTIONS", [["Option", "Scheme", "Status", "Wall (m)", "Cut outside the site (m2)", "Excavation (m3)", "Backfill (m3)", "Sheet pile (t)"]] + [
        [o.key, o.title, o.status, round(o.length, 1), round(o.out.area), round(o.vol), round(o.fill), round(o.steel)] for o in opts], [12, 60, 20, 14, 16, 16, 16, 16])
    put(ws, "SLOPE STABILITY", [["Cut to (mPD)", "Angle used (deg)", f"FoS at {site.a:g} deg"] + [f"FoS used, {c['name']}" for c in site.d["soil_cases"]]] + [[r[0], r[1], r[-1]] + r[2:-1] for r in fos])
    for o in opts:
        ws = wb.create_sheet(f"Option {o.key}")
        w = [16, 12, 24, 16, 16, 14, 16, 12, 12, 14, 14, 14]
        put(ws, "DESIGN SCENARIOS TO GEO 1/2023", [["'" + c if c[:1] == "=" else c for c in r] for r in o.scenarios])
        if o.runs: put(ws, "PILE WALL AND TOE LEVELS", wall_rows(site, o), w)
        if o.struts: put(ws, "STRUTS", [["Strut", "Level (mPD)", "Where", "Wall carried (m)", "Length (m)", "Force (kN)", "Section"]] + [[t["id"], t.get("level", site.d.get("strut_level")), t["at"], round(t["takes"], 1), round(t["L"], 1), round(t["N"]), t["section"]] for t in o.struts])
        wal = [["W1", site.d["strut_level"], f"{r['from']}-{r['to']}", "", r["waling"]] for r in o.runs if "zone" in r] + [["CS / XS", site.brace, q["at"], q["M"], q["section"]] for q in (o.brace or {}).get("waling", [])]
        if wal: put(ws, "WALINGS", [["Waling", "Level (mPD)", "Where", "Moment (kNm)", "Section"]] + wal)
        if o.walls: put(ws, "WALL SETTING-OUT", [["Point", "Easting", "Northing"]] + [[n, *(round(v, 2) for v in S._normal(q["line"], s, 1)[0])] for q in o.walls for n, s in q["pts"]])
        put(ws, "OPEN CUT EXTENT", cut_rows(site, o), w)
        put(ws, "OPEN CUT SETTING-OUT", [["Point", "Easting", "Northing"]] + [[n, round(a, 1), round(b, 1)] for _, q in cut_points(o) for n, a, b in q])
        put(ws, "MONITORING POINTS", [["Mark", "Easting", "Northing", "Instrument"]] + [[n, round(a, 1), round(b, 1), KIND[c][0]] for c, n, a, b in S.monitor(site, o)])
    ws = wb.create_sheet("Review comments")
    put(ws, "COMMENT REGISTER", [["Ref", "Page", "Grade", "Comment", "Response by", "Response", "Closed"]] + [[f"R{i}", c["page"], c["severity"], c["text"], "", "", ""] for i, c in enumerate(comments, 1)], [8, 8, 10, 100, 16, 50, 10])
    wb.save(path)


def main(a, doc):
    args = [x for x in a if x != "--dwg"]
    comments = []
    if "--review" in args:                     # comments in the format of els_markup.py, page numbers of the options PDF
        i = args.index("--review")
        with open(args[i + 1]) as f: comments = json.load(f)
        del args[i:i + 2]
    if len(args) != 2: raise SystemExit(doc)
    with open(args[0]) as f: site = S.Plan(json.load(f))
    opts, files, pdf = build(site, args[1], comments)
    for o in opts:
        print(f"Option {o.key}: {o.status:<20} {o.title} | wall {o.length:.0f} m | outside {o.out.area:.0f} m2 | dig {o.vol:.0f} m3 | fill {o.fill:.0f} m3")
        for r in o.runs: print(f"    {r['from']:>5} to {r['to']:<5} type {r['type']}  F.E.L. {r['fel']:+.3f}  toe {r['toe']:+.1f}  {r['section']}  util {r['util']:.2f}  {r['toe_alt']}")
    print("\n".join(files + [pdf]))
    if "--dwg" in a:
        from els import to_dwg
        print("\n".join(to_dwg(files)) or "DWG not written: no ODAFileConverter or dxf2dwg found.")
