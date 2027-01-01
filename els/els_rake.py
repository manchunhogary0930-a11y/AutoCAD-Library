"""Inclined (raking) strut option: the middle is dug first behind a soil berm of 30 degrees at most, part of the pile cap
is cast, and struts slope from the waling down to it. Corner struts hold the wall near the corners.

GEO Publication No. 1/2023 (EP1): 3.3.2, 4.4.1, 4.4.2, 4.4.3, 7.6.2. Scheme stage only; one level of raking struts.
"""
import math

from shapely.geometry import LineString

import els_calc as calc

GRAV = 9.81
CUT = {}                                       # berm angle by height, cleared for every site


def hold_down(site, w, top, toe):
    """Friction (kN/m) on both faces of the wall below the dig, active pressure and 2/3 phi', and the wall weight."""
    F, dz = 0.0, .1
    n = max(1, int(round((site.fl - toe) / dz)))
    for i in range(n):
        z = site.fl - (i + .5) * (site.fl - toe) / n
        s = site.layer(z); f = math.radians(s["phi"])
        k = math.tan(math.pi / 4 - f / 2) ** 2 * math.tan(2 * f / 3) * (site.fl - toe) / n
        for lvl in (top, site.fl):
            sv = sum(l["gamma"] * max(min(lvl, l["top"] if j else 1e9) - max(z, site.strata[j + 1]["top"] if j + 1 < len(site.strata) else -1e9), 0) for j, l in enumerate(site.strata))
            F += k * max(sv - calc.GW * max(min(site.gwl, lvl) - z, 0), 0)
    return F, w["section"]["kgm2"] * (top - toe) * GRAV / 1000


def berm_level(crest, width, angle, fl, reach):
    """Raised formation that stands for the berm: the lowest ground in the passive wedge, each drop counted in proportion
    to how near it is to the wall (EP1 4.4.2)."""
    t, best = math.tan(math.radians(angle)), crest
    n = 60
    for i in range(n + 1):
        x = reach * i / n
        drop = min(max(x - width, 0) * t, crest - fl)
        best = min(best, crest - drop * (1 - x / reach))
    return best


def first_dig(site, line, g, width):
    """The wall standing over the berm before the struts are in. Returns (raised formation, wall)."""
    d, kp = 3.0, math.tan(math.pi / 4 + math.radians(site.layer(g["zb"])["phi"]) / 2)
    for _ in range(10):
        eff = berm_level(g["zb"], width, g["cut"]["angle"], site.fl, max(d * kp, .5))
        s0 = site.at(fl=round(eff, 2), strut_levels=[], strut_layers=None, over_excavation=0.0)
        w0 = calc.wall_design(s0, line, site.egl, site.q, full=False)
        new = g["zb"] - w0["toe"]
        if abs(new - d) < .1: break
        d = new
    return eff, s0, w0


def geometry(site, line, depth, zw, width):
    """Berm and first stage cap for waling level zw and a berm `width` wide at the top. core is None if no part of the cap is clear."""
    p = site.p
    face = line.buffer(-depth / 2, join_style=2)
    zr = site.fl + (site.cap_t / 2 if site.cap_t else .5)
    zb = zw - p["berm_clear"]
    dry = site.at(); dry.gwl, dry.q = min(site.gwl, site.fl), 0.0         # the pit is drained inside the wall, and no plant or stockpile stands on the berm
    for _ in range(4):
        key = round(zb - site.fl, 2)
        if key not in CUT.setdefault(id(site), {}): CUT[id(site)][key] = calc.cut_angle(dry, key, site.fl)
        cut = CUT[id(site)][key]
        run = width + (zb - site.fl) / math.tan(math.radians(cut["angle"]))
        core = site.cap.intersection(face.buffer(-(run + p["berm_clear"]), join_style=2))
        if core.is_empty or core.geom_type != "Polygon": return dict(core=None, run=run, zb=zb, cut=cut, face=face, zr=zr, width=0.0)
        rect = calc._rect(core)
        x0 = min(face.exterior.distance(LineString([a, b])) for a, b in zip(list(core.exterior.coords)[:-1], list(core.exterior.coords)[1:]))
        new = zw - max(p["berm_clear"], width * (zw - zr) / max(x0, .1) + .3)       # the strut must clear the edge of the berm
        if abs(new - zb) < .02: break
        zb = round(new, 2)
    return dict(core=core, run=run, zb=zb, cut=cut, face=face, zr=zr, width=rect[4], crest=face.buffer(-width, join_style=2), toe=face.buffer(-run, join_style=2))


def layout(site, g, s):
    """Raking struts square to each side of the wall in front of the first stage cap, and corner struts beside them."""
    c = list(g["face"].exterior.coords)[:-1]
    n, core, rk, cs, sides = len(c), g["core"], [], [], []
    ccw = g["face"].exterior.is_ccw
    for i, a in enumerate(c):
        b = c[(i + 1) % n]
        L = math.dist(a, b)
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        v = (-u[1], u[0]) if ccw else (u[1], -u[0])
        t = [(x - a[0]) * u[0] + (y - a[1]) * u[1] for x, y in core.exterior.coords]
        off = min((x - a[0]) * v[0] + (y - a[1]) * v[1] for x, y in core.exterior.coords)
        t0, t1 = max(min(t), 0), min(max(t), L)
        m = max(1, math.ceil((t1 - t0) / s - 1e-6))
        sides.append(dict(a=a, b=b, L=L, u=u, v=v, t0=t0, t1=L - t1, run=off, n=m, s=(t1 - t0) / m))
        for j in range(m):
            q = t0 + (t1 - t0) * (j + .5) / m
            f = (a[0] + u[0] * q, a[1] + u[1] * q)
            rk.append((i, f, (f[0] + v[0] * off, f[1] + v[1] * off)))
    for i, S in enumerate(sides):
        P = sides[i - 1]
        x, y = S["t0"], P["t1"]                                # lengths beside the corner that have no raking strut
        m = max(1, math.ceil(max(x, y) / s - 1e-6))
        for j in range(m):
            f = (j + .5) / m
            A = (S["a"][0] + S["u"][0] * x * f, S["a"][1] + S["u"][1] * x * f)
            B = (S["a"][0] - P["u"][0] * y * f, S["a"][1] - P["u"][1] * y * f)
            d = math.dist(A, B)
            # force from each end: length carried over the sine of the angle to that waling
            cs.append(dict(corner=i, a=A, b=B, L=d, k=max(x / m / (y * f / d), y / m / (x * f / d)), thrust=max(x / m * x / y, y / m * y / x)))
    return sides, rk, cs


def member(N, L, p):
    """Lightest strut for the factored force over the unsupported length, as in wall_design."""
    le = L / math.ceil(L / p["max_strut_unsupported"] - 1e-9)
    return next((x for x in calc.STRUT if x[1] * calc._pc(le * 100 / x[2], p["frame_py"]) / 10 * .85 >= N), None), le


def option(site, lines):
    """Design numbers and geometry for the first wall line in `lines` [(name, polygon)] with room for the berm and a
    first stage cap. Returns dict(ok, why, wall, line, geom, rk, notes)."""
    CUT.clear()
    p = site.p
    clear = site.fl + site.cap_t + .5
    zs = [round(site.egl - d, 2) for d in (1.0, 1.5, 2.0, 2.5, 3.0) if site.egl - d >= max(clear, site.fl + 1.5)] or [round(max(min(clear, site.egl - 1), site.egl - 1.5), 2)]
    if site.side_levels:                                     # the waling needs ground behind it on the lowest side too
        low = min(site.side_levels) - .5
        zs = [z for z in zs if z <= low] or [round(max(min(clear, low), site.fl + 1), 2)]
    tried = []
    for where, line in lines:
        best = None
        for zw in zs:
            s1 = site.at(strut_levels=[zw], strut_layers=None)
            try: w = calc.wall_design(s1, line, site.egl, site.q, full=False)
            except ValueError: continue
            for k in range(5):
                bw = p["berm_width"] + 1.5 * k                  # a wider berm holds the wall better but leaves less cap to cast
                g = geometry(site, line, w["section"]["depth"], zw, bw)
                tried.append((g["width"], where, g["run"]))
                if g["core"] is None or g["width"] < p["min_core"]: break
                try: eff, s0, w0 = first_dig(site, line, g, bw)
                except ValueError: continue
                score = max(w["M"], w0["M"])
                if best is None or score < .97 * best[0]: best = (score, zw, w, g, bw, eff, s0, w0)
        if best: break
    if not best:
        k = max(tried, default=(0, lines[0][0], 0))
        return dict(ok=False, why=f"The berm needs {k[2]:.1f} m from the wall and leaves {k[0]:.1f} m of pile cap to cast first; more than {p['min_core']:g} m is needed.", where=k[1], line=lines[0][1])
    _, zw, w, g, bw, eff, s0, w0 = best
    notes = []
    s1 = site.at(strut_levels=[zw], strut_layers=None)
    w = calc.wall_design(s1, line, site.egl, site.q)                # with the overall stability search
    if w0["toe"] < w["toe"]: w["toe"], w["governed_by"] = w0["toe"], "first dig over the berm"
    M = max(w["M"], w0["M"])
    T = w["supports"][0]["T"]
    s = p["strut_spacing"]
    sides, rk, cs = layout(site, g, s)
    for S in sides:
        S["beta"] = math.degrees(math.atan2(zw - g["zr"], S["run"]))
        S["len"] = math.hypot(zw - g["zr"], S["run"])
        S["N"] = calc.F_STRUCT * T * S["s"] / math.cos(math.radians(S["beta"]))
        m, S["le"] = member(S["N"], S["len"], p)
        S["sec"], S["kg"] = (m or calc.STRUT[-1])[0], (m or calc.STRUT[-1])[1] * .785
        S["V"] = T * math.tan(math.radians(S["beta"]))
        if not m: notes.append(("Major", "A raking strut is overstressed; reduce the strut spacing."))
    beta = max(S["beta"] for S in sides)
    V = max(S["V"] for S in sides)
    if beta > p["max_rake"]: notes.append(("Major", f"The raking strut angle is {beta:.0f} degrees, above {p['max_rake']:g}. Lower the waling or move the base away."))
    for c in cs:
        c["N"] = calc.F_STRUCT * T * c["k"]
        m, c["le"] = member(c["N"], c["L"], p)
        c["sec"], c["kg"] = (m or calc.STRUT[-1])[0], (m or calc.STRUT[-1])[1] * .785
        if not m: notes.append(("Major", "A corner strut is overstressed; reduce the strut spacing."))
    # the wall must not be lifted: deepen it until weight and friction exceed the upward force
    need, toe0 = p["hold_fos"], w["toe"]
    F, G = hold_down(site, w, site.egl, w["toe"])
    while (F + G) / V < need and w["toe"] > toe0 - 8 and not w["socket"]:
        w["toe"] = round(w["toe"] - .5, 1); w["governed_by"] = "uplift from the raking struts"
        F, G = hold_down(site, w, site.egl, w["toe"])
    hold = (F + G) / V
    if hold < need - .005: notes.append(("Major", f"The raking struts lift the wall: weight and friction give FoS {hold:.2f}, below {need:g}. Flatten the struts or hold the wall down."))
    # section for the larger moment
    Z = calc.F_STRUCT * M * 1000 / p["steel_py"]
    sec = calc.walls.pick(w["kind"], p, Z)
    for kind in ("pipe", "bored"):
        if sec["Z"] < Z and not p.get("wall_type"): w["kind"], sec = kind, calc.walls.pick(kind, p, Z)
    w["curtain"] = w["kind"] in calc.walls.CURTAIN and site.gwl > site.fl
    w.update(M=round(M), section=sec, util=round(Z / sec["Z"], 2), embed=round(site.fl - w["toe"], 1))
    notes += [n for n in w["notes"] if "No listed wall" not in n[1]]
    if w["util"] > 1: notes.append(("Major", f"No listed wall section carries the preliminary moment (utilisation {w['util']:.2f}). Use a stronger wall type."))
    t0 = None if w["socket"] else calc.toe_fos(s0, site.egl, s0.fl, w["toe"], site.q, None)
    keep = site.at(strut_levels=[zw]); dig = site.fl - p["over_excavation"]
    if not w["socket"]:
        w["fos_toe"] = round(calc.toe_fos(keep, site.egl, dig, w["toe"], site.q, zw), 2)
        if w["fos_short"] is not None: w["fos_short"] = round(calc.toe_fos(keep, site.egl, dig, w["toe"], site.q, zw, True), 2)
        if w["piping"] is not None: w["piping"] = round(calc.piping(site, w["toe"]), 2)
        keep.gwl = min(site.gwl + 1, site.egl)
        w["fos_water"] = round(calc.toe_fos(keep, site.egl, dig, w["toe"], site.q, zw), 2)
    w["fos_first"] = None if t0 is None else round(t0, 2)
    if not g["cut"]["ok"]: notes.append(("Major", "The berm does not reach the target factor of safety at any practical angle."))
    thrust = calc.F_STRUCT * T * max(sum(c["thrust"] for c in cs if c["corner"] == i) for i in range(len(sides)))
    notes += [("Query", f"Corner struts push along the waling, about {thrust:.0f} kN factored at one corner. Show shear stops or welds; do not rely on wall friction alone (EP1 4.4.1)."),
              ("Query", f"The part-built pile cap takes up to {max(T * (S['L'] - S['t0'] - S['t1']) for S in sides):.0f} kN from one side. The RSE must check the cap and piles for it, balanced and with one side not yet loaded (EP1 4.4.1).")]
    w["struts"], w["notes"] = [zw], notes
    w["ok"] = not any(k == "Major" for k, _ in notes)
    return dict(ok=True, where=where, line=line, wall=w, notes=notes, geom=dict(g, rk=rk, cs=cs),
                rk=dict(level=zw, base=round(g["zr"], 2), beta=round(beta, 1), T=T, V=round(V), hold=round(hold, 2), friction=round(F), weight=round(G), berm_crest=g["zb"], berm_angle=g["cut"]["angle"], berm_fos=g["cut"]["fos"],
                        berm_run=round(g["run"], 1), berm_width=bw, eff=round(eff, 2), core=round(g["core"].area, 1), core_width=round(g["width"], 1), number=len(rk), corner=len(cs), thrust=round(thrust),
                        sides=[dict(side=i + 1, run=round(S["run"], 1), beta=round(S["beta"], 1), len=round(S["len"], 1), spacing=round(S["s"], 2), n=S["n"], N=round(S["N"]), V=round(S["V"] * S["s"]), sec=S["sec"], kg=S["kg"]) for i, S in enumerate(sides)],
                        corners=[dict(L=round(c["L"], 1), N=round(c["N"]), sec=c["sec"], kg=c["kg"]) for c in cs]))
