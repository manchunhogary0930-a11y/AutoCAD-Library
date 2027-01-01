"""Preliminary sizing of Hong Kong ELS options (Global Factor Method).

Scheme-stage hand methods only: limit equilibrium with hinges at the struts for walls, simplified
Bishop circles for open cuts. The staged soil-structure analysis for submission still has to be done
in a BA-accepted program and checked by the RSE and RGE.

References: PNAP APP-57 (7/2026), GEO Publication No. 1/2023 (EP1), PNAP APP-137 (11/2024),
PNAP ADV-33 Appendix B2 (checklist), Geotechnical Manual for Slopes (GMS).
Units: m, kN, kPa, mPD.
"""
import math

from copy import copy

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

import els_walls as walls

GW = 9.81
FS_TOE, FS_HYD, FS_HEAVE, F_STRUCT = 1.5, 1.5, 1.5, 1.4   # APP-57 para 7, App A 2.3.1; EP1 Table 6.1
FS_TOTAL = 2.0                                            # passive resistance of clay on su, EP1 Table 6.1
ARCHING = 1.25                                            # single support by limit equilibrium, EP1 7.6.2
E_STEEL = 205000.0                                        # MPa

DEFAULTS = dict(
    max_cut_angle=30.0,        # deg; project rule, cap for every open cut
    working_space=1.0,         # m, cap edge to wall face / slope toe
    min_working_space=0.3,     # m, below this the cap has to be cast against the wall
    max_strut_vspacing=3.0, strut_spacing=4.0, first_strut_depth=1.0, below_strut=0.5,
    cantilever_max=3.0, max_strut_unsupported=9.0, over_excavation=0.5,
    gwl_rise=1.0, water_model="seepage", consequence_category=1,
    boundary_margin=0.3, batter_berm=1.0, settlement_ratio=0.003,
    tieback_angle=20.0, tieback_spacing=3.0, tieback_bond_kpa=100.0, tieback_fos=3.0, tieback_hole=0.15, pressure_relief=False,
    steel_py=265.0, frame_py=345.0, u_pile_factor=0.8, min_sheet="FSP II",
    level_difference=1.0,      # m between two sides from which a tied-back option is added
    berm_width=1.5, berm_clear=0.5, min_core=3.0, max_rake=45.0, hold_fos=1.5,      # raking struts
)
KEYS = set("project address drawing_prefix date site_boundary pile_caps cap_thickness ground_level formation_level groundwater_high "
           "groundwater_low rockhead_level ground_points surcharge strata boreholes neighbours utilities adjoining_land parameters notes".split())
SLOPE_FOS = {1: 1.4, 2: 1.2, 3: 1.05}   # GMS Table 5.1; category 3 is "> 1.0"

# name, kg per m2 of wall, I cm4/m, Z cm3/m, depth m  (BD sample ELS drawing E002)
SHEET = [("FSP II", 120.0, 8740, 874, 0.20), ("FSP III", 150.0, 16800, 1340, 0.25), ("FSP IV", 190.0, 38600, 2270, 0.34),
         ("FSP VL", 210.0, 63000, 3150, 0.40), ("FSP VIL", 240.0, 86000, 3820, 0.45)]
# outside diameter mm, thickness mm, pile spacing m
PIPE = [(219.1, 10, .4), (273.0, 12.5, .45), (323.9, 12.5, .5), (406.4, 12.5, .6), (508.0, 16, .7),
        (610.0, 16, .8), (610.0, 20, .8), (711.0, 20, .9), (813.0, 25, 1.0)]
# name, area cm2, ry cm
STRUT = [("UC 203x203x46", 58.7, 5.13), ("UC 305x305x97", 123, 7.69), ("UC 356x368x177", 226, 9.54),
         ("UC 356x368x202", 257, 9.60), ("UC 356x406x235", 299, 10.2), ("UC 356x406x287", 366, 10.3)]
# name, kg/m, plastic modulus cm3
WALING = [("UC 203x203x46", 46, 497), ("UB 533x210x92", 92, 2360), ("UB 610x305x179", 179, 5550),
          ("UB 610x305x238", 238, 7490), ("UB 914x305x289", 289, 12600), ("2 x UB 914x305x289", 578, 25200)]


# ---------------------------------------------------------------- input
class Site:
    def __init__(self, d):
        self.d = d
        self.p = {**DEFAULTS, **d.get("parameters", {})}
        odd = sorted(set(d) - KEYS) + sorted(set(d.get("parameters", {})) - set(DEFAULTS) - {"wall_type", "include_tieback", "strut_layers", "strut_levels", "include_raking"})
        if odd:
            raise ValueError("Input names not recognised: " + ", ".join(odd))
        need = ("site_boundary", "pile_caps", "ground_level", "formation_level", "strata", "groundwater_high")
        missing = [k for k in need if d.get(k) in (None, [], "")]
        if missing:
            raise ValueError("Missing input: " + ", ".join(missing))
        self.boundary = _poly(d["site_boundary"], "site_boundary")
        caps = [_poly(c["polygon"], "pile cap " + c.get("name", "?")) for c in d["pile_caps"]]
        self.caps = caps
        self.cap = unary_union(caps)
        self.warn = []
        if self.cap.geom_type != "Polygon":
            self.cap = self.cap.minimum_rotated_rectangle
            self.warn.append("Separate pile caps are enclosed in one rectangular excavation.")
        self.egl, self.fl = float(d["ground_level"]), float(d["formation_level"])
        self.pts = [tuple(map(float, q)) for q in d.get("ground_points", [])]
        self.strata = sorted((dict(s) for s in d["strata"]), key=lambda s: -s["top"])
        self.side_levels = []
        if self.pts:                                # the highest side governs the design; every side keeps its own level
            e = list(self.cap.buffer(self.p["working_space"] + .35, join_style=2).exterior.coords)
            self.side_levels = [max(self.level_at(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for t in (.1, .5, .9)) for a, b in zip(e[:-1], e[1:])]
            top = max(self.side_levels + [self.egl])
            if top > self.egl + .01:
                self.warn.append(f"The ground reaches {top:+.2f} mPD on the highest side. Options A, B and C are designed for that level all round.")
                self.egl = round(top, 2)
                if self.strata: self.strata[0]["top"] = max(self.strata[0]["top"], self.egl)
        self.diff = max(self.side_levels) - min(self.side_levels) if self.side_levels else 0.0
        self.H = round(self.egl - self.fl, 3)
        if self.H <= 0:
            raise ValueError("formation_level must be below ground_level")
        if not self.boundary.buffer(0.01).contains(self.cap):
            self.warn.append("The pile cap itself extends beyond the site boundary.")
        for s in self.strata:
            for k in ("name", "top", "gamma", "phi"):
                if k not in s:
                    raise ValueError(f"Stratum {s.get('name', '?')} has no '{k}'")
        if self.strata[0]["top"] < self.egl - 0.01:
            raise ValueError("The first stratum must start at or above ground_level")
        self.rock = d.get("rockhead_level")
        self.q = float(d.get("surcharge", 20.0))
        self.cap_t = float(d.get("cap_thickness", 0) or 0)
        self.neigh = [dict(n, poly=_poly(n["polygon"], n["name"])) for n in d.get("neighbours", [])]
        self.util = [dict(u, line=LineString(u["line"])) for u in d.get("utilities", [])]
        self.land = [dict(a, poly=_poly(a["polygon"], a["name"])) for a in d.get("adjoining_land", [])]
        # Design groundwater, EP1 6.5.1
        gwl = float(d["groundwater_high"])
        self.gwl_obs = gwl
        self.gwl_low = d.get("groundwater_low")
        self.gwl = min(dgwl(gwl, self.fl, self.H, self.p["gwl_rise"]), self.egl)

    def level_at(self, x, y):
        """Ground level from the spot levels, weighted by inverse distance to the fourth power; ground_level if there are none."""
        if not self.pts: return self.egl
        w = [1 / max((x - a) ** 2 + (y - b) ** 2, 1e-4) ** 2 for a, b, _ in self.pts]
        return round(sum(k * q[2] for k, q in zip(w, self.pts)) / sum(w), 2)

    def at(self, egl=None, fl=None, **params):
        """The same ground with another ground level, dig level or parameters."""
        s = copy(self)
        s.egl, s.fl = self.egl if egl is None else egl, self.fl if fl is None else fl
        s.H, s.gwl, s.p = round(s.egl - s.fl, 3), min(self.gwl, self.egl if egl is None else egl), {**self.p, **params}
        return s

    def layer(self, lvl):
        cur = self.strata[0]
        for s in self.strata:
            if lvl <= s["top"] + 1e-9:
                cur = s
        return cur

    def cut_layers(self, lo=None):
        lo = self.fl if lo is None else lo
        out = []
        for i, s in enumerate(self.strata):
            bot = self.strata[i + 1]["top"] if i + 1 < len(self.strata) else -1e9
            if s["top"] > lo and bot < self.egl:
                out.append(s)
        return out


def dgwl(gwl, fl, H, rise):
    """Design groundwater level for ULS: the highest level plus a rise, or at least a third of the excavated depth
    above formation where the water was observed below it (EP1 6.5.1)."""
    return gwl + rise if gwl >= fl else max(gwl + rise, fl + H / 3)


def _poly(pts, name):
    p = Polygon(pts)
    if not p.is_valid or p.area <= 0:
        raise ValueError(f"Polygon '{name}' is not valid (crossing or repeated points)")
    return p


def submission(site):
    """PNAP APP-57 paras 3 and 5."""
    H = site.H
    x0, y0, L = _rect(site.cap)[2:]
    zone = site.cap.buffer(site.p["working_space"] + H, join_style=2)
    hit = [n["name"] for n in site.neigh if n["poly"].intersects(zone)]
    hit += [u["name"] for u in site.util if u["line"].intersects(zone) and u.get("diameter_mm", 999) >= 75]
    hit += [a["name"] for a in site.land if str(a.get("tenure", "")).lower().startswith("road") and a["poly"].intersects(zone)]
    deep = H > 2.5 and max(y0, L) > 5
    return dict(required=deep and bool(hit), deep=deep, affected=hit, rge=H > 4.5)


# ---------------------------------------------------------------- walls
def _profile(site, top, dig, toe, q, dz=0.05, short=False):
    """Active + water pressure behind and passive + water in front, at slice mid-points. With `short`, layers that have
    su are undrained: total stress, no separate water pressure, and at least a water-filled tension crack behind."""
    n = max(4, int(round((top - toe) / dz)))
    edge = np.linspace(top, toe, n + 1)
    mid, h = (edge[:-1] + edge[1:]) / 2, (top - toe) / n
    j, i = site.gwl, min(site.gwl, dig)
    if site.p["water_model"] == "hydrostatic" or j <= dig:
        ur = GW * np.maximum(min(j, top) - mid, 0)
        ul = np.where(mid < i, GW * np.maximum(i - mid, 0), 0)
    else:                                   # EP1 7.5.3.2 linear seepage round the toe
        path = (j - toe) + (i - toe)
        utoe = 2 * GW * (j - toe) * (i - toe) / path if path > 0 else 0
        ur = np.where(mid < j, utoe * (j - mid) / max(j - toe, 1e-6), 0)
        ul = np.where(mid < i, utoe * (i - mid) / max(i - toe, 1e-6), 0)
    pa, pp = np.zeros(n), np.zeros(n)
    sv, sp = q, 0.0
    for k, z in enumerate(mid):
        s = site.layer(z)
        f = math.radians(s["phi"])
        ka = s.get("Ka", math.tan(math.pi / 4 - f / 2) ** 2)
        kp = s.get("Kp", math.tan(math.pi / 4 + f / 2) ** 2)
        c, g = s.get("c", 0.0), s["gamma"]
        sv += g * h / 2
        pa[k] = max(ka * max(sv - ur[k], 0) - 2 * c * math.sqrt(ka), 0)
        sv += g * h / 2
        su = s.get("su") if short else None
        if z < dig:
            sp += g * h / 2
            pp[k] = kp * max(sp - ul[k], 0) + 2 * c * math.sqrt(kp) if not su else sp + 2 * su
            sp += g * h / 2
        if su:
            pa[k] = max(sv - g * h / 2 - 2 * su, GW * max(min(site.gwl, top) - z, 0))
            ur[k] = ul[k] = 0
    return mid, h, pa, pp, ur - ul


def _fs(site, z, short):
    """Factor on passive resistance: 1.5 on effective stress, 2.0 on undrained strength (EP1 Table 6.1)."""
    return np.array([FS_TOTAL if site.layer(k).get("su") else FS_TOE for k in z]) if short else FS_TOE


def _embed(site, top, dig, q, strut, short=False):
    """Shallowest toe level meeting FoS 1.5 on passive (moments about lowest strut, or toe if cantilever)."""
    d = 0.3
    while d < 40:
        z, h, pa, pp, w = _profile(site, top, dig, dig - d, q, 0.1, short)
        fs = _fs(site, z, short)
        if strut is None:
            arm = z - (dig - d)
            m = ((pa + w - pp / fs) * arm * h).sum()
        else:
            sel = z < strut
            arm = strut - z[sel]
            m = ((pa + w - pp / fs)[sel] * arm * h).sum()
        if m <= 0:
            return d
        d += 0.1
    raise ValueError("No stable embedment found within 40 m; check strata and groundwater input")


def toe_fos(site, top, dig, toe, q, strut, short=False):
    """FoS on passive resistance at the toe level drawn, EP1 7.3 (gross pressure method). A cantilever is checked at the
    simplified depth do, that is without the extra 20%. Returns the lowest ratio to the factor needed, times 1.5 or 2.0."""
    if strut is None: toe = dig - (dig - toe) / 1.2
    z, h, pa, pp, w = _profile(site, top, dig, toe, q, short=short)
    need = _fs(site, z, short)
    if strut is None: arm, sel = z - toe, np.ones(len(z), bool)
    else: arm, sel = strut - z, z < strut
    push = ((pa + w)[sel] * arm[sel]).sum()
    ratio = (pp / need * arm)[sel].sum() / push if push > 0 else 99
    return float(min(ratio * (FS_TOTAL if short else FS_TOE), 99))


def tail_ok(site, top, dig, toe, q):
    """Cantilever: can the 20% extra depth supply the toe force R of the simplified model? EP1 7.3.1. The surcharge
    behind the wall would help here, so it is left out."""
    do = dig - (dig - toe) / 1.2
    z, h, pa, pp, w = _profile(site, top, dig, toe, q)
    up = z > do
    R = ((pp / FS_TOE - pa - w)[up]).sum() * h
    got = 0.0
    for k in np.where(~up)[0]:
        s = site.layer(z[k]); f = math.radians(s["phi"]); kp = math.tan(math.pi / 4 + f / 2) ** 2; ka = 1 / kp
        sv = lambda a: sum(l["gamma"] * max(min(a, l["top"]) - max(z[k], site.strata[i + 1]["top"] if i + 1 < len(site.strata) else -1e9), 0) for i, l in enumerate(site.strata))
        back, front = sv(top) - GW * max(site.gwl - z[k], 0), sv(dig) - GW * max(min(site.gwl, dig) - z[k], 0)
        got += (kp * max(back, 0) / FS_TOE - ka * max(front, 0)) * h
    return bool(got >= R), float(R), float(got)


def apparent(site, top, dig, q, struts):
    """Support loads (kN/m) of a multi-level strutted wall from the apparent pressure diagrams, EP1 Fig 7.20 (Peck 1969).
    Below water the sand diagram uses the submerged weight and the water pressure is added."""
    H = top - dig
    z = np.linspace(dig, top, 401); z = (z[:-1] + z[1:]) / 2; dz = H / 400
    lay = [site.layer(k) for k in z]
    g = float(np.mean([l["gamma"] for l in lay]))
    clay = [l["su"] for l in lay if l.get("su")]
    if len(clay) > 200:
        su, y = float(np.mean(clay)), top - z
        if g * H / su > 4: p = (g * H - 4 * su) * np.minimum(y / (.25 * H), 1); kind = "soft to medium clay"
        else: p = .3 * g * H * np.minimum(np.minimum(y, H - y) / (.25 * H), 1); kind = "stiff clay"
        p = np.maximum(p, GW * np.maximum(site.gwl - z, 0))
    else:
        ka = float(np.mean([l.get("Ka", math.tan(math.pi / 4 - math.radians(l["phi"]) / 2) ** 2) for l in lay]))
        wet = max(min(site.gwl, top) - dig, 0)
        p = np.full(400, .65 * ka * (g * H - GW * wet)) + GW * np.maximum(min(site.gwl, top) - z, 0)
        kind = "sand"
    ka = float(np.mean([math.tan(math.pi / 4 - math.radians(0 if l.get("su") and len(clay) > 200 else l["phi"]) / 2) ** 2 for l in lay]))
    p = p + ka * q
    cut = [top] + [(a + b) / 2 for a, b in zip(struts, struts[1:])] + [(struts[-1] + dig) / 2]
    return [float(p[(z <= a) & (z > b)].sum() * dz) for a, b in zip(cut, cut[1:])], kind


def base_heave(site, top, dig, q, B, L):
    """Lowest FoS against base heave over the clays (su) at or below the dig level, EP1 Fig 7.7: Bjerrum & Eide for H/B > 1,
    Terzaghi (Nc 5.7) otherwise. The wall below the dig is ignored. None without such clay."""
    H = top - dig
    best = None
    for i, st in enumerate(site.strata):
        bot = site.strata[i + 1]["top"] if i + 1 < len(site.strata) else -1e9
        if not st.get("su") or bot >= dig or st["top"] <= dig - .7 * B: continue
        cut = [(l, max(min(top, l["top"]) - max(dig, site.strata[k + 1]["top"] if k + 1 < len(site.strata) else -1e9), 0)) for k, l in enumerate(site.strata)]
        wt = sum(l["gamma"] * t for l, t in cut)
        if H / B > 1:
            nc, name = min(5.14 * (1 + .2 * min(H / B, 2.5)) * (1 + .2 * B / L), 9), "Bjerrum & Eide"
            fs = st["su"] * nc / (wt + q)
        else:
            D = min(.7 * B, max(dig - max(bot, -1e8 if site.rock is None else site.rock), .1)) if bot > -1e8 or site.rock is not None else .7 * B
            side = sum(l["su"] * t for l, t in cut if l.get("su")) / D        # shear on the side of the block, clay layers only
            fs, name = st["su"] * 5.7 / max(wt + q - side, 1), "Terzaghi"
        if best is None or fs < best[0]: best = (float(min(fs, 99)), name, bot)
    return best


def uplift(site, dig):
    """Lowest FoS against uplift of a low permeability layer (su, or "impermeable": true) over a permeable one, EP1 7.5.2
    and Fig 7.11, with the hydrostatic pressure before dewatering. None where no such layer has its base below the dig."""
    best = None
    tight = lambda l: bool(l.get("su") or l.get("impermeable"))
    for i, l in enumerate(site.strata[:-1]):
        base = site.strata[i + 1]["top"]
        if not tight(l) or tight(site.strata[i + 1]) or base >= dig or site.gwl <= base: continue
        if site.rock is not None and base <= site.rock: continue
        wt = sum(m["gamma"] * max(min(dig, m["top"]) - max(base, site.strata[k + 1]["top"] if k + 1 < len(site.strata) else -1e9), 0) for k, m in enumerate(site.strata))
        fs = wt / (GW * (site.gwl - base))
        if best is None or fs < best[0]: best = (float(fs), l["name"], base)
    return best


def overall(site, top, dig, toe, q, short=False):
    """Lowest simplified Bishop FoS of circles that pass at or below the wall toe (at x = 0, excavation on the left),
    EP1 6.2.1 and 7.2. The wall gives no shear. None where rock at the toe leaves no such circle."""
    H, D = top - dig, max(dig - toe, .1)
    if site.rock is not None and toe <= site.rock + .05: return None
    tops = np.array([s["top"] for s in site.strata]); tops[0] = 1e9
    bots = np.r_[tops[1:], -1e9]
    g, c, tp = (np.array([s.get(k, 0.0) for s in site.strata], float) for k in ("gamma", "c", "phi"))
    tp = np.tan(np.radians(tp))
    if short:
        for i, s in enumerate(site.strata):
            if s.get("su"): c[i], tp[i] = s["su"], 0.0
    hr, hl = min(site.gwl, top), min(site.gwl, dig)
    ht = toe if hr <= toe else toe + 2 * (hr - toe) * max(hl - toe, 0) / max((hr - toe) + (hl - toe), 1e-6)
    n, best = 30, None
    for xc in np.linspace(-1.2, .6, 10) * (H + D):
        for yc in top + np.linspace(.05, 2.5, 8) * (H + D):
            r0 = math.hypot(xc, yc - toe)
            for R in (r0, r0 + .15 * D, r0 + .5 * D, r0 + D):
                if site.rock is not None and yc - R < site.rock: continue
                xr = xc + math.sqrt(R * R - (yc - top) ** 2) if R > yc - top else -1
                xl = xc - math.sqrt(R * R - (yc - dig) ** 2)
                if xr <= .2 or xl >= -.2: continue
                e = np.linspace(xl, xr, n + 1)
                x, w = (e[:-1] + e[1:]) / 2, (xr - xl) / n
                yb = yc - np.sqrt(np.maximum(R * R - (x - xc) ** 2, 0))
                ys = np.where(x > 0, top, dig)
                if ((ys - yb) < -.01).any(): yb = np.minimum(yb, ys)
                W = (g[:, None] * np.maximum(np.minimum(ys, tops[:, None]) - np.maximum(yb, bots[:, None]), 0)).sum(0) * w + np.where(x > 0, q * w, 0)
                li = np.array([np.nonzero(tops >= y)[0][-1] for y in yb])
                f = np.minimum(np.abs(x) / D, 1)
                u = GW * np.maximum(np.where(x > 0, ht + (hr - ht) * f, ht + (hl - ht) * f) - yb, 0)
                u = np.where(tp[li] > 0, u, 0)
                sa = (x - xc) / R
                ca = np.sqrt(np.maximum(1 - sa * sa, 1e-6))
                drive = (W * sa).sum()
                if drive <= 0: continue
                F = 1.5
                for _ in range(30):
                    ma = np.maximum(ca + sa * tp[li] / F, .2)
                    Fn = ((c[li] * w + np.maximum(W - u * w, 0) * tp[li]) / ma).sum() / drive
                    if abs(Fn - F) < 1e-3: break
                    F = Fn
                if best is None or Fn < best: best = Fn
    return None if best is None else float(min(best, 99))


def _stage(site, top, dig, toe, q, struts, short=False):
    """Strut forces (kN/m) and largest wall moment (kNm/m) for one stage, hinges at struts below the first."""
    z, h, pa, pp, w = _profile(site, top, dig, toe, q, short=short)
    load = pa + w - pp / _fs(site, z, short)
    T = [0.0] * len(struts)
    if not struts:
        m = [(load[:k] * (z[:k] - z[k - 1])).sum() * h for k in range(1, len(z))]
        return T, max(m)
    M = 0.0
    for i, zs in enumerate(struts):
        upper = z > zs if i == 0 else None
        if i + 1 < len(struts):
            zb = struts[i + 1]
            sel = (z > zb) if i == 0 else (z <= zs) & (z > zb)
            r = (load[sel] * (z[sel] - zb)).sum() * h / (zs - zb)
            T[i] += r
            T[i + 1] += load[sel].sum() * h - r
        else:
            sel = np.ones(len(z), bool) if i == 0 else z <= zs
            # free-earth: stop at the depth where moments about the strut balance
            mom = np.cumsum(load * np.where(sel, zs - z, 0)) * h
            below = np.where((mom <= 0) & (z < dig))[0]
            end = below[0] if len(below) else len(z) - 1
            sel = sel & (np.arange(len(z)) <= end)
            if len(below) and end and mom[end - 1] > mom[end]:      # only the part of the last slice that is needed
                load = load.copy()
                load[end] *= mom[end - 1] / (mom[end - 1] - mom[end])
            r = load[sel].sum() * h
            T[i] += max(r, 0)
        idx = np.where(sel)[0]
        for k in idx[:: max(1, len(idx) // 60)]:
            part = idx[idx <= k]
            m = (load[part] * (z[part] - z[k])).sum() * h - (r * (zs - z[k]) if z[k] < zs else 0)
            M = max(M, abs(m))
    return T, M


def _chs(D, t):
    d = D - 2 * t
    A = math.pi / 4 * (D * D - d * d) / 100
    I = math.pi / 64 * (D ** 4 - d ** 4) / 1e4
    return A * 0.785, I, I / (D / 20)          # kg/m, cm4, cm3


def _pc(lam, py, a=5.5):
    """Compressive strength, Perry-Robertson, HK Steel Code / BS 5950 curve c."""
    lam0 = 0.2 * math.sqrt(math.pi ** 2 * E_STEEL / py)
    pe = math.pi ** 2 * E_STEEL / max(lam, 1) ** 2
    eta = max(a * (lam - lam0) / 1000, 0)
    f = (py + (eta + 1) * pe) / 2
    return pe * py / (f + math.sqrt(f * f - pe * py))


def _rect(poly):
    """Minimum rectangle: (origin, unit long axis, unit short axis, long, short)."""
    c = list(poly.minimum_rotated_rectangle.exterior.coords)
    e = [(c[i], c[i + 1]) for i in range(4)]
    L = [math.dist(*x) for x in e]
    k = 0 if L[0] >= L[1] else 1
    a, b = e[k]
    u = ((b[0] - a[0]) / L[k], (b[1] - a[1]) / L[k])
    c2 = e[k + 1][1]
    v = ((c2[0] - b[0]) / L[k + 1], (c2[1] - b[1]) / L[k + 1])
    return a, u, v, L[k], L[k + 1]


def diagonals(W, s):
    """Corner struts per corner so that the short side W is held at not more than spacing s."""
    return max(1, math.ceil((W / s - 1) / 2 - 1e-6))


def piping(site, toe):
    """FoS against piping at the wall toe with linear seepage, EP1 Fig 7.10. 99 where there is no upward flow."""
    d = site.fl - toe
    if site.gwl <= site.fl or d <= 0: return 99.0
    s = site.layer((toe + site.fl) / 2)
    head = 2 * (site.gwl - toe) * d / ((site.gwl - toe) + d) - d
    return (s["gamma"] - GW) * d / (GW * head)


def tied_design(site, line, top):
    """A tied-back wall, with up to three more layers where that brings every bond length within 10 m."""
    w = wall_design(site, line, top, site.q, tied=True)
    long = lambda x: max([r["fixed"] for r in x["supports"]] or [0])
    if site.p.get("strut_levels") is not None or site.p.get("strut_layers") is not None or long(w) <= 10: return w
    n, room = len(w["struts"]), top - site.p["first_strut_depth"] - site.fl - 1.2
    for k in range(n + 1, n + 4):
        if room / (k - 1) < 1.5: break             # layers closer than 1.5 m are not practical
        x = wall_design(site.at(strut_layers=k), line, top, site.q, tied=True)
        if long(x) < long(w): w = x
        if long(w) <= 10: break
    return w


def wall_design(site, line, top, q, tied=False, full=True):
    """Size an embedded wall on plan line `line` (Polygon), wall head at level `top`. `full` adds the overall stability
    search, which is slow; els_stage.py runs it once per wall length instead."""
    p, notes = site.p, []
    H = top - site.fl
    dig = site.fl - p["over_excavation"]
    # strut levels
    struts = []
    clear = 1.2 if tied else max(1.2, site.cap_t + 0.5)      # struts pass above the cap; tie-backs do not cross it
    if p.get("strut_levels") is not None:          # levels fixed by the user, or by the strut level study
        struts = sorted((round(float(z), 2) for z in p["strut_levels"] if z < top - .2), reverse=True)
        if any(z < site.fl + .5 for z in struts) or any(a - b < 1 for a, b in zip(struts, struts[1:])):
            raise ValueError("strut_levels must be at least 0.5 m above formation and 1 m apart")
    elif p.get("strut_layers") is not None:        # number of layers fixed by the user
        n = int(p["strut_layers"])
        if n:
            z1 = top - p["first_strut_depth"]
            zl = min(site.fl + clear, z1 - 1.5 * (n - 1))
            struts = [round(z1 - i * (z1 - zl) / max(n - 1, 1), 2) for i in range(n)]
    elif H > p["cantilever_max"]:
        z1 = top - p["first_strut_depth"]
        zl = site.fl + clear
        if z1 - zl < 1.5:                          # one layer, low enough to be useful and clear of the cap
            struts = [round(max(min(zl, z1), top - 1.5), 2)]
        else:
            n = math.ceil((z1 - zl) / p["max_strut_vspacing"] - 1e-6)
            struts = [round(z1 - i * (z1 - zl) / n, 2) for i in range(n + 1)]
        if struts[-1] - site.fl > 4.0:
            notes.append(("Major", f"Lowest strut is {struts[-1] - site.fl:.1f} m above formation because of the pile cap "
                                   "thickness. Consider a lower temporary strut replaced by the cast cap."))
    # embedment
    d = _embed(site, top, dig, q, struts[-1] if struts else None) + p["over_excavation"]
    if not struts:
        d *= 1.2                                   # EP1 7.3.1 simplified cantilever
    crit = "toe stability"
    clay = any(s.get("su") for s in site.strata)
    short = None
    if clay:                                       # total stress case, EP1 2.2.1 and Table 6.1
        try:
            short = (_embed(site, top, dig, q, struts[-1] if struts else None, True) + p["over_excavation"]) * (1 if struts else 1.2)
            if short > d: d, crit = short, "short-term toe stability"
        except ValueError:
            notes.append(("Major", "Short-term toe stability cannot be reached: the clay is too weak for FoS 2.0 on its undrained strength at any depth to 40 m. Improve the ground or change the support."))
    while p["water_model"] == "seepage" and piping(site, site.fl - d) < FS_HYD and d < 40:
        d += 0.1
        crit = "piping"
    toe = math.floor((site.fl - d) * 10) / 10
    W_, L_ = _rect(line)[4], _rect(line)[3]
    fos_all, target = None, SLOPE_FOS[int(p["consequence_category"])]
    def slip(): return min([f for f in [overall(site, top, dig, toe, q)] + ([overall(site, top, dig, toe, q, True)] if clay else []) if f is not None], default=None)
    if full:                                       # a deeper wall pushes the slip surface down, EP1 6.2.1
        toe0, fos_all = toe, slip()
        while fos_all is not None and fos_all < target and toe > toe0 - 6 and (site.rock is None or toe > site.rock):
            toe = round(toe - 1, 1); fos_all = slip(); crit = "overall stability"
        if fos_all is not None and fos_all < target:
            toe, crit = toe0, "toe stability"; fos_all = slip()
            notes.append(("Major", f"Overall stability FoS is {fos_all:.2f}, below {target:g}, and a wall 6 m deeper does not cure it. Improve the ground or change the scheme."))
    # wall type, EP1 3.2
    nmax = max([s.get("N", 0) for s in site.strata if s["top"] > toe] or [0])
    obstruct = any(s.get("obstructions") for s in site.strata if s["top"] > toe)
    kind = p.get("wall_type")
    why = "set by the user"
    socket = False
    if site.rock is not None and toe < site.rock:
        socket, toe = True, round(site.rock - 1.0, 1)
        notes.append(("Major", "The wall reaches rockhead before the soil embedment is achieved. The toe is drawn with the minimum "
                               "1.0 m socket (EP1 7.3.1); design the socket or shear pins."))
    if not kind:
        r = []
        if H > 10: r.append("excavation deeper than 10 m")
        if nmax > 30: r.append(f"SPT N up to {nmax} is above 30, hard to drive")
        if obstruct: r.append("obstructions expected")
        if socket: r.append("toe reaches rock")
        kind, why = ("pipe", "; ".join(r)) if r else ("sheet", "SPT N not above 30 and no obstructions, so a sheet pile wall is practicable")
    # stages
    lv = [s - p["below_strut"] for s in struts]
    stages, env, Mmax = [], [0.0] * len(struts), 0.0
    for k in range(len(struts) + 1):
        dg = lv[k] if k < len(struts) else dig
        T, M = _stage(site, top, dg, toe, q, struts[:k])
        stages.append(dict(struts=k, dig=round(dg if k < len(struts) else site.fl, 2), T=[round(float(t), 1) for t in T], M=round(float(M), 1)))
        if short is not None:
            Ts, Ms = _stage(site, top, dg, toe, q, struts[:k], True)
            T, M = [max(a, b) for a, b in zip(T, Ts)], max(M, Ms)
        for i, t in enumerate(T):
            env[i] = max(env[i], float(t))
        Mmax = max(Mmax, float(M))
    load_rule = None
    if len(struts) == 1:
        env = [ARCHING * t for t in env]
        load_rule = "limit equilibrium + 25% for arching"
    elif struts and not tied:
        app, soil = apparent(site, top, dig, q, struts)
        load_rule = f"larger of staged limit equilibrium and apparent pressure ({soil})"
        env = [max(a, b) for a, b in zip(env, app)]
    elif struts: load_rule = "staged limit equilibrium"
    # section
    Zreq = F_STRUCT * Mmax * 1000 / p["steel_py"]
    pick = walls.pick(kind, p, Zreq)
    for other in ("pipe", "bored"):
        if pick["Z"] < Zreq and not p.get("wall_type"):
            kind, why = other, f"no listed {walls.NAMES[kind].lower()} section carries the preliminary moment"
            pick = walls.pick(kind, p, Zreq)
    util = Zreq / pick["Z"]
    if util > 1:
        notes.append(("Major", f"No listed wall section carries the preliminary moment (utilisation {util:.2f}). Add a strut layer or use a stronger wall type."))
    if struts and max(env) <= 0:
        notes.append(("Query", "Strut forces came out as zero; check the soil parameters."))
    # lateral supports
    _, u, v, L, W = _rect(line)
    s = p["tieback_spacing"] if tied else p["strut_spacing"]
    if tied and env:                               # close the tie-backs up until the bond length is within 10 m
        per_m = max(env) / math.cos(math.radians(p["tieback_angle"])) * p["tieback_fos"] / (math.pi * p["tieback_hole"] * p["tieback_bond_kpa"])
        while s > 1.5 and per_m * s > 10: s -= 0.5
    sup = []
    for i, z in enumerate(struts):
        w_sec = next((x for x in WALING if x[2] * p["frame_py"] / 1000 >= F_STRUCT * env[i] * s * s / 9), None)
        row = dict(layer=i + 1, level=z, T=round(env[i], 0), spacing=s,
                   waling=(w_sec or WALING[-1])[0], waling_kg=(w_sec or WALING[-1])[1], waling_M=round(F_STRUCT * env[i] * s * s / 9))
        if not w_sec:
            notes.append(("Major", f"Waling at layer {i + 1} is overstressed; reduce the support spacing."))
        if tied:
            a = math.radians(p["tieback_angle"])
            F = env[i] * s / math.cos(a)
            phi = math.radians(site.layer(site.fl)["phi"])
            hgt = z - site.fl
            free = max(5.0, hgt * math.sin(math.pi / 4 - phi / 2) / math.sin(math.pi / 4 + phi / 2 + a) + 1.5)
            fixed = max(3.0, F * p["tieback_fos"] / (math.pi * p["tieback_hole"] * p["tieback_bond_kpa"]))
            row.update(F=round(F), free=round(free, 1), fixed=round(fixed, 1), reach=round((free + fixed) * math.cos(a), 1))
            if fixed > 10:
                notes.append(("Major", f"Tie-back layer {i + 1} needs a {fixed:.0f} m bond length, more than 10 m. Prove a higher bond by trial tests, use a larger hole, or add a layer where there is height for it."))
        else:
            le = W / math.ceil(W / p["max_strut_unsupported"] - 1e-9)
            N = F_STRUCT * env[i] * s
            Nd = N * math.sqrt(2)
            def ok(x, N, le): return x[1] * _pc(le * 100 / x[2], p["frame_py"]) / 10 * 0.85 >= N
            main = next((x for x in STRUT if ok(x, N, le)), None)
            nd = diagonals(W, s)
            ld = nd * W / (2 * nd + 1) * math.sqrt(2)
            ld /= math.ceil(ld / p["max_strut_unsupported"] - 1e-9)
            diag = next((x for x in STRUT if ok(x, Nd, ld)), None)
            if not main or not diag:
                notes.append(("Major", f"Strut layer {i + 1} is overstressed; reduce the spacing or add king posts."))
            m = main or STRUT[-1]
            row.update(N=round(N), Nd=round(Nd), main=m[0], main_kg=m[1] * .785, diag=(diag or STRUT[-1])[0], le=round(le, 1))
        sup.append(row)
    # base heave, EP1 Fig 7.7, only where a clay with su lies at or below formation
    hv = base_heave(site, top, site.fl, q, W_, L_)
    heave = hv and hv[0]
    if heave is not None and heave < FS_HEAVE:
        notes.append(("Major", f"Base heave FoS is {heave:.2f} ({hv[1]}), below 1.5, before any help from the wall below formation. " +
                      ("The wall passes through the clay; justify that in the detailed design." if toe <= hv[2] else "Take the wall through the clay or improve the ground.")))
    up = uplift(site, site.fl)
    if up and up[0] < FS_HYD:
        notes.append(("Query" if p["pressure_relief"] else "Major", f"Uplift FoS of the {up[1]} is {up[0]:.2f}, below 1.5, with the water pressure under it as before dewatering. " +
                      ("Pressure relief below the layer is assumed; design it and check the drawdown outside." if p["pressure_relief"] else "Relieve the pressure below the layer (relief holes or dewatering) or cut it off.")))
    if kind == "sheet" and nmax > 30:
        notes.append(("Major", f"SPT N reaches {nmax}. Pre-boring is needed to get the sheet piles to toe level."))
    fos_p = piping(site, toe) if p["water_model"] == "seepage" else None
    if socket:
        fos_p = None                               # the path is through rock: a cut-off question, not a soil one
        if site.gwl > site.fl: notes.append(("Query", "The wall is cut off in rock. Grout the rock fissures below the toe if the inflow needs it (EP1 3.2.6, 4.3.2)."))
    if fos_p is not None and fos_p < FS_HYD:
        notes.append(("Major", f"Piping FoS is {fos_p:.2f}, below 1.5. Provide a cut-off into rock (grout curtain) or a relief system."))
    low = struts[-1] if struts else None
    fos_t = toe_fos(site, top, dig, toe, q, low)
    fos_s = toe_fos(site, top, dig, toe, q, low, True) if clay else None
    keep = site.gwl
    site.gwl = min(keep + 1, site.egl)             # sensitivity to 1 m more water, EP1 6.5.1
    fos_w = toe_fos(site, top, dig, toe, q, low)
    site.gwl = keep
    tail = tail_ok(site, top, dig, toe, q)[0] if not struts and not socket else None
    if tail is False: notes.append(("Major", "The 20% extra embedment of the cantilever does not supply the toe force. Deepen the wall."))
    return dict(fos_toe=round(fos_t, 2), fos_short=None if fos_s is None else round(fos_s, 2), fos_water=round(fos_w, 2), fos_overall=None if fos_all is None else round(fos_all, 2),
                target_overall=target, uplift=up and round(up[0], 2), uplift_layer=up and up[1], heave_method=hv and hv[1], tail=tail, load_rule=load_rule, over=p["over_excavation"], socket=socket,
                kind=kind, why=why, H=round(H, 2), top=round(top, 2), toe=toe, embed=round(site.fl - toe, 1), governed_by="rock socket" if socket else crit,
                struts=struts, stages=stages, M=round(Mmax, 0), section=pick, util=round(util, 2), supports=sup, tied=tied,
                piping=None if fos_p is None else round(min(fos_p, 99), 2), heave=None if heave is None else round(heave, 2),
                ok=not any(n[0] == "Major" and ("overstressed" in n[1] or "No listed wall" in n[1] or "bond length" in n[1] or "Base heave" in n[1] or "Overall stability" in n[1] or "Uplift FoS" in n[1] or "Short-term toe" in n[1] or "Piping FoS" in n[1] or "20% extra" in n[1]) for n in notes),
                curtain=(kind in walls.CURTAIN and site.gwl > site.fl), q=round(q, 1), L=L, W=W, notes=notes)


# ---------------------------------------------------------------- open cut
def bishop(site, angle, H, base):
    """Lowest simplified-Bishop FoS for a straight cut of height H with toe at level `base`."""
    b = math.tan(math.radians(angle))
    crest = H / b
    tops = [s["top"] - base for s in site.strata]
    g, tp, c = (np.array([s.get(k, 0.0) for s in site.strata], float) for k in ("gamma", "phi", "c"))
    tp = np.tan(np.radians(tp))
    gw = site.gwl - base
    rock = -1e9 if site.rock is None else site.rock - base
    best = 99.0
    n = 24
    for xc in np.linspace(-0.2 * crest, 1.1 * crest, 10):
        for yc in np.linspace(1.05 * H, 3.5 * H, 9):
            rt = math.hypot(xc, yc)                       # through the toe
            for R in (rt * .9, rt * .96, rt, rt * 1.05, rt * 1.12):
                # entry on the crest and exit on the floor or face
                if R <= abs(yc - H) or yc - R < rock: continue
                xr = xc + math.sqrt(R * R - (yc - H) ** 2)
                if xr <= crest: continue
                if R >= rt:
                    xl = xc - math.sqrt(R * R - yc * yc)
                else:
                    A, B, C = 1 + b * b, -2 * (xc + yc * b), xc * xc + yc * yc - R * R
                    disc = B * B - 4 * A * C
                    if disc <= 0: continue
                    xl = (-B - math.sqrt(disc)) / (2 * A)
                    if xl < 0: continue
                e = np.linspace(xl, xr, n + 1)
                x, w = (e[:-1] + e[1:]) / 2, (xr - xl) / n
                ys = np.clip(x * b, 0, H)
                yb = yc - np.sqrt(np.maximum(R * R - (x - xc) ** 2, 0))
                if (ys - yb).max() < 0.3: continue
                W = np.zeros(n)
                for i in range(len(tops)):
                    hi = np.minimum(ys, tops[i] if i else 1e9)
                    lo = np.maximum(yb, tops[i + 1] if i + 1 < len(tops) else -1e9)
                    W += g[i] * np.maximum(hi - lo, 0) * w
                W += np.where(x > crest, site.q * w, 0)
                li = np.array([max([i for i in range(len(tops)) if tops[i] >= y] or [0]) for y in yb])
                # water table: formation at the toe, straight up to design GWL below the crest
                wt = np.minimum(np.interp(x, [0, max(crest, .1)], [0, max(gw, 0)]), ys) if gw > 0 else np.full(n, gw)
                u = GW * np.maximum(wt - yb, 0)
                sa = (x - xc) / R
                ca = np.sqrt(np.maximum(1 - sa * sa, 1e-6))
                drive = (W * sa).sum()
                if drive <= 0: continue
                F = 1.3
                for _ in range(25):
                    ma = np.maximum(ca + sa * tp[li] / F, 0.2)
                    Fn = ((c[li] * w + np.maximum(W - u * w, 0) * tp[li]) / ma).sum() / drive
                    if abs(Fn - F) < 1e-3: break
                    F = Fn
                best = min(best, Fn)
    # shallow slip parallel to the face in cohesionless soil, dry (drainage of the face is a drawing note);
    # with cohesion the circles above already cover it
    for s in site.cut_layers(base):
        if not s.get("c"):
            best = min(best, math.tan(math.radians(s["phi"])) / b)
    return float(best)


def cut_angle(site, H, base):
    """Steepest whole-degree angle meeting the target FoS, never above the 30 degree cap."""
    lim = [(site.p["max_cut_angle"], f"project cap of {site.p['max_cut_angle']:g} degrees")]
    lim += [(s["max_slope"], f"limit set for {s['name']}") for s in site.cut_layers(base) if s.get("max_slope")]
    a, why = min(lim, key=lambda x: x[0])
    target = SLOPE_FOS[int(site.p["consequence_category"])]
    a = int(a)
    first = bishop(site, a, H, base)
    f = first
    while f < target and a > 8:
        a -= 1
        f = bishop(site, a, H, base)
        why = f"FoS of {target:g} governs (at the {int(min(lim)[0])} degree limit FoS is only {first:.2f})"
    return dict(angle=a, fos=round(f, 2), target=target, why=why, ok=f >= target, fos_at_limit=round(first, 2))


def volume(poly, tan_b, H):
    """Simpson volume of a battered dig with base `poly`."""
    f = lambda h: poly.buffer(h / tan_b, join_style=2).area if tan_b else poly.area
    return H / 6 * (f(0) + 4 * f(H / 2) + f(H))


# ---------------------------------------------------------------- options
def sides(site, ring, need):
    """Room from each side of `ring` to the site boundary against the room `need`ed."""
    c = list(ring.exterior.coords)
    ccw = ring.exterior.is_ccw
    out = []
    for i, (a, b) in enumerate(zip(c[:-1], c[1:])):
        L = math.dist(a, b)
        n = ((b[1] - a[1]) / L, -(b[0] - a[0]) / L) if ccw else (-(b[1] - a[1]) / L, (b[0] - a[0]) / L)
        room = 1e9
        for t in (0, .25, .5, .75, 1):
            q = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            ray = LineString([(q[0] - n[0] * .01, q[1] - n[1] * .01), (q[0] + n[0] * 500, q[1] + n[1] * 500)])
            hit = ray.intersection(site.boundary)
            room = min(room, 0.0 if hit.is_empty else hit.length - .01)
        out.append(dict(side=i + 1, a=a, b=b, n=n, room=round(max(room, 0), 2), need=round(need, 2), outside=need > room + 0.01))
    return out


def _settle(site, ring, H):
    """Preliminary ground settlement: 0.3% He at the edge fading to zero at 2 He (EP1 8.4)."""
    out = []
    for n in site.neigh + site.util:
        x = ring.distance(n.get("poly") or n["line"])
        s = 1000 * site.p["settlement_ratio"] * H * max(0, 1 - x / (2 * H))
        out.append(dict(name=n["name"], distance=round(x, 1), settlement=round(s)))
    return out


def options(site):
    p, H, res = site.p, site.H, []
    ws = p["working_space"]
    toe_line = site.cap.buffer(ws, join_style=2)
    slope = cut_angle(site, H, site.fl)
    t = math.tan(math.radians(slope["angle"]))
    berms = 1.5 * math.floor((H - 0.01) / 7.5)
    run = H / t + berms
    crest = toe_line.buffer(run, join_style=2)
    sd = sides(site, toe_line, run)
    outside = crest.difference(site.boundary)
    leaves = outside.area > 0.5
    wall_only = [x["side"] for x in sd if x["outside"]]

    # wall line next to the pile cap, kept inside the boundary
    def place(hw):
        space = ws
        line = site.cap.buffer(space + hw, join_style=2)
        while not site.boundary.buffer(-p["boundary_margin"]).contains(line.buffer(hw, join_style=2)) and space > p["min_working_space"]:
            space = round(space - 0.1, 2)
            line = site.cap.buffer(space + hw, join_style=2)
        return space, line
    hw, extra = 0.35, []
    space, line = place(hw)
    w = wall_design(site, line, site.egl, site.q)
    if w["section"]["depth"] / 2 > hw:             # a thick concrete or pipe wall stands further out
        hw = w["section"]["depth"] / 2
        space, line = place(hw)
        w = wall_design(site, line, site.egl, site.q)
    if space < ws:
        extra.append(("Minor", f"Working space at the pile cap is reduced to {space:.1f} m to keep the wall inside the boundary."))
    inside = site.boundary.contains(line.buffer(hw, join_style=2))
    if not inside:
        extra.append(("Major", "There is no room for a wall between the pile cap and the site boundary, even with reduced working space. Set the cap back or cast it against the wall."))
    ratio = line.area / line.minimum_rotated_rectangle.area
    if ratio < 0.97:
        extra.append(("Major", "The excavation is not rectangular. Struts are drawn square across only; the strut and waling layout needs design."))

    def common(key, title, ring):
        return dict(key=key, title=title, ring=ring, settle=_settle(site, ring, H), notes=[], consents=[], outside=0.0, land=[], proposal=False)

    # A
    uneven = site.diff >= p["level_difference"]
    gap = f"The ground level differs by {site.diff:.1f} m between the sides ({max(site.side_levels):+.2f} to {min(site.side_levels):+.2f} mPD)" if uneven else ""
    A = common("A", walls.NAMES[w["kind"]] + " wall adjacent to the pile cap, " +
               (f"{len(w['struts'])} strut layer(s)" if w["struts"] else "cantilever"), line)
    A.update(type="wall", wall=w, space=space, volume=line.area * H, status="Feasible" if inside else "Not feasible",
             notes=extra + w["notes"], trigger=leaves)
    A["reason"] = (f"The open cut would cross the site boundary on side(s) {', '.join(map(str, wall_only)) or 'at corners'}, so the wall is placed next to the pile cap and all works stay inside the site."
                   if leaves else "The open cut fits inside the site, so this wall is a fallback rather than a necessity.")
    def unbalanced(o):
        """Struts from wall to wall on uneven ground: say so, and refuse a strut with no ground behind it on the low side."""
        st = o["wall"]["struts"]
        if not uneven or not st: return
        low = min(site.side_levels)
        hi = [z for z in st if z > low - .3]
        o["notes"].append(("Major", f"{gap}. Struts from wall to wall carry an unbalanced load (EP1 4.4.1); see the tied-back option and check the low side wall for the push from the high side."))
        if hi:
            o["notes"].append(("Major", f"The strut at {hi[0]:+.2f} mPD is above or within 0.3 m of the ground on the lowest side ({low:+.2f} mPD), so it has nothing to bear on there. Lower it or tie the high side back."))
            if o["status"] == "Feasible": o["status"] = "Needs further design"
    unbalanced(A)
    res.append(A)

    # B
    B = common("B", f"Open cut at {slope['angle']} degrees" + (" with temporary use of adjoining land" if leaves else " inside the site"), crest)
    B.update(type="cut", slope=slope, toe_line=toe_line, run=run, berms=berms, outside=round(outside.area, 1), sides=sd,
             volume=volume(toe_line, t, H))
    if any(x.get("su") for x in site.cut_layers(site.fl - H)):
        B["notes"].append(("Major", "The slope is checked with drained strengths only. Clay with su also needs a short-term (total stress) check."))
    if not slope["ok"]:
        B["notes"].append(("Major", f"The cut does not reach FoS {slope['target']} even at {slope['angle']} degrees."))
    clash = [n["name"] for n in site.neigh if n["poly"].intersects(crest)]
    left = outside
    refused = False
    for a in site.land:
        part = outside.intersection(a["poly"])
        if part.area < 0.5: continue
        left = left.difference(a["poly"])
        st = a.get("borrow", "unknown")
        B["land"].append(dict(name=a["name"], tenure=a.get("tenure", "unknown"), borrow=st, area=round(part.area, 1), poly=part))
        refused |= st == "no"
        B["consents"].append(f"{a['name']} ({part.area:.0f} m2, {a.get('tenure', 'tenure unknown')}): " + consent(a.get("tenure")))
    if left.area > 0.5:
        B["land"].append(dict(name="Land not identified", tenure="unknown", borrow="unknown", area=round(left.area, 1), poly=left))
        B["consents"].append(f"{left.area:.0f} m2 outside the boundary has no owner recorded: identify the tenure first.")
    if clash:
        B["notes"].append(("Major", "The cut runs into " + ", ".join(clash) + "."))
    cross = [u["name"] for u in site.util if u["line"].intersects(crest)]
    if cross:
        B["notes"].append(("Major", "The cut exposes " + ", ".join(cross) + ". Divert or support it with the owner's agreement."))
    unknown = any(x["borrow"] == "unknown" for x in B["land"])
    agreed = B["land"] and all(x["borrow"] == "agreed" for x in B["land"])
    if clash or refused or not slope["ok"]:
        B["status"] = "Not feasible"
    elif not leaves or agreed:
        B["status"] = "Feasible"
    else:
        B["status"] = "Subject to consent"
        if unknown: B["notes"].append(("Query", "Ask whether the adjoining land can be borrowed; no answer is recorded for all of it."))
    if site.gwl > site.fl:
        B["notes"].append(("Major", f"Formation is {site.gwl - site.fl:.1f} m below design groundwater and an open cut has no cut-off. Assess dewatering and drawdown settlement (PNAP APP-22)."))
    B["reason"] = (f"The cut needs {run:.1f} m beyond the toe line, which takes {outside.area:.0f} m2 outside the site boundary." if leaves
                   else f"The cut needs {run:.1f} m beyond the toe line and fits inside the site.")
    if B["status"] == "Not feasible":
        B["reason"] += " " + ("Existing structures are in the way." if clash else "The land is recorded as not available." if refused else "The slope is not stable at a practical angle.")
    res.append(B)

    # C: the hybrid if a useful batter fits inside the site, otherwise tie-backs
    room = min(x["room"] for x in sides(site, line.buffer(hw, join_style=2), 0)) - p["boundary_margin"] - p["batter_berm"]
    up = cut_angle(site, H / 2, site.egl - H / 2)
    tu = math.tan(math.radians(up["angle"]))
    h1 = min(room * tu, H / 2) if room > 0 and up["ok"] else 0
    if h1 >= 1.0:
        h1 = math.floor(h1 * 10) / 10
        w = wall_design(site, line, site.egl - h1, site.q + h1 * site.strata[0]["gamma"])
        top = line.buffer(hw + p["batter_berm"] + h1 / tu, join_style=2)
        C = common("C", f"Hybrid: {h1:.1f} m upper cut at {up['angle']} degrees inside the site, short wall below", top)
        C.update(type="hybrid", wall=w, slope=up, h1=h1, bench=line.buffer(hw + p["batter_berm"], join_style=2), line=line,
                 volume=line.area * (H - h1) + volume(line.buffer(hw + p["batter_berm"], join_style=2), tu, h1), notes=list(extra) + w["notes"], status="Feasible" if inside else "Not feasible")
        C["reason"] = f"Cutting the top {h1:.1f} m back inside the site lowers the wall height from {H:.1f} m to {H - h1:.1f} m without using other land."
        unbalanced(C)
        res.append(C)
    if h1 < 1.0 or p.get("include_tieback") or uneven:
        k = "C" if h1 < 1.0 else "E"
        ring = list(line.exterior.coords)
        sw = []
        for i, (a, b) in enumerate(zip(ring[:-1], ring[1:])):          # each side for its own ground level
            z = site.side_levels[i] if uneven and i < len(site.side_levels) else site.egl
            if z - site.fl < .5: sw.append(None); continue
            old = next((x for x in sw if x and abs(x["level"] - z) < .005), None)
            sw.append(dict(side=i + 1, level=z, wall=old["wall"] if old else tied_design(site.at(egl=z), line, z)))
        w = max((x["wall"] for x in sw if x), key=lambda x: x["H"])
        if w["struts"]:
            reach = max(r["reach"] for r in w["supports"])
            C = common(k, f"Tied-back wall adjacent to the pile cap, {len(w['struts'])} layer(s), no struts", line)
            zone = []
            for x, a, b in zip(sw, ring[:-1], ring[1:]):
                if not x or not x["wall"]["supports"]: continue
                L = math.dist(a, b); u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
                v = (u[1], -u[0]) if line.exterior.is_ccw else (-u[1], u[0])
                e = hw + max(r["reach"] for r in x["wall"]["supports"])
                x["zone"] = Polygon([a, b, (b[0] + v[0] * e, b[1] + v[1] * e), (a[0] + v[0] * e, a[1] + v[1] * e)])
                zone.append(x["zone"])
            zone = unary_union(zone).difference(site.boundary)
            C.update(type="tied", wall=w, reach=reach, volume=line.area * H, notes=list(extra) + [n for x in {id(x["wall"]): x for x in sw if x}.values() for n in ((v, (f"Side {x['side']}: " if uneven else "") + t) for v, t in x["wall"]["notes"])], outside=round(zone.area, 1), anchor_zone=zone, side_walls=sw)
            w["ok"] = all(x["wall"]["ok"] for x in sw if x)
            for a in site.land:
                if zone.intersection(a["poly"]).area > 0.5:
                    C["consents"].append(f"{a['name']} (underground only): " + consent(a.get("tenure"), True))
            rest = zone
            for a in site.land: rest = rest.difference(a["poly"])
            if rest.area > 0.5:
                C["consents"].append(f"{rest.area:.0f} m2 of the tie-back zone outside the boundary has no owner recorded: identify the tenure first.")
            hit = [n["name"] for n in site.neigh if n["poly"].intersects(zone)]
            if hit: C["notes"].append(("Major", "Tie-backs pass below " + ", ".join(hit) + ": check foundations and get the owner's permission."))
            cross = [f"{u['name']} on side {x['side']}" for u in site.util for x in sw if x and "zone" in x and u["line"].intersects(x["zone"]) and u.get("level", -99) < x["wall"]["struts"][0] + .5]
            if cross: C["notes"].append(("Major", "A tie-back may meet " + ", ".join(sorted(set(cross))) + ": survey the service and keep a clear distance."))
            C["status"] = "Not feasible" if not inside else "Subject to consent" if zone.area > 0.5 else "Feasible"
            C["reason"] = (gap + ", so struts across the pit would be out of balance. Each side is tied back for its own level. " if uneven else "") + f"Tie-backs reach {reach:.1f} m from the wall and leave the excavation free of struts."
        else:
            C = common(k, "Full-site open face: cantilever wall set back to the site boundary", site.boundary.buffer(-p["boundary_margin"] - hw, join_style=2))
            w = wall_design(site, C["ring"], site.egl, site.q)
            C.update(type="wall", wall=w, space=None, volume=C["ring"].area * H, notes=w["notes"], status="Feasible" if inside else "Not feasible")
            C["reason"] = "The wall follows the site boundary, which gives the widest working area around the pile cap."
        res.append(C)
    # F: raking struts to a pile cap cast first inside a berm
    if A["wall"]["struts"] and p.get("include_raking", True):
        import els_rake
        back = site.boundary.buffer(-p["boundary_margin"] - hw, join_style=2)
        lines = [("next to the pile cap", line)] + ([("just inside the site boundary", back)] if back.geom_type == "Polygon" and back.area > line.area * 1.05 and inside else [])
        x = els_rake.option(site, lines)
        F = common("F", f"Inclined (raking) struts to the part-built pile cap, wall {x.get('where', lines[0][0])}", x["line"])
        if x["ok"]:
            k = x["rk"]
            F.update(type="raking", wall=x["wall"], rk=k, geom=x["geom"], slope=x["geom"]["cut"], volume=x["line"].area * H, notes=x["notes"], status="Feasible" if inside else "Not feasible")
            F["reason"] = (f"The middle is dug first, leaving a soil berm at {k['berm_angle']} degrees that reaches {k['berm_run']:.1f} m from the wall. {k['core']:.0f} m2 of the pile cap is cast, then struts at up to {k['beta']:.0f} degrees bear on it. "
                           "No strut crosses the pit and no land outside is needed.")
            if uneven: F["notes"].append(("Major", f"{gap}. The struts on opposite sides do not balance, so the cap and piles must take the difference."))
            if ratio < .97 and x["line"] is line: F["notes"].append(("Major", "The excavation is not rectangular. Check the raking and corner strut layout by hand."))
        else:
            F.update(type="raking_no", status="Not feasible", volume=line.area * H)
            F["reason"] = x["why"]
        res.append(F)
    for o in res:
        o["proposal"] = o["key"] not in "AB"
        o["steel"] = _steel(o)
        if "wall" in o:
            worst = max([s["settlement"] for s in o["settle"]] or [0])
            if worst >= 25:
                o["notes"].append(("Major", f"Preliminary settlement at an adjoining feature is {worst} mm, at or above the 25 mm Action Level 3 in APP-137. A stiffer system or a site-specific assessment is needed."))
        if "wall" in o and not o["wall"]["ok"] and o["status"] != "Not feasible":
            o["status"] = "Needs further design"
            o["reason"] += " A preliminary strength or stability check is not met yet; see the review comments."
        if "wall" in o:
            l, w = o.get("line") or o["ring"], o["wall"]
            thick = site.cap.distance(site.boundary.exterior) - p["boundary_margin"] - p["min_working_space"] if inside else 0
            o["wall_study"] = walls.study(site, w, thick)
            b = next((x for x in o["wall_study"] if x["best"]), None)
            if b and not b["drawn"]: o["notes"].append(("Query", f"{b['name']} ({b['section']}) also suits this wall: {b['why']}. Set wall_type to '{b['kind']}' to draw it."))
            if o["type"] in ("wall", "hybrid") and w["struts"]:
                at = w["top"]
                o["strut_study"] = walls.strut_study(site, l, at, w["q"], w["struts"])
                b = next((x for x in o["strut_study"] if x["best"]), None)
                if b and not b["drawn"]:
                    now = next(x for x in o["strut_study"] if x["drawn"])
                    o["notes"].append(("Query", f"Strut levels: {b['name'].lower()} at {', '.join(f'{z:+.2f}' for z in b['levels'])} mPD needs about {b['steel']:.0f} t of steel against {now.get('steel', 0):.0f} t as drawn. Set strut_levels to draw it."
                                       if b["levels"] else "A cantilever wall also meets the preliminary checks."))
    rank = {"Feasible": 0, "Subject to consent": 1, "Needs further design": 2, "Not feasible": 3}
    major = lambda o: sum(n[0] == "Major" for n in o["notes"])
    best = min(res, key=lambda o: (rank[o["status"]], major(o), o["steel"], o["volume"]))
    return dict(options=res, best=best["key"] if rank[best["status"]] < 2 else None, leaves=leaves, sides=sd, slope=slope, crest=crest, toe_line=toe_line)


def consent(tenure, underground=False):
    t = (tenure or "").lower()
    if t.startswith("gov"):
        if underground:
            return ("LandsD streamlined arrangement (BD circular letter 7.7.2026): temporary, retractable or easily breakable reinforcement, "
                    "de-stressed after use, deed of indemnity, plans approved by BD first.")
        return ("LandsD permission and an excavation permit under Cap. 28. LandsD's stated practice is to keep excavation works inside the lot, "
                "and its 2026 streamlined arrangement covers underground reinforcement only, not a surface cut.")
    if t.startswith("road"):
        return "Highways Department excavation permit, with traffic arrangements agreed; street projection may need BO s.31(1)/s.42 exemption."
    if t.startswith("priv"):
        return "Written permission of the adjoining lot owner before works start, with reinstatement terms."
    return "Establish the tenure, then obtain the owner's written permission."


def _steel(o):
    if "wall" not in o: return 0.0
    w = o["wall"]
    if o.get("side_walls"):
        c = list(o["ring"].exterior.coords)
        t = 0.0
        for x, a, b in zip(o["side_walls"], c[:-1], c[1:]):
            if x: t += math.dist(a, b) * ((x["level"] - x["wall"]["toe"]) * x["wall"]["section"]["kgm2"] + sum(r["waling_kg"] for r in x["wall"]["supports"])) / 1000
        return round(t, 1)
    if o["type"] == "raking":
        per = o["ring"].exterior.length
        return round(per * ((w["top"] - w["toe"]) * w["section"]["kgm2"] + w["supports"][0]["waling_kg"]) / 1000 + sum(x["n"] * x["len"] * x["kg"] for x in o["rk"]["sides"]) / 1000
                     + sum(x["L"] * x["kg"] for x in o["rk"]["corners"]) / 1000, 1)
    per = 2 * (w["L"] + w["W"])
    t = per * (w["top"] - w["toe"]) * w["section"]["kgm2"] / 1000
    for s in w["supports"]:
        t += per * s["waling_kg"] / 1000
        if not w["tied"]:
            t += max(1, round(w["L"] / s["spacing"]) - 1) * w["W"] * s["main_kg"] / 1000
    return round(t, 1)
