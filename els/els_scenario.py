"""Design scenarios of GEO Publication No. 1/2023 for each ELS option: which limit states and groundwater cases apply,
what was checked, the factor of safety needed and found, and what is left for the detailed design.

Global Factor Method (6.4.1). Statuses: Met, NOT MET, To do (needs an analysis this tool does not make), Info, n/a.
"""
import math

from shapely.ops import unary_union

import els_calc as calc

HEAD = ["Ref", "Design scenario", "GEO 1/2023", "Case checked", "Needed", "Found", "Status"]
lv = lambda z, n=2: f"{z:+.{n}f}"


def triggers(He):
    """Ground settlement trigger levels for road pavements, Table 9.1 (mm): Alert, Alarm, Action 1 to 3."""
    r = lambda x: math.floor(x + .5)
    return [10, 15, 20, min(max(r(3 * He), 25), 60), min(max(r(5 * He), 30), 100)]


def trigger_row(He): return [f"Road pavement, GEO 1/2023 Table 9.1, He {He:.1f} m"] + [f"{t} mm" for t in triggers(He)]


def _water(uls, high, low, fl, how):
    out = [["G1", "Highest water for stability (DGWL, ULS)", "6.5.1", how, "-", f"{lv(uls)} mPD", "Info"],
           ["G2", "High water for wall movement (DHGWL, SLS)", "6.5.2", "Highest observed level", "-", f"{lv(high)} mPD" if high is not None else "No observed level given", "Info" if high is not None else "To do"],
           ["G3", "Low water for drawdown settlement (DLGWL, SLS)", "6.5.2", "Lowest observed level; set the lowest allowable level below it", "-", f"{lv(low)} mPD" if low is not None else "No observed level given", "Info" if low is not None else "To do"]]
    t = [f"upper {lv(uls - .5)}"] + ([f"lower {lv(low + .5)}"] if low is not None else ["lower to be set"])
    return out + [["G4", "Groundwater trigger levels", "9.2.2.7", "0.5 m inside the ULS level and the lowest allowable level", "-", ", ".join(t) + " mPD", "Info"]]


def _fos(ref, name, clause, case, need, vals, none="n/a", none_status="n/a"):
    """One row from [(where, fos or None)]: the lowest value and where it occurs."""
    v = [(f, w) for w, f in vals if f is not None]
    if not v: return [ref, name, clause, case, f"{need:.2f}", none, none_status]
    f, w = min(v)
    return [ref, name, clause, case, f"{need:.2f}", ("No upward flow" if f > 50 else f"{f:.2f}") + (f" at {w}" if w and f <= 50 else ""), "Met" if f >= need - .005 else "NOT MET"]


def _sls(He, wall, struts, wet):
    out = [["S1", "Wall deflection", "8.3.2", "Every stage, water at G2, factor 1.0", "Tolerable limits", "Staged soil-structure analysis", "To do"]] if wall else []
    a, b = 3 * He, 5 * He
    if not wall: out.append(["S2", "Ground movement behind the slope", "8.4, 9.1", f"Look at least {1.5 * He:.0f} m out; the usual ranges are for walls", "Tolerable limits", "Monitor the crest", "To do"])
    else: out.append(["S2", "Ground settlement from the dig", "8.4, 8.5", f"Usual range 0.3% to 0.5% of He {He:.1f} m; look at least {1.5 * He:.0f} m out (9.1)", "Tolerable limits", f"{a:.0f} to {b:.0f} mm at the edge", "Info"])
    out.append(["S3", "Settlement from groundwater drawdown", "8.3.3", "Drawdown below G3 outside the cut-off", "Tolerable limits", "Seepage and settlement analysis" if wet else "No dewatering below the design level", "To do" if wet else "n/a"])
    if wall: out.append(["S4", "Settlement from putting in the wall", "8.3.1", "Value from similar sites, checked by site trial", "Tolerable limits", "To be set", "To do"])
    if struts: out.append(["S5", "Preloading and removal of supports", "8.3.4, 8.3.5", "Each removal and preload stage", "Tolerable limits", "Staged soil-structure analysis", "To do"])
    return out


def simple(site, o):
    """Rows for one option of els.py."""
    p, w = site.p, o.get("wall")
    if site.gwl_obs >= site.fl: how = f"Highest observed level + {p['gwl_rise']:g} m"
    else: how = "Observed level is below formation: one third of the depth above formation"
    if site.gwl >= site.egl: how += ", limited to ground level"
    rows = [HEAD] + _water(site.gwl, site.gwl_obs, site.gwl_low, site.fl, how)
    wet = site.gwl > site.fl
    target = calc.SLOPE_FOS[int(p["consequence_category"])]
    if "slope" in o: rows.append(["U1a", "Overall stability of the " + ("berm" if o["type"] == "raking" else "open cut"), "6.2.1, 7.2", "Circles through the slope, " + ("drained inside the wall" if o["type"] == "raking" else "water at G1"), f"{target:.2f}", f"{o['slope']['fos']:.2f} at {o['slope']['angle']} degrees", "Met" if o["slope"]["ok"] else "NOT MET"])
    up, clay = calc.uplift(site, site.fl), any(s.get("su") for s in site.strata)
    if w:
        rows += _wall([("", w)], target, clay, w["tied"])
        rows.append(_struct([("", w["util"])], w))
        if w["struts"]: rows.append(_support(w["load_rule"], not any("overstressed" in n[1] or "bond length" in n[1] for n in w["notes"]), w["tied"]))
        if o["type"] == "raking":
            k = o["rk"]
            rows.append(["U9a", "Thrust along the waling from corner struts", "4.4.1", "Do not rely on wall friction alone", "Positive fixing", f"{k['thrust']} kN factored at one corner; design stops and welds", "To do"])
            rows.append(["U9b", "Strut load on the part-built pile cap", "4.4.1", "Cap and piles, balanced and with one side loaded", "Structural check", f"{max(x['N'] for x in k['sides'])} kN factored from one strut", "To do"])
            rows.append(["U11", "Wall lifted by the raking struts", "4.4.3", "Weight and friction below the dig against the upward force", f"{site.p['hold_fos']:.2f} (proposed)", f"{k['hold']:.2f}", "Met" if k["hold"] >= site.p["hold_fos"] - .005 else "NOT MET"])
        elif w["struts"] and not w["tied"]:
            rows.append(["U9a", "Thrust along the waling from corner struts", "4.4.1", "Do not rely on wall friction alone", "Positive fixing", "Design stops and welds", "To do"])
        if w["tied"]:
            V = sum(s["F"] / s["spacing"] for s in w["supports"]) * math.sin(math.radians(p["tieback_angle"]))
            rows.append(["U10", "Vertical load from the tie-backs", "7.3.5", "Sum of all layers, no friction behind the wall (4.4.3)", "Bearing check", f"{V:.0f} kN/m down the wall", "To do"])
    else:
        if up: rows.append(_fos("U7", "Uplift of the clay below the dig", "7.5.2", "Water pressure as before dewatering", 1.5, [(up[1], up[0])]))
        if wet: rows.append(["U6", "Piping and seepage into the cut", "7.5.1, 7.5.3", "No cut-off round an open cut", "1.50", "Seepage analysis and well design", "To do"])
        hv = calc.base_heave(site, site.egl, site.fl, site.q, *sorted(_wl(o["toe_line"])))
        if hv: rows.append(_fos("U5", "Base heave", "7.4", hv[1], 1.5, [("", hv[0])]))
    if p["pressure_relief"]:
        for r in rows:
            if r[0] == "U7" and r[-1] == "NOT MET": r[3], r[-1] = "Pressure relief below the layer assumed", "To do"
    rows = [rows[0]] + sorted(rows[1:], key=_order)
    return rows + _sls(site.H, bool(w), bool(w and w["struts"]), wet)


def _order(r): return ("GU".index(r[0][0]), int("".join(c for c in r[0] if c.isdigit())), r[0])


def _wl(poly):
    r = calc._rect(poly)
    return r[4], r[3]


def _wall(ws, target, clay, tied=False):
    g = lambda k: [(n, w.get(k)) for n, w in ws]
    cant = [(n, w) for n, w in ws if not w["struts"]]
    sup = [(n, w) for n, w in ws if w["struts"]]
    rows = [_fos("U1", "Overall stability below the wall toe", "6.2.1, 7.2", "Circles at or below the toe, water at G1", target, g("fos_overall"), "Toe in rock")]
    over = ws[0][1].get("over", 0)
    for tag, part, name, cl, how in (("U2a", cant, "Overturning, cantilever wall", "7.3.1", "Moments about the toe, before the extra 20% depth"),
                                     ("U2b", sup, "Toe instability, " + ("tied-back" if tied else "strutted") + " wall", "7.3.5" if tied else "7.3.2, 7.3.3", "Moments about the lowest support")):
        if part:
            sock = [n for n, w in part if w.get("socket")]
            r = _fos(tag, name, cl, how + (f", {over:g} m over-dig" if over else ""), 1.5, [(n, w["fos_toe"]) for n, w in part if not w.get("socket")], "Rock socket, at least 1.0 m", "To do")
            if sock and r[-1] == "Met": r[-1], r[5] = "To do", r[5] + "; rock socket to design"
            rows.append(r)
    early = [(n, w["fos_first"]) for n, w in ws if w.get("fos_first") is not None]
    if early: rows.append(_fos("U2c", "First dig over the berm, before the strut", "4.4.2, 7.3.1", "Cantilever, berm as a raised formation", 1.5, early))
    if clay: rows.append(_fos("U3", "Toe stability, short term in clay", "2.2.1, 6.4.1", "Total stress on su; 1.5 kept on drained layers", 2.0, g("fos_short")))
    f = [(w["fos_water"], n) for n, w in ws if not w.get("socket")]
    if f:
        a, n = min(f)
        rows.append(["U4", "Toe stability with 1 m more water", "6.5.1", "Sensitivity check, water at G1 + 1 m", "None set", f"{a:.2f}" + (f" at {n}" if n else ""), "Info"])
    rows.append(_fos("U5", "Base heave", "7.4", "Clay with su at or below the dig", 1.5, g("heave"), "No such clay"))
    rows.append(_fos("U6", "Piping", "7.5.1", "Fig 7.10, linear seepage round the toe", 1.5, g("piping"), "Cut off in rock"))
    rows.append(_fos("U7", "Uplift of a clay layer below the dig", "7.5.2", "Fig 7.11, water pressure as before dewatering", 1.5, g("uplift"), "No such layer"))
    return rows


def _struct(vals, w=None):
    f, n = max((b, a) for a, b in vals)
    return ["U8", "Bending of the wall", "7.6", "Largest moment of all stages x 1.4", "1.00 or less", f"{f:.2f} used" + (f" at {n}" if n else ""), "Met" if f <= 1.005 else "NOT MET"]


def _support(rule, ok, tied=False):
    return ["U9", "Tie-backs and walings" if tied else "Struts and walings", "7.6.2, 7.6.3", rule[0].upper() + rule[1:] + ", x 1.4", "Listed section", "Sections found" if ok else "Overstressed", "Met" if ok else "NOT MET"]


def stage(site, o):
    """Rows for one option of els_stage.py, from every wall length at its drawn toe. Sets o.scenarios and o.unmet."""
    import els_stage as S
    d = site.d
    deep = min(c["fl"] for c in site.caps)
    uls = S._gwl(site, deep)
    how = "Level used in the input; confirm that it includes the 1 to 2 m rise above the highest observed level" if d["groundwater_level"] >= deep else "Given level is below the dig: one third of the depth above it"
    rows = [HEAD] + _water(uls, d.get("groundwater_high"), d.get("groundwater_low"), deep, how)
    target = calc.SLOPE_FOS[int(site.p["consequence_category"])]
    fl, f = min(site.fos.items(), key=lambda x: x[1]["fos"])
    rows.append(["U1a", "Overall stability of the open cuts", "6.2.1, 7.2", "Circles through the slope of each floor level, water at G1", f"{target:.2f}", f"{f['fos']:.2f} at {f['angle']} degrees, {lv(fl)} floor", "Met" if f["ok"] else "NOT MET"])
    case = d["soil_cases"][0]
    clay = any(l.get("su") for l in case["strata"])
    B, L = _wl(unary_union([c["poly"] for c in site.caps]))
    ws = []
    for r in o.runs:
        lay, eff = site.layers(r["type"]), r["cases"][0]["eff"]
        cs = S._calc_site(site, case, eff, lay, .5, bool(r.get("brace")))
        cs.gwl = S._gwl(site, eff)
        z = (site.brace if r.get("brace") else d["strut_level"]) if lay else None
        dig, toe, q = eff - .5, r["toe"], cs.q
        g = lambda short=False, zz=z, dg=dig: calc.toe_fos(cs, cs.egl, dg, toe, q, zz, short)
        w = dict(struts=[z] if lay else [], over=.5, fos_toe=g(), fos_short=g(True) if clay else None, piping=calc.piping(cs, toe))
        if lay and "berm_eff" in r["cases"][0]:
            keep = cs.gwl; w["fos_first"] = g(False, None, r["cases"][0]["berm_eff"]); cs.gwl = keep
        a = [calc.overall(cs, cs.egl, dig, toe, q)] + ([calc.overall(cs, cs.egl, dig, toe, q, True)] if clay else [])
        w["fos_overall"] = min([x for x in a if x is not None], default=None)
        hv, up = calc.base_heave(cs, cs.egl, eff, q, B, L), calc.uplift(cs, eff)
        w.update(heave=hv and hv[0], uplift=up and up[0])
        cs.gwl = min(cs.gwl + 1, cs.egl); w["fos_water"] = g()
        ws.append((f"{r['from']}-{r['to']}", w))
        r["checks"] = {k: None if v is None else round(v, 2) for k, v in w.items() if k not in ("struts", "over")}
    if ws:
        rows += _wall(ws, target, clay)
        rows.append(_struct([(f"{r['from']}-{r['to']}", r["util"]) for r in o.runs]))
        if o.struts:
            rows.append(_support("limit equilibrium + 25% for arching", not any(t["section"] == "ABOVE LIST" for t in o.struts) and not any("overstressed" in c for c in o.clash)))
        if any(t["kind"] in ("DS", "CS") for t in o.struts):
            ok = o.brace and o.brace["shear"]
            rows.append(["U9a", "Thrust along the waling from corner struts", "4.4.1", "Do not rely on wall friction alone", "Positive fixing", (f"Friction {o.brace['shear']:.1f} x load; " if ok else "") + "design shear stops and welds", "To do"])
        if any(t["kind"] in ("DS", "MS") for t in o.struts):
            rows.append(["U9b", "Strut load on the part-built pile cap", "4.4.1", "Cap and piles under the horizontal strut load", "Structural check", f"Up to {max(t['N'] for t in o.struts if t['kind'] in ('DS', 'MS')):.0f} kN from one strut", "To do"])
    else:
        rows.append(["U6", "Piping and seepage into the cut", "7.5.1, 7.5.3", "No cut-off round an open cut", "1.50", "Seepage analysis and well design", "To do" if uls > deep else "n/a"])
        cs = S._calc_site(site, case, deep, 0, 0); cs.gwl = uls
        hv, up = calc.base_heave(cs, cs.egl, deep, cs.q, B, L), calc.uplift(cs, deep)
        if hv: rows.append(_fos("U5", "Base heave", "7.4", hv[1], 1.5, [("", hv[0])]))
        if up: rows.append(_fos("U7", "Uplift of the clay below the dig", "7.5.2", "Fig 7.11, water pressure as before dewatering", 1.5, [(up[1], up[0])]))
    o.unmet = [r[1] for r in rows if r[-1] == "NOT MET"]
    rows = [rows[0]] + sorted(rows[1:], key=_order)
    o.scenarios = rows + _sls(site.egl - deep, bool(ws), bool(o.struts), uls > deep)


def draw_table(sh, rows, x, y, w=None):
    """The scenario table on a drawing sheet. Returns the y below it."""
    cols = [16, 118, 48, 178, 54, 150, 40]
    k = (w or sum(cols)) / sum(cols)
    return sh.table(x, y, [c * k for c in cols], rows, 3, title="DESIGN SCENARIOS TO GEO PUBLICATION NO. 1/2023 (GLOBAL FACTOR METHOD)", key="scenario")


NOTES = ["Factors of safety are from Table 6.1. The factor for toe stability is on the passive resistance; water pressure is not factored.",
         "Overall stability refers to the Geotechnical Manual for Slopes; confirm the consequence category.",
         "\"To do\" marks a scenario that the publication asks for and this preliminary design does not cover. It must be closed before submission.",
         "A single support takes 25% more than the limit equilibrium load (7.6.2). For two or more strut layers the larger of the staged load and the apparent pressure diagram (Fig 7.20) is used. The publication does not recommend limit equilibrium for the structural design of multi-level walls, so a staged numerical analysis is needed (7.6.3)."]


def sketches(sh, rows, x=30, y=120, wall=True, strut=True):
    """Row of small sketches, not to scale, of the scenarios that apply, with the result of each."""
    found = {r[0]: r for r in rows[1:]}
    W, Ht = 108, 100
    def panel(i, ref, title):
        ox, oy = x + i * (W + 5), y
        sh.rect(ox, oy, W, Ht)
        r = next((found[k] for k in ref if k in found), None)
        sh.text(ox + 3, oy + Ht - 6, f"{'/'.join(k for k in ref if k in found) or ref[0]}  {title}", 3)
        sh.text(ox + 3, oy + 3.5, "" if not r else f"GEO 1/2023, {r[2]}: {r[6]}" + (f", FoS {r[5].split()[0]}" if r[6] in ("Met", "NOT MET") and r[5][:1].isdigit() else ""), 2.5)
        L = lambda pts, lay="ELS-GROUND", **k: sh.p.add_lwpolyline([(ox + a, oy + b) for a, b in pts], dxfattribs=dict(layer=lay, **k))
        T = lambda a, b, s, h=2.3: sh.text(ox + a, oy + b, s, h)
        def arrow(a, b, c, d, lay="ELS-DIM"):
            L([(a, b), (c, d)], lay)
            t = math.atan2(d - b, c - a)
            L([(c - 3 * math.cos(t - .4), d - 3 * math.sin(t - .4)), (c, d), (c - 3 * math.cos(t + .4), d - 3 * math.sin(t + .4))], lay)
        arc = lambda a, b, R, s, e, lay="ELS-CUT": sh.p.add_arc((ox + a, oy + b), R, s, e, dxfattribs=dict(layer=lay, color=1))
        if wall:                                   # dig on the left at 42, ground on the right at 78, wall at x 52, toe at 24
            L([(3, 42), (51, 42)]); L([(54, 78), (105, 78)])
            L([(51, 82), (54, 82), (54, 24), (51, 24)], "ELS-WALL", closed=True)
            if strut: L([(8, 68), (51, 68)], "ELS-STRUT", const_width=1)
        else: L([(3, 42), (40, 42), (92, 78), (105, 78)])
        return L, T, arrow, arc
    i = 0
    L, T, arrow, arc = panel(i, ("G1", "G2", "G3"), "GROUNDWATER LEVELS")
    for v, s, k in ((72, "DGWL, ULS", "G1"), (64, "DHGWL, SLS", "G2"), (55, "DLGWL, SLS", "G3")):
        a = 56 if wall else 40 + (v - 42) * 52 / 36 + 2
        L([(a, v), (105, v)], "ELS-WATER"); f = found[k][5]
        T(a + 1 if wall else 5, v + 1 if wall else v, f"{k} {s} {f if 'mPD' in f else 'not given'}", 2)
    L([(3, 38), (50 if wall else 38, 38)], "ELS-WATER"); T(5, 34, "Dewatered level", 2)
    i += 1
    if wall:
        L, T, arrow, arc = panel(i, ("U1",), "OVERALL STABILITY")
        arc(46, 74, 53, 217.5, 4); T(14, 10, "Slip surface below the toe")
        if "U1a" in found: T(56, 86, "Open cut: see U1a", 2)
        i += 1
        L, T, arrow, arc = panel(i, ("U2b", "U2a"), "TOE STABILITY" if strut else "OVERTURNING")
        L([(54, 78), (76, 24), (54, 24)], "ELS-DIM"); T(78, 40, "Active"); T(78, 36, "+ water")
        L([(51, 42), (18, 24), (51, 24)], "ELS-DIM"); T(5, 30, "Passive"); T(5, 26, "/ FoS")
        px, py = (52.5, 68) if strut else (52.5, 24)
        sh.p.add_circle((x + i * (W + 5) + px, y + py), 2, dxfattribs=dict(layer="ELS-CUT", color=1)); T(px + 5, py - 1 if strut else 18, "Turning point")
        i += 1
        L, T, arrow, arc = panel(i, ("U5",), "BASE HEAVE")
        arrow(74, 74, 74, 48); arc(51, 42, 32, 180, 0); arrow(24, 30, 24, 40); T(78, 58, "Weight of"); T(78, 54, "soil + q"); T(85, 34, "Weak clay"); T(85, 30, "(su)")
    else:
        L, T, arrow, arc = panel(i, ("U1a",), "OVERALL STABILITY OF THE CUT")
        arc(42, 98, 57, 262, 339); T(56, 32, "Slip surface through the toe")
    i += 1
    L, T, arrow, arc = panel(i, ("U6",), "PIPING" if wall else "SEEPAGE INTO THE CUT")
    L([(56 if wall else 88, 70 if wall else 72), (105, 70 if wall else 72)], "ELS-WATER")
    if wall:
        for r in (8, 14, 20): L([(54 + r, 62), (54 + r, 26), (52.5 + r * .7, 24 - r * .5), (52.5, 23 - r * .7), (51 - r * .7, 24 - r * .5)], "ELS-WATER"); arrow(51 - r * .7, 24 - r * .5, 51 - r, 41, "ELS-WATER")
    else:
        for r in (8, 16, 24): L([(92 - r * .3, 68 - r * .6), (62, 40 - r * .7)], "ELS-WATER"); arrow(62, 40 - r * .7, 38 - r, 41, "ELS-WATER")
    i += 1
    L, T, arrow, arc = panel(i, ("U7",), "UPLIFT")
    if "U7" not in found: T(3, 3.5, "GEO 1/2023, 7.5.2: n/a, no clay layer below the dig", 2.5)
    L([(3, 34), (50 if wall else 105, 34)], "ELS-TABLE"); L([(3, 22), (105, 22)], "ELS-TABLE"); T(6, 27, "Layer of low permeability")
    for a in (12, 24, 36): arrow(a, 12, a, 21, "ELS-WATER")
    T(42, 14, "Water pressure ua below the layer")
    sh.text(x, y + Ht + 3, "SKETCHES OF THE SCENARIOS (NOT TO SCALE)", 3.2)
