"""Wall type and strut level studies for one wall: which wall types suit the site, the smallest section of each that
carries the moment, and how the design changes with the number and level of the struts.

Wall types and their usual ranges: GEO Publication No. 1/2023 (EP1), 3.2. Concrete sections: Code of Practice for
Structural Use of Concrete 2013 stress block. Scheme stage only.
"""
import math
from copy import copy

GRAV = 9.81
FCU, FY, COVER = 35.0, 500.0, 0.075        # assumed concrete grade, bar grade and cover (m)
EC = (3.46 * math.sqrt(FCU) + 3.21) * 1e6  # kPa, HK concrete code 3.1.5
ES = 205e6

NAMES = {"planking": "Channel planking", "sheet": "Sheet pile", "soldier": "Soldier pile", "pipe": "Pipe pile", "bored": "Bored pile", "diaphragm": "Diaphragm"}
CURTAIN = ("soldier", "pipe", "bored")     # gaps between the piles: a grout curtain is needed below the water table

# Channels with the web along the wall bend about their weak axis (EP1 Fig 3.1).  name, kg/m, Iyy cm4, Zyy cm3, width m along the wall, depth m
CHANNEL = [("PFC 150x90x24", 23.9, 253, 44.4, .15, .09), ("PFC 200x90x30", 29.7, 314, 53.4, .20, .09), ("PFC 300x100x46", 45.5, 568, 81.7, .30, .10)]
# name, kg/m, I cm4, Z cm3 (elastic), depth m, flange width m
SOLDIER = [("UC 305x305x97", 96.9, 22250, 1445, .308, .305), ("UC 305x305x158", 158.1, 38750, 2369, .327, .311), ("UB 610x305x179", 179.0, 153000, 4935, .620, .307), ("UB 610x305x238", 238.1, 209500, 6589, .636, .311)]
BORED = [(.6, .75), (.75, .9), (.9, 1.05), (1.0, 1.2), (1.2, 1.4), (1.5, 1.7)]      # diameter, spacing m
DWALL = [.8, 1.0, 1.2, 1.5]


def circle_moment(D, ratio, n=24):
    """Ultimate moment (kNm) of a round section with n bars, no axial load: 0.45 fcu over 0.9x, bars by plane strain."""
    As = ratio * math.pi * D * D / 4 / n
    r = D / 2 - COVER - .032
    ys = [r * math.cos(2 * math.pi * (i + .5) / n) for i in range(n)]
    def solve(x):
        a = min(.9 * x, D)
        h = D / 2 - a                       # the block lies above this height from the centre
        th = math.acos(max(-1, min(1, 2 * h / D)))
        A = D * D / 4 * (th - math.sin(th) * math.cos(th))
        yc = (D ** 3 / 12 * math.sin(th) ** 3) / A if A > 1e-9 else 0
        C = .45 * FCU * 1000 * A
        F, M = C, C * yc
        for y in ys:
            e = .0035 * (x - (D / 2 - y)) / x
            s = max(-.87 * FY, min(.87 * FY, e * 2e5)) * 1000 * As
            F += s; M += s * y
        return F, M
    lo, hi = .01 * D, D
    for _ in range(60):
        m = (lo + hi) / 2
        if solve(m)[0] > 0: hi = m
        else: lo = m
    return solve(lo)[1]


def slab_moment(h, ratio):
    """Ultimate moment (kNm/m) of a wall panel with tension steel ratio As/(1000h), singly reinforced, K not above 0.156."""
    d = h - COVER - .02
    T = ratio * h * .87 * FY * 1000
    z = min(d - T / (.45 * FCU * 1000) / 2, .95 * d)
    return min(T * z, .156 * d * d * FCU * 1000)


def catalogue(kind, p):
    """Sections of one wall type, smallest first. Z is the modulus per metre that the steel check uses; for concrete it is
    the steel modulus with the same moment capacity. EI in kNm2 per metre."""
    import els_calc as c
    out = []
    add = lambda name, kg, I, Z, depth, spacing=None, EI=None, conc=0.0: out.append(
        dict(name=name, kgm2=kg, I=I, Z=Z, depth=depth, spacing=spacing, EI=round(ES * I * 1e-8 if EI is None else EI), conc=conc, Mcap=round(Z * p["steel_py"] / 1000)))
    if kind == "planking":
        for n, kg, I, Z, b, d in CHANNEL: add(n, kg / b, I / b, Z / b, d)
    elif kind == "sheet":
        names = [s[0] for s in c.SHEET]
        for n, kg, I, Z, d in c.SHEET[names.index(p["min_sheet"]):]: add(n, kg, I, Z * p["u_pile_factor"], d, EI=ES * I * 1e-8 * p["u_pile_factor"])
    elif kind == "soldier":
        for n, kg, I, Z, d, b in SOLDIER:
            s = math.floor(min(3 * b, .9) * 10 + 1e-6) / 10
            add(f"{n} @ {s * 1000:.0f} c/c", kg / s, I / s, Z / s, d, s)
    elif kind == "pipe":
        for D, t, s in c.PIPE:
            kg, I, Z = c._chs(D, t)
            add(f"CHS {D:g}x{t:g} @ {s * 1000:.0f} c/c", kg / s, I / s, Z / s, D / 1000, s)
    elif kind == "bored":
        for D, s in BORED:
            for r in (.01, .02, .03):
                M = circle_moment(D, r) / s
                add(f"{D * 1000:.0f} dia. @ {s * 1000:.0f} c/c, {r * 100:.0f}% steel", r * math.pi * D * D / 4 * 7850 * 1.2 / s, math.pi * D ** 4 / 64 / s * 1e8, M * 1000 / p["steel_py"], D, s,
                    .5 * EC * math.pi * D ** 4 / 64 / s, math.pi * D * D / 4 / s)
    elif kind == "diaphragm":
        for h in DWALL:
            for r in (.004, .008, .012):
                M = slab_moment(h, r)
                add(f"{h * 1000:.0f} thick, {r * 100:.1f}% steel each face", 2 * r * h * 7850 * 1.2, h ** 3 / 12 * 1e8, M * 1000 / p["steel_py"], h, None, .5 * EC * h ** 3 / 12, h)
    else: raise ValueError(f"wall_type '{kind}' is not one of {', '.join(NAMES)}")
    return out


def pick(kind, p, Zreq):
    """First section that carries the moment; the strongest one if none does."""
    cat = catalogue(kind, p)
    return dict(next((s for s in cat if s["Z"] >= Zreq), max(cat, key=lambda s: s["Z"])))


def study(site, w, room=None):
    """One row per wall type for the wall `w` from wall_design. `room` is the width free for the wall between the smallest
    working space and the boundary."""
    p, H, toe = site.p, w["H"], w["toe"]
    lay = [s for i, s in enumerate(site.strata) if s["top"] > toe]
    N = max([s.get("N", 0) for s in lay] or [0])
    Nlow = min([s.get("N", 99) for s in lay] or [99])
    wet, obs = site.gwl > site.fl, any(s.get("obstructions") for s in lay)
    soft = [s["name"] for s in lay if s.get("su") and s["su"] < 15]
    Zreq = w["M"] * 1.4 * 1000 / p["steel_py"]
    rows = []
    for kind in NAMES:
        s = pick(kind, p, Zreq)
        util = Zreq / s["Z"]
        no, cond = [], []
        if util > 1.005: no.append("no listed section carries the moment")
        if room is not None and s["depth"] > room + 1e-6: no.append(f"needs {s['depth']:.2f} m, only {max(room, 0):.2f} m of room")
        if w["socket"] and kind in ("planking", "sheet"): no.append("toe reaches rock")
        if kind == "planking":
            if H > 4: no.append(f"deeper than the usual 4 m ({H:.1f} m)")
            if N > 30: no.append(f"SPT N up to {N}")
            if wet: cond.append("not watertight: weld the joints and control the water")
        if kind == "sheet":
            if H > 15: cond.append("deeper than the usual 3 to 15 m")
            if N > 120: no.append(f"SPT N up to {N}")
            elif N > 30: cond.append(f"SPT N up to {N}: hammer driving or pre-boring")
        if kind in ("planking", "sheet") and obs: cond.append("pre-bore through the obstructions")
        if kind == "soldier":
            if H > 20: cond.append("deeper than the usual 20 m")
            if Nlow < 30: cond.append("best in dense soil (N above 30); close spacing and short lagging lifts in loose soil")
            if wet: cond.append("grout curtain and drained lagging")
        if kind == "pipe" and wet: cond.append("grout curtain, or interlocking pipes")
        if kind == "bored" and wet: cond.append("grout curtain, or secant piles")
        if kind == "diaphragm" and soft: cond.append("trench stability in " + ", ".join(soft))
        usual = {"planking": H <= 4, "sheet": 3 <= H <= 15, "soldier": H <= 20, "pipe": H > 10, "bored": H > 15, "diaphragm": H > 15}[kind]
        if not usual and kind in ("pipe", "bored", "diaphragm"): cond.append(f"stronger than usual for {H:.1f} m; choose it for stiffness, noise, rock or obstructions")
        cs = s["EI"] / (GRAV * max((H if not w["struts"] else H / (len(w["struts"]) + .5)), 1) ** 4)
        rows.append(dict(kind=kind, name=NAMES[kind] + " wall", section=s["name"], util=round(util, 2), kgm2=round(s["kgm2"]), conc=round(s["conc"], 2), EI=s["EI"], stiff=round(cs, 1), depth=round(s["depth"], 2),
                         verdict="Not suitable" if no else "With conditions" if cond else "Suitable", why="; ".join(no + cond) or "within its usual range", drawn=kind == w["kind"]))
    ok = [r for r in rows if r["verdict"] != "Not suitable"]
    best = next((r for r in ok if r["verdict"] == "Suitable"), None) or next((r for k in ("sheet", "pipe", "planking", "soldier", "bored", "diaphragm") for r in ok if r["kind"] == k), None)
    for r in rows: r["best"] = r is best
    return rows


def sizes(site, w, kind):
    """Every listed section of one type with the moment it can carry."""
    Zreq = w["M"] * 1.4 * 1000 / site.p["steel_py"]
    return [dict(name=s["name"], kgm2=round(s["kgm2"]), Mcap=s["Mcap"], util=round(Zreq / s["Z"], 2), EI=s["EI"]) for s in catalogue(kind, site.p)]


def strut_sets(site, top):
    """Strut arrangements to compare: none, one layer at three levels, two and three layers. Levels in mPD."""
    H, p = top - site.fl, site.p
    hi, lo = round(top - p["first_strut_depth"], 2), round(site.fl + max(1.2, site.cap_t + .5), 2)
    lo = max(lo, site.fl + 1.2)
    out = [("No strut (cantilever)", [])] if H <= 5 else []
    if hi <= lo: return out + [("1 layer", [round(max(min(lo, hi), top - 1.5), 2)])]
    out.append(("1 layer, high", [hi]))
    if hi - lo >= 1: out.append(("1 layer, middle", [round((hi + lo) / 2, 2)]))
    out.append(("1 layer, just above the cap", [lo]))
    if hi - lo >= 1.5: out.append(("2 layers", [hi, lo]))
    if hi - lo >= 3: out.append(("3 layers", [hi, round((hi + lo) / 2, 2), lo]))
    return out


def strut_study(site, line, top, q, drawn=None):
    import els_calc as c
    rows = []
    sets = strut_sets(site, top)
    if drawn is not None and not any(len(z) == len(drawn) and all(abs(a - b) < .02 for a, b in zip(z, drawn)) for _, z in sets): sets.append(("As drawn", list(drawn)))
    for name, z in sets:
        s = copy(site); s.p = dict(site.p, strut_levels=z, strut_layers=None)
        same = drawn is not None and len(z) == len(drawn) and all(abs(a - b) < .02 for a, b in zip(z, drawn))
        try: w = c.wall_design(s, line, top, q, full=False)
        except ValueError:
            rows.append(dict(name=name, levels=z, ok=False, why="no stable toe depth", drawn=same)); continue
        bad = [t for v, t in w["notes"] if v == "Major" and ("overstressed" in t or "No listed wall" in t)]
        first = top - (z[0] - s.p["below_strut"]) if z else top - site.fl
        why = []
        if bad: why.append("member overstressed")
        if z and first > 5: why.append(f"wall stands {first:.1f} m unsupported in the first dig; expect large movement")
        if not z and first > s.p["cantilever_max"]: why.append(f"{first:.1f} m cantilever; expect large movement")
        low = min(site.side_levels) if site.side_levels else None
        if z and low is not None and z[0] > low - .3: why.append(f"top strut is above or close to the lowest ground ({low:+.2f})")
        rows.append(dict(name=name, levels=z, T=[x["T"] for x in w["supports"]], N=[x["N"] for x in w["supports"]], struts=[x["main"] for x in w["supports"]], M=w["M"], toe=w["toe"], section=w["section"]["name"],
                         steel=c._steel(dict(type="wall", wall=w)), first=round(first, 1), ok=not why, why="; ".join(why) or "meets the preliminary checks", drawn=same))
    good = [r for r in rows if r["ok"]]
    best = min(good, key=lambda r: r["steel"]) if good else None
    for r in rows: r["best"] = r is best
    return rows
