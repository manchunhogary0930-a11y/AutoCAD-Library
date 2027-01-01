#!/usr/bin/env python3
"""Hong Kong ELS plan and schedule generator.

    python3 els.py site.json out_dir [--dwg]

Writes at least three options, each as its own DXF, plus one combined PDF, the same PDF with review
mark-ups, a schedule workbook and a results file. Needs: pip install ezdxf shapely numpy pymupdf openpyxl contourpy
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

import els_calc as calc
import els_draw as draw
import els_markup
import els_scenario as scen

NOTES = [
    "All levels are in metres above Hong Kong Principal Datum (mPD) and grid coordinates are HK1980 Grid. Sizes are in millimetres unless noted.",
    "Design method: Global Factor Method, PNAP APP-57 (July 2026) and GEO Publication No. 1/2023. Global and partial factor methods must not be mixed.",
    "Minimum factors of safety: toe stability / overturning 1.5 on passive resistance (effective stress); base heave 1.5; piping and uplift 1.5; structural 1.4.",
    "Structural steelwork to the Code of Practice for the Structural Use of Steel 2011. Sheet piles S275, struts and walings S355 unless noted.",
    "Every open cut is limited to 30 degrees and is flattened further where the ground model does not reach the target factor of safety.",
    "No temporary works may extend outside the site boundary unless the land owner or government department has agreed in writing before works start.",
    "Do not excavate below any strut level until that layer of struts and walings is installed. Do not remove a strut until its replacement support is in place.",
    "Keep the groundwater inside the excavation below the current dig level. Do not lower the groundwater outside below the stated trigger level.",
    "Protect cut faces from rain with secured sheeting and surface channels. Keep plant and stockpiles off the crest beyond the design surcharge.",
    "Take initial readings of all instruments before pile installation starts, and complete a condition survey to at least 50 m from the site perimeter.",
    "Record as-built toe levels of every wall element. Bulk excavation waits for acceptance of the record plans and Form BA14.",
    "Obstructions met during piling are pre-bored. Do not hard-drive sheet piles through obstructions.",
]
CODES = {"GS": ("Ground settlement marker", "Settlement"), "SP": ("Standpipe / piezometer", "Groundwater level"),
         "IN": ("Inclinometer in wall", "Deflection"), "BT": ("Building tilting marker", "Angular distortion"),
         "BS": ("Building settlement marker", "Settlement"), "VB": ("Vibration point", "Peak particle velocity"),
         "US": ("Utility settlement marker", "Settlement / angular distortion")}
TRIG = [["Instrument", "Alert", "Alarm", "Action 1", "Action 2", "Action 3"],
        ["Ground settlement", "12 mm", "18 mm", "20 mm", "22 mm", "25 mm"],
        ["Services: settlement or angular distortion", "12 mm or 1:600", "18 mm or 1:450", "20 mm or 1:400", "22 mm or 1:350", "25 mm or 1:300"],
        ["Building tilting: angular distortion", "1:1000", "1:750", "1:600", "1:550", "1:500"],
        ["Vibration, robust building, continuous (ppv)", "4.5 mm/s", "6 mm/s", "6.5 mm/s", "7 mm/s", "7.5 mm/s"]]
RESP = [["Level", "Response (PNAP APP-137 Appendix A, abridged)"],
        ["Alert", "Read more often and add check points."],
        ["Alarm", "Review the installation or excavation method. Notify Highways Department where SE-SA9 item 8 applies."],
        ["Action 1", "Joint inspection. RSE/RGE check affected buildings and services and propose remedial works."],
        ["Action 2", "Notify authorities at once. Detailed investigation and design review."],
        ["Action 3", "Suspend the related works until remedial measures are complete."]]


def fmt(v, n=1):
    return "-" if v is None else f"{v:,.{n}f}"


def sequence(site, o):
    """Construction stages: (title, text, stage dict for the section sketch)."""
    out, w = [], o.get("wall")
    if o["type"] == "cut":
        out.append(("STAGE 0", "Obtain land consents. Install monitoring and take initial readings. Set up surface channels and dewatering.", dict(dig=site.egl - .01, struts=0)))
        n = max(1, math.ceil(site.H / 2.5))
        for i in range(1, n + 1):
            lv = round(site.egl - site.H * i / n, 2)
            out.append((f"STAGE {i}", f"Excavate to {lv:+.2f} mPD at not more than {o['slope']['angle']} degrees. Trim, sheet and drain the face before going deeper.", dict(dig=max(lv, site.fl), struts=0)))
        out.append((f"STAGE {n + 1}", "Cast blinding and the pile cap. Backfill in compacted layers, reinstate the borrowed land and hand it back.", dict(dig=site.fl, struts=0, cap=True)))
        return out
    pre = f"Cut the top {o['h1']:.1f} m back to {o['slope']['angle']} degrees inside the site, then install the wall" if o["type"] == "hybrid" else "Install the wall"
    out.append(("STAGE 0", f"Install monitoring and take initial readings. {pre} to toe level {w['toe']:+.1f} mPD"
                + (" with grout curtain behind it" if w["curtain"] else "") + (". Carry out a pumping test if needed." if site.gwl > site.fl else "."), dict(dig=w["top"] - .01, struts=0, n=1)))
    if o["type"] == "raking":
        k = o["rk"]
        return [out[0],
                ("STAGE 1", f"Dewater inside the wall. Dig the middle to {site.fl:+.2f} mPD. Leave a berm against the wall: top at {k['berm_crest']:+.2f} mPD and {k['berm_width']:.1f} m wide, face at {k['berm_angle']} degrees (30 at most). Keep plant and stockpiles off it.", dict(dig=site.fl, struts=0, berm=True)),
                ("STAGE 2", f"Cast the first stage pile cap ({k['core']:.0f} m2) inside the toe of the berm. Wait for the specified strength.", dict(dig=site.fl, struts=0, berm=True, core=True)),
                ("STAGE 3", f"Fix the waling, its shear stops, the corner struts CS and the raking struts RS at {k['level']:+.2f} mPD, bearing on the cast cap at {k['base']:+.2f} mPD.", dict(dig=site.fl, struts=1, berm=True, core=True)),
                ("STAGE 4", "Dig the berm out in short alternate bays, each only after its struts are working.", dict(dig=site.fl, struts=1, core=True)),
                ("STAGE 5", "Cast the rest of the pile cap, with box-outs round the struts where needed. Backfill and compact against the wall to below the waling, release the struts in a controlled order, then complete the backfill.", dict(dig=site.fl, struts=1, cap=True))]
    word = "tie-back" if w["tied"] else "strut"
    for i, s in enumerate(w["stages"]):
        last = i == len(w["stages"]) - 1
        t = f"Dewater and excavate to {s['dig']:+.2f} mPD" + (" (formation)." if last else f". Install {word} layer {i + 1} at {w['struts'][i]:+.2f} mPD"
            + (" and stress and test it." if w["tied"] else " with walings."))
        out.append((f"STAGE {i + 1}", t, dict(dig=s["dig"], struts=min(s["struts"] + (0 if last else 1), len(w["struts"])))))
    end = "Cast blinding and the pile cap. Backfill to below each support in turn, then " + (
        "de-stress and retract the tie-backs or remove the anchor heads" if w["tied"] else "remove the struts from the bottom up" if w["struts"] else "complete the backfill") + ". Extract or cut down the wall."
    out.append((f"STAGE {len(w['stages']) + 1}", end, dict(dig=site.fl, struts=0 if w["struts"] and site.cap_t + site.fl < w["struts"][-1] and len(w["struts"]) == 1 else len(w["struts"]), cap=True)))
    return out


def schedules(site, o):
    S = []
    if o["type"] in ("cut", "hybrid"):
        s = o["slope"]
        S.append(("slope", "SCHEDULE OF OPEN CUT", [38, 32, 32, 36, 36, 56],
                  [["Slope angle", "Height (m)", "FoS", "Target FoS", "Setback (m)", "Governed by"],
                   [f"{s['angle']} deg (max. {site.p['max_cut_angle']:g})", fmt(site.H if o["type"] == "cut" else o["h1"]), f"{s['fos']:.2f}", f"{s['target']:.2f}",
                    fmt(o["run"] if o["type"] == "cut" else o["h1"] / math.tan(math.radians(s["angle"]))), s["why"]]]))
    if o["type"] == "cut":
        S.append(("sides", "SPACE CHECK AT EACH SIDE", [20, 50, 50, 60, 50],
                  [["Side", "Room to boundary (m)", "Cut needs (m)", "Crosses the boundary?", "Beyond boundary (m)"]] +
                  [[str(x["side"]), fmt(x["room"]), fmt(x["need"]), "YES" if x["outside"] else "No", fmt(max(0, x["need"] - x["room"]))] for x in o["sides"]]))
        if o["land"]:
            S.append(("land", "SCHEDULE OF LAND OUTSIDE THE SITE BOUNDARY", [62, 32, 30, 46, 60],
                      [["Land", "Tenure", "Area (m2)", "Borrowing", "Consent needed (see register)"]] +
                      [[x["name"], x["tenure"], fmt(x["area"], 0), {"possible": "Possible, not agreed", "agreed": "Agreed", "no": "Not available"}.get(x["borrow"], "To be asked"),
                        {"g": "LandsD permission + excavation permit", "r": "HyD excavation permit", "p": "Lot owner's permission"}.get(x["tenure"][:1].lower(), "Find the owner")] for x in o["land"]]))
    w = o.get("wall")
    if w:
        S.append(("wall", "SCHEDULE OF PILE WALL", [52, 26, 26, 26, 30, 36, 34],
                  [["Section", "Top (mPD)", "Toe (mPD)", "Retained (m)", "Embedment (m)", "Moment (kNm/m)", "Utilisation"],
                   [w["section"]["name"], f"{w['top']:+.2f}", f"{w['toe']:+.1f}", fmt(w["H"], 2), f"{w['embed']:.1f} ({w['governed_by']})", fmt(w["M"], 0), fmt(w["util"], 2)]]))
        if o["type"] == "raking":
            k, r = o["rk"], w["supports"][0]
            S.append(("berm", "SCHEDULE OF BERM AND FIRST STAGE CAP", [34, 34, 34, 44, 34, 50], [["Berm top (mPD)", "Top width (m)", "Face angle", "Extent from wall (m)", "FoS of berm", "First stage cap (m2, width m)"],
                      [f"{k['berm_crest']:+.2f}", fmt(k["berm_width"]), f"{k['berm_angle']} deg (max. {site.p['max_cut_angle']:g})", fmt(k["berm_run"]), f"{k['berm_fos']:.2f}", f"{k['core']:.0f}, {k['core_width']:.1f}"]]))
            S.append(("strut", f"RAKING STRUTS RS: WALING {k['level']:+.2f}, BASE {k['base']:+.2f} mPD, {k['T']:.0f} kN/m", [16, 18, 24, 26, 26, 36, 34, 50], [["Side", "No.", "Angle (deg)", "Length (m)", "Spacing (m)", "Factored force (kN)", "Upward force (kN)", "Section"]] +
                      [[str(x["side"]), str(x["n"]), fmt(x["beta"]), fmt(x["len"]), fmt(x["spacing"], 2), str(x["N"]), str(x["V"]), x["sec"]] for x in k["sides"]]))
            big = max(k["corners"], key=lambda c: c["N"])
            S.append(("corner", "CORNER STRUTS CS, WALING AND HOLDING DOWN", [90, 140], [["Item", "Value"], ["Corner struts", f"{k['corner']} no., up to {big['N']} kN factored, {max(c['L'] for c in k['corners']):.1f} m long, {max(k['corners'], key=lambda c: c['kg'])['sec']}"], ["Waling", f"{r['waling']}, bending {r['waling_M']} kNm; thrust {k['thrust']} kN at one corner to be added"],
                      ["Upward force on the wall", f"{k['V']} kN/m; held by weight {k['weight']} + friction {k['friction']} kN/m, FoS {k['hold']:.2f}"]]))
        elif w["supports"] and not w["tied"]:
            S.append(("strut", "SCHEDULE OF STRUTS AND WALINGS", [14, 26, 28, 24, 36, 50, 52],
                      [["Layer", "Level (mPD)", "Load (kN/m)", "Spacing (m)", "Factored strut load (kN)", "Strut / diagonal", "Waling"]] +
                      [[f"S{r['layer']}", f"{r['level']:+.2f}", fmt(r["T"], 0), fmt(r["spacing"]), f"{r['N']} ({r['Nd']} diag.)", r["main"] + (" / " + r["diag"] if r["diag"] != r["main"] else ""), r["waling"]] for r in w["supports"]]))
        elif w["supports"]:
            S.append(("strut", "SCHEDULE OF TIE-BACKS", [14, 26, 28, 24, 30, 26, 26, 56],
                      [["Layer", "Level (mPD)", "Load (kN/m)", "Spacing (m)", "Working load (kN)", "Free (m)", "Bond (m)", "Type / waling"]] +
                      [[(f"{q['side']}/" if site.diff >= site.p["level_difference"] else "") + f"T{r['layer']}", f"{r['level']:+.2f}", fmt(r["T"], 0), fmt(r["spacing"]), str(r["F"]), fmt(r["free"]), fmt(r["fixed"]), f"Retractable or GFRP, {site.p['tieback_angle']:g} deg / {r['waling']}"] for q in (o["side_walls"] if site.diff >= site.p["level_difference"] else [dict(side=0, wall=w)]) if q for r in q["wall"]["supports"]]))
            if site.diff >= site.p["level_difference"]:
                S.append(("sidewall", "WALL ON EACH SIDE FOR ITS OWN GROUND LEVEL", [20, 36, 34, 34, 60, 46], [["Side", "Ground (mPD)", "Retained (m)", "Toe (mPD)", "Section", "Supports"]] +
                          [[str(q["side"]), f"{q['level']:+.2f}", fmt(q["wall"]["H"], 2), f"{q['wall']['toe']:+.1f}", q["wall"]["section"]["name"], f"{len(q['wall']['struts'])} tie-back layer(s)" if q["wall"]["struts"] else "Cantilever"] for q in o["side_walls"] if q]))
        S.append(("checks", "SCHEDULE OF STABILITY CHECKS", [90, 40, 40, 60],
                  [["Check", "Result", "Minimum", "Reference"],
                   ["Toe stability, moments about " + ("the lowest support" if w["struts"] else "the toe"), fmt(w["fos_toe"], 2) if not w["socket"] else "Design the socket", "1.50", "APP-57 para 7"],
                   ["Overall stability below the toe", "Toe in rock" if w["fos_overall"] is None else fmt(w["fos_overall"], 2), fmt(w["target_overall"], 2), "GEO 1/2023, 7.2"],
                   ["Piping", "No upward flow" if w["piping"] and w["piping"] > 50 else "Cut off in rock" if w["socket"] else fmt(w["piping"], 2), "1.50", "GEO 1/2023 Fig 7.10"],
                   ["Base heave (clay only)", "Not applicable" if w["heave"] is None else fmt(w["heave"], 2), "1.50", "GEO 1/2023 Fig 7.7"]]))
    return S


def study_sheet(site, o, sh):
    """Alternatives for the wall of one option: wall types, section sizes, strut levels. Returns the tables for the workbook."""
    w, out = o["wall"], []
    def put(x, y, cols, title, rows, h=2.5, key=None):
        out.append((o["key"], title, rows))
        return sh.table(x, y, cols, rows, h, title=title, key=key) - 10
    mark = lambda r: "Drawn" + (", preferred" if r["best"] else "") if r["drawn"] else "Preferred" if r["best"] else ""
    y = put(30, 566, [52, 86, 24, 26, 26, 34, 34, 34, 38, 200, 46], "WALL TYPES (GEO 1/2023, 3.2): SMALLEST SECTION OF EACH THAT CARRIES THE MOMENT",
            [["Wall type", "Section", "Used", "Steel (kg/m2)", "Concrete (m3/m2)", "EI (MNm2/m)", "System stiffness", "Thickness (m)", "Suitability", "Reason or condition", "Choice"]] +
            [[q["name"], q["section"], fmt(q["util"], 2), fmt(q["kgm2"], 0), fmt(q["conc"], 2) if q["conc"] else "-", fmt(q["EI"] / 1000, 1), fmt(q["stiff"], 0), fmt(q["depth"], 2), q["verdict"], q["why"], mark(q)] for q in o["wall_study"]], key="types")
    if o.get("strut_study"):
        L = lambda v, f="{}": " / ".join(f.format(x) for x in v) or "-"
        y = put(30, y, [64, 50, 50, 60, 34, 26, 48, 30, 30, 130, 46], f"STRUT LEVEL OPTIONS (TOP OF CAP {site.fl + site.cap_t:+.2f} mPD)",
                [["Arrangement", "Levels (mPD)", "Load (kN/m)", "Strut section", "Moment (kNm/m)", "Toe (mPD)", "Wall section", "First dig (m)", "Steel (t)", "Result", "Choice"]] +
                [[q["name"], L(q["levels"], "{:+.2f}"), L(q["T"], "{:.0f}"), L(q["struts"]), fmt(q["M"], 0), f"{q['toe']:+.1f}", q["section"], fmt(q["first"]), fmt(q["steel"], 0), q["why"], mark(q)] if "M" in q else
                 [q["name"], L(q["levels"], "{:+.2f}"), "-", "-", "-", "-", "-", "-", "-", q["why"], mark(q)] for q in o["strut_study"]], key="levels")
    elif o["type"] == "raking": y = sh.para(30, y, 560, ["Strut level: the waling level and berm width drawn are the pair, out of those tried at 1.0 to 3.0 m below ground, with the lowest wall moment that still leaves enough pile cap to cast first."], 2.6, False) - 6
    x = 30
    for kind, title in (("planking", "CHANNEL PLANKING"), ("sheet", "SHEET PILES"), ("soldier", "SOLDIER PILES"), ("pipe", "PIPE PILES")):
        rows = [["Section", "kg/m2", "Capacity", "Used", ""]] + [[q["name"], fmt(q["kgm2"], 0), str(q["Mcap"]), fmt(q["util"], 2), "OK" if q["util"] <= 1.005 else "No"] for q in calc.walls.sizes(site, w, kind)]
        put(x, y, [58, 20, 24, 20, 16], title + f", FACTORED MOMENT {1.4 * w['M']:.0f} kNm/m", rows, 2.3)
        x += 148
    x, y = 30, y - 92
    for kind, title in (("bored", "BORED PILES"), ("diaphragm", "DIAPHRAGM WALL")):
        rows = [["Section", "Bars kg/m2", "Capacity", "Used", ""]] + [[q["name"], fmt(q["kgm2"], 0), str(q["Mcap"]), fmt(q["util"], 2), "OK" if q["util"] <= 1.005 else "No"] for q in calc.walls.sizes(site, w, kind)]
        half = rows[1:10], rows[10:]
        for i, part in enumerate(h for h in half if h):
            put(x, y, [70, 24, 24, 20, 16], title + (", CONTINUED" if i else ""), [rows[0]] + part, 2.3)
            x += 164
    sh.head(30, 84, "NOTES")
    sh.para(30, 75, 580, ["Every wall type is compared at the same toe level and moment. The moment of a stiffer wall can be higher; the staged analysis must use its real stiffness.",
                          "Capacity is in kNm per metre of wall. Type U sheet piles are reduced to 80% for slip at the interlocks. Channels bend about their weak axis. Concrete walls assume C35, 500 MPa bars, 75 mm cover and half of the uncracked stiffness.",
                          "System stiffness is EI over unit weight of water times the average unsupported height to the fourth power: higher means less wall movement.",
                          "'Preferred' is the first type within its usual range, and the lightest strut arrangement that meets the checks. Cost, programme, noise, plant access and movement limits are for the RSE, RGE and contractor."], 2.5)
    return out


def findings(site, sub, r):
    """Review comments: (option key or '-', anchor, severity, text)."""
    F = []
    add = lambda k, a, s, t: F.append((k, a, s, t))
    for t in site.warn: add("-", "compare", "Major", t)
    if sub["required"]:
        add("-", "basis", "Query", f"ELS plans need BD approval (APP-57 para 3): {site.H:.1f} m deep and affecting {', '.join(sub['affected'])}. " + ("The RGE signs the geotechnical documents because it is deeper than 4.5 m." if sub["rge"] else ""))
    elif sub["deep"]:
        add("-", "basis", "Query", "No affected feature was given within the 45 degree zone. Confirm there is no road, building, slope steeper than 30 degrees or water main of 75 mm or more before deciding that ELS plans are not required (APP-57 para 3).")
    add("-", "soil", "Query", "Confirm the design soil parameters and groundwater against the ground investigation report. Wall friction is ignored unless Ka and Kp are given.")
    if not site.neigh: add("-", "basis", "Query", "No neighbouring building was given. Confirm by survey.")
    if not site.util: add("-", "basis", "Query", "No utility was given. Obtain utility records and trial pits.")
    if r["slope"]["angle"] < site.p["max_cut_angle"]:
        add("-", "basis", "Major", f"The {site.p['max_cut_angle']:g} degree limit is not stable enough here: FoS {r['slope']['fos_at_limit']:.2f} against {r['slope']['target']:g}. The cut is drawn at {r['slope']['angle']} degrees. RGE to confirm the consequence-to-life category and parameters.")
    for o in r["options"]:
        k = o["key"]
        for s, t in o["notes"]:
            low = t.lower()
            a = ("strut" if any(x in low for x in ("strut", "waling", "tie-back", "king post", "waling")) else "checks" if "fos is" in low else "land" if "land" in low or "borrow" in low
                 else "slope" if o["type"] == "cut" else "wall")
            add(k, a, s, t)
        for t in o["consents"]: add(k, "land", "Major", t)
        if o.get("wall"): add(k, "wall", "Query", "Preliminary section from hinge-at-strut hand analysis. Replace with a staged soil-structure analysis in a BA-accepted program, including strut removal, before submission.")
        if "wall" in o: add(k, "wall", "Query", "Wall type, section and strut level alternatives are compared on the study sheet. Concrete walls there assume C35 concrete, 500 MPa bars and 75 mm cover.")
        if o["type"] == "hybrid": add(k, "slope", "Query", "Soil above the wall head is taken as a full surcharge on the wall. Check overall stability of the cut and wall together.")
    return F


def build(site, out):
    meta = dict(project=site.d.get("project", "PROJECT"), address=site.d.get("address", ""), date=site.d.get("date", ""))
    pre = site.d.get("drawing_prefix", "ELS")
    sub, r = calc.submission(site), calc.options(site)
    fnd = findings(site, sub, r)
    os.makedirs(out, exist_ok=True)
    pages, pdfs, files, anchors = [], [], [], {}

    def finish(doc, sheets, stem):
        path = os.path.join(out, stem + ".dxf")
        doc.saveas(path)
        aud = doc.audit()
        if aud.has_errors: raise RuntimeError(f"{stem}: DXF audit found {len(aud.errors)} errors")
        pdf = os.path.join(tempfile.mkdtemp(), "p.pdf")
        draw.to_pdf(doc, [s.no for s in sheets], pdf)
        for s in sheets:
            pages.append(s.no)
            anchors[s.no] = s.anchors
        pdfs.append(pdf); files.append(path)

    # ---- general sheet
    doc = draw.new_doc()
    sh = draw.Sheet(doc, meta, f"{pre}-001", "GENERAL NOTES, DESIGN BASIS AND COMPARISON OF OPTIONS")
    x = 28
    sh.head(x, 574, "GENERAL NOTES")
    y = sh.para(x, 566, 215, NOTES, 2.4)
    y = sh.table(x, y - 6, [70, 145], [
        ["Design basis", "Value"],
        ["Existing ground / formation", f"{site.egl:+.2f} / {site.fl:+.2f} mPD, depth {site.H:.2f} m"],
        ["Groundwater", f"Highest observed {site.gwl_obs:+.2f}; design (ULS) {site.gwl:+.2f} mPD (GEO 1/2023, 6.5.1)"],
        ["Surcharge", f"{site.q:g} kPa behind the wall or crest"],
        ["Over-excavation allowance", f"{site.p['over_excavation']:g} m"],
        ["Water pressure model", site.p["water_model"]],
        ["ELS plan submission (APP-57 para 3)", "Required" if sub["required"] else "Confirm: no affected feature recorded" if sub["deep"] else "Below the depth or length limit"],
        ["RGE documents (deeper than 4.5 m)", "Required" if sub["rge"] else "Not triggered by depth"],
        ["Consequence-to-life category for cuts", f"{site.p['consequence_category']}, target FoS {r['slope']['target']:g}"]], title="DESIGN BASIS", key="basis")
    sh.table(x, y - 9, [50, 33, 33, 33, 33, 33], [["Stratum", "Top (mPD)", "Unit wt (kN/m3)", "phi' (deg)", "c' (kPa)", "SPT N"]] +
             [[s["name"], f"{s['top']:+.2f}", fmt(s["gamma"]), fmt(s["phi"]), fmt(s.get("c", 0)), str(s.get("N", "-"))] for s in site.strata], title="SOIL PARAMETERS", key="soil")
    # key plan
    x = 255
    cr = r["crest"]
    b = cr.union(site.boundary).bounds
    m = 4
    crop = (b[0] - m, b[1] - m, b[2] + m, b[3] + m)
    vw, vh = 460, 205
    sc = draw.fit(crop[2] - crop[0], crop[3] - crop[1], vw, vh)
    gx, gy = (vw * sc / 1000 - crop[2] + crop[0]) / 2, (vh * sc / 1000 - crop[3] + crop[1]) / 2
    crop = (crop[0] - gx, crop[1] - gy, crop[2] + gx, crop[3] + gy)
    M = draw.Model(doc, sc)
    draw.base_plan(M, site, crop)
    M.shape(r["toe_line"], "ELS-CUT"); M.shape(cr, "ELS-CUT")
    M.hatch(cr.difference(site.boundary), "ELS-OUTSIDE", "ANSI31", 5, 1)
    for s in r["sides"]:
        mx, my = (s["a"][0] + s["b"][0]) / 2, (s["a"][1] + s["b"][1]) / 2
        e = s["need"] * .72
        M.text(mx + s["n"][0] * e, my + s["n"][1] * e, f"SIDE {s['side']}", 2.6)
    sh.view(x, 360, vw, vh, (crop[0] + crop[2]) / 2, (crop[1] + crop[3]) / 2, sc)
    sh.view_title(x, 351, "KEY PLAN: EXTENT OF AN OPEN CUT AGAINST THE SITE BOUNDARY (HATCHED = OUTSIDE)", sc)
    y = sh.table(x, 334, [18, 98, 44, 40, 38, 38, 184], [["Option", "Scheme", "Status", "Land outside (m2)", "Excavation (m3)", "Steel (t)", "Why it applies"]] +
                 [[o["key"], o["title"] + (" (additional option for consideration)" if o["proposal"] else ""), o["status"].upper(), fmt(o["outside"], 0), fmt(o["volume"], 0), fmt(o["steel"], 0), o["reason"]] for o in r["options"]],
                 2.6, title="COMPARISON OF OPTIONS", key="compare")
    if r["best"]:
        o = next(o for o in r["options"] if o["key"] == r["best"])
        rec = f"Option {o['key']} is recommended at this stage: it is {o['status'].lower()}" + (" with no land needed outside the site" if o["outside"] < 1 else "") + f", with about {o['steel']:.0f} t of steel and {o['volume']:,.0f} m3 of excavation."
    else:
        rec = "No option is feasible with the present inputs. See the review comments."
    sh.head(x, y - 10, "RECOMMENDATION FOR THE RSE / RGE")
    y = sh.para(x, y - 18, 455, [rec + " The ranking puts feasibility first, then open major comments, then steel and excavation quantity. Cost and programme are not included."], 2.8, False)
    sh.head(x, y - 6, "ORDER OF CHOICE USED")
    sh.para(x, y - 14, 455, ["Draw the open cut at the stable angle (30 degrees at most) around the pile cap and compare it with the site boundary on every side.",
                             "Where it crosses the boundary, place a pile wall next to the pile cap (Option A).",
                             "Where the land outside may be borrowed, also offer the open cut outside the boundary at 30 degrees at most (Option B), listing each owner's consent.",
                             "Add a third scheme: an upper cut inside the site over a shorter wall if at least 1 m can be cut back, otherwise a tied-back wall (Option C).",
                             f"Where the ground differs by {site.p['level_difference']:g} m or more between the sides, add a tied-back wall with each side for its own level (Option E).",
                             "Where struts are needed, add inclined struts to a part-built pile cap inside a berm of 30 degrees at most (Option F)."], 2.6)
    finish(doc, [sh], f"{pre}-000_General")

    # ---- option sheets
    allsched = []
    drawn = [o for o in r["options"] if o["type"] != "raking_no"]
    for n, o in enumerate(drawn, 1):
        doc = draw.new_doc()
        no = lambda i: f"{pre}-{n}{i:02d}"
        sheets = []
        b = o["ring"].union(site.boundary).bounds
        if o["type"] == "tied": b = o["ring"].buffer(o["reach"]).union(site.boundary).bounds
        mar = 5
        vw, vh = 445, 545
        sc = draw.fit(b[2] - b[0] + 2 * mar, b[3] - b[1] + 2 * mar, vw, vh)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        hw, hh = vw * sc / 2000, vh * sc / 2000
        crop = (cx - hw, cy - hh, cx + hw, cy + hh)
        M = draw.Model(doc, sc)
        draw.option_plan(M, site, o, crop)
        sh = draw.Sheet(doc, meta, no(1), f"OPTION {o['key']}: LAYOUT PLAN AND SCHEDULES")
        sh.view(24, 36, vw, vh, cx, cy, sc)
        sh.view_title(28, 26, f"OPTION {o['key']}: ELS LAYOUT PLAN", sc)
        x, y = 480, 572
        sh.head(x, y, f"OPTION {o['key']} - {o['status'].upper()}", 4.5)
        y = sh.para(x, y - 9, 240, [o["title"] + ".", o["reason"]], 2.8, False) - 4
        for key, title, cols, rows in schedules(site, o):
            k = 240 / sum(cols)
            y = sh.table(x, y, [c * k for c in cols], rows, 2.2, title=title, key=key) - 9
            allsched.append((o["key"], title, rows))
        y = sh.table(x, y, [90, 50, 100], [["Adjoining feature", "Distance (m)", "Preliminary ground settlement (mm)"]] +
                     [[s["name"], fmt(s["distance"]), str(s["settlement"])] for s in o["settle"]], 2.2, title="SETTLEMENT SCREENING (0.3% OF DEPTH AT THE EDGE, ZERO AT 2 x DEPTH)", key="settle") - 9 if o["settle"] else y
        leg = [("ELS-BOUNDARY", "Site boundary"), ("ELS-CAP", "Pile cap"), ("ELS-UTILITY", "Existing utility"), ("ELS-NEIGHBOUR", "Existing building")]
        if "wall" in o: leg += [("ELS-WALL", "Proposed pile wall")] + ([("ELS-TIEBACK", "Tie-back and its extent")] if o["wall"]["tied"] else [("ELS-STRUT", "Strut / waling")])
        if o["type"] != "tied" and "slope" in o: leg += [("ELS-CUT", "Soil berm" if o["type"] == "raking" else "Temporary cut")]
        if o["type"] == "cut": leg += [("ELS-OUTSIDE", "Land outside the boundary")]
        sh.head(x, y, "LEGEND")
        for i, (l, t) in enumerate(leg):
            lx, ly = x + (i % 3) * 80, y - 8 - (i // 3) * 6
            sh.p.add_line((lx, ly), (lx + 16, ly), {"layer": l, "ltscale": 5})
            sh.text(lx + 19, ly - 1, t, 2.4)
        sheets.append(sh)

        # sections, kept in model space well clear of the plan
        sh = draw.Sheet(doc, meta, no(2), f"OPTION {o['key']}: SECTIONS A-A AND B-B")
        org = (site.boundary.bounds[2] + 400, site.boundary.bounds[1])
        probe = {}
        for nm in "AB":
            c, ax = draw.section_axes(site)
            rr, bd = draw._cross(o["ring"], c, ax[nm]), draw._cross(site.boundary, c, ax[nm])
            ext = max(6, (o["reach"] + 1) if o["type"] == "tied" else 6)
            more = 10 if o["type"] == "raking" else 6
            probe[nm] = (min(rr[0] - (ext if o["type"] == "tied" else 0), bd[0]) - more, max(rr[1] + (ext if o["type"] == "tied" else 0), bd[1]) + more)
        ht = site.egl + 7 - ((o["wall"]["toe"] if "wall" in o else site.fl - 4) - 3)
        ss = draw.fit(max(p[1] - p[0] for p in probe.values()), ht, 690, 255)
        M2 = draw.Model(doc, ss)
        oy = org[1]
        for i, nm in enumerate("AB"):
            yo = oy + i * 200
            ex = draw.section(M2, site, o, nm, org[0], yo, span=probe[nm])
            vy = 315 if i == 0 else 35
            sh.view(24, vy, 700, 260, org[0] + (ex[0] + ex[1]) / 2, yo + (ex[2] + ex[3]) / 2 + .5, ss)
            sh.view_title(28, vy - 8, f"SECTION {nm}-{nm}", ss)
        sh.anchors["section"] = (24, 315, 700, 255)
        sheets.append(sh)

        # stages
        sq = sequence(site, o)
        per = 6
        for q in range(0, len(sq), per):
            part = sq[q:q + per]
            sh = draw.Sheet(doc, meta, no(3 + q // per), f"OPTION {o['key']}: CONSTRUCTION SEQUENCE, SECTION A-A")
            c, ax = draw.section_axes(site)
            rr = draw._cross(o["ring"], c, ax["A"])
            pad = 9 if o["type"] == "raking" else 5
            span = (max(probe["A"][0], rr[0] - pad), min(probe["A"][1], rr[1] + pad)) if o["type"] != "tied" else probe["A"]
            st = draw.fit(span[1] - span[0], ht, 225, 225)
            M3 = draw.Model(doc, st)
            for i, (t, txt, stg) in enumerate(part):
                ox, yo = org[0] + 300 * (i + 1 + q), oy + 500
                ex = draw.section(M3, site, o, "A", ox, yo, stage=stg, span=span)
                px, py = 24 + (i % 3) * 235, 345 if i < 3 else 65
                sh.view(px, py, 230, 230, ox + (ex[0] + ex[1]) / 2, yo + (ex[2] + ex[3]) / 2, st)
                sh.text(px + 4, py - 8, f"{t}   (1 : {st})", 3.5)
                sh.para(px + 4, py - 15, 220, [txt], 2.6, False)
            sheets.append(sh)

        # monitoring
        sh = draw.Sheet(doc, meta, no(3 + math.ceil(len(sq) / per)), f"OPTION {o['key']}: MONITORING PLAN AND SCHEDULE")
        pts = draw.monitoring(site, o)
        off = -1000                                         # copy of the plan so instruments stay off the layout view
        import shapely.affinity as aff
        xs = [p[2] for p in pts] + [b[0], b[2]]; ys = [p[3] for p in pts] + [b[1], b[3]]
        mb = (min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5)
        sm = draw.fit(mb[2] - mb[0], mb[3] - mb[1], vw, vh)
        Mm = draw.Model(doc, sm)
        from copy import copy
        s2 = copy(site)
        mv = lambda g: aff.translate(g, off, 0)
        s2.boundary, s2.cap = mv(site.boundary), mv(site.cap)
        s2.neigh = [dict(a, poly=mv(a["poly"])) for a in site.neigh]
        s2.land = [dict(a, poly=mv(a["poly"])) for a in site.land]
        s2.util = [dict(a, line=mv(a["line"])) for a in site.util]
        s2.d = dict(site.d, pile_caps=[dict(c, polygon=[[p[0] + off, p[1]] for p in c["polygon"]]) for c in site.d["pile_caps"]], boreholes=[])
        cx, cy = (mb[0] + mb[2]) / 2 + off, (mb[1] + mb[3]) / 2
        hw, hh = vw * sm / 2000, vh * sm / 2000
        draw.base_plan(Mm, s2, (cx - hw, cy - hh, cx + hw, cy + hh))
        Mm.shape(mv(o["ring"]), "ELS-WALL" if o["type"] in ("wall", "tied") else "ELS-CUT")
        if o["type"] == "raking": Mm.shape(mv(o["ring"]), "ELS-WALL")
        if o["type"] == "hybrid": Mm.shape(mv(o["line"]), "ELS-WALL")
        draw.draw_monitor(Mm, [(a, n_, x_ + off, y_) for a, n_, x_, y_ in pts])
        sh.view(24, 36, vw, vh, cx, cy, sm)
        sh.view_title(28, 26, f"OPTION {o['key']}: MONITORING PLAN", sm)
        x = 480
        count = [[c, CODES[c][0], CODES[c][1], str(sum(p[0] == c for p in pts))] for c in CODES if any(p[0] == c for p in pts)]
        rows = [["Mark", "Instrument", "Reading", "Number"]] + count
        y = sh.table(x, 572, [25, 95, 85, 35], rows, 2.4, title="SCHEDULE OF INSTRUMENTS", key="instr") - 10
        allsched.append((o["key"], "SCHEDULE OF INSTRUMENTS", rows))
        y = sh.table(x, y, [70, 34, 34, 34, 34, 34], TRIG + [scen.trigger_row(site.H)], 2.3, title="TRIGGER LEVELS (PNAP APP-137, NOVEMBER 2024, PROVISIONAL; LAST ROW ONLY IF AGREED)", key="trigger") - 10
        low = site.d.get("groundwater_low")
        gw = [["Groundwater", "Trigger (mPD)", "Basis"], ["Upper trigger", f"{site.gwl - .5:+.2f}", "0.5 m below the ULS design level"]]
        gw.append(["Lower trigger", f"{low + .5:+.2f}" if low is not None else "To be set", "0.5 m above the lowest allowable level, taken as the lowest observed" if low is not None else "Lowest observed level not given"])
        y = sh.table(x, y, [60, 50, 130], gw, 2.3, title="GROUNDWATER TRIGGERS (GEO 1/2023, 9.2.2.7)", key="gw") - 10
        y = sh.table(x, y, [32, 208], RESP, 2.3, title="RESPONSE PLAN") - 10
        sh.head(x, y, "MONITORING NOTES")
        sh.para(x, y - 8, 240, ["Read daily while piling, dewatering or excavating next to the instrument, and weekly at other times (proposed; RSE/RGE to confirm).",
                                "Send initial readings to BD before works start and later readings every two weeks (BD general requirements SE-SC2).",
                                "Treat a 5 mm change between two daily readings, or any sign of distress, as Action Level 3.",
                                "Set tighter limits for sensitive buildings, railway, tunnels and gas or water mains with their owners."], 2.4)
        sheets.append(sh)
        # wall type and strut level study
        if "wall" in o:
            sh = draw.Sheet(doc, meta, no(5 + math.ceil(len(sq) / per)), f"OPTION {o['key']}: WALL TYPE AND STRUT LEVEL STUDY")
            allsched += study_sheet(site, o, sh)
            study = sh
        # design scenarios
        sh = draw.Sheet(doc, meta, no(4 + math.ceil(len(sq) / per)), f"OPTION {o['key']}: DESIGN SCENARIOS TO GEO PUBLICATION NO. 1/2023")
        rows = scen.simple(site, o)
        y = scen.draw_table(sh, rows, 30, 566)
        sh.head(30, y - 12, "NOTES")
        sh.para(30, y - 21, 420, scen.NOTES, 2.8)
        scen.sketches(sh, rows, wall="wall" in o, strut=bool(o.get("wall") and o["wall"]["struts"]))
        allsched.append((o["key"], "DESIGN SCENARIOS TO GEO 1/2023", rows))
        o["scenarios"] = [dict(zip(rows[0], r)) for r in rows[1:]]
        sheets.append(sh)
        if "wall" in o: sheets.append(study)
        if sc > 100 and max(b[2] - b[0], b[3] - b[1]) < 80:
            fnd.append((o["key"], "wall" if "wall" in o else "slope", "Minor", f"The layout is drawn at 1:{sc}. ADV-33 expects 1:100 or larger unless the works are very extensive; split the sheet for submission."))
        finish(doc, sheets, f"{pre}-{n}00_Option_{o['key']}")

    import pymupdf
    pdf = pymupdf.open()
    for p in pdfs: pdf.insert_pdf(pymupdf.open(p))
    pdf.set_toc([[1, p, i + 1] for i, p in enumerate(pages)])
    clean = os.path.join(out, f"{pre}_drawings.pdf")
    pdf.save(clean, deflate=True, garbage=3)
    keys = [o["key"] for o in drawn]
    comm = []
    for k, a, sev, t in fnd:
        no = f"{pre}-001" if k not in keys else f"{pre}-{keys.index(k) + 1}01"
        an = anchors[no]
        rect = an.get(a) or an.get("wall") or an.get("slope") or an.get("compare")
        comm.append(dict(page=pages.index(no) + 1, sheet=no, option=k, severity=sev, text=t, rect_mm=list(rect)))
    marked = os.path.join(out, f"{pre}_review_markup.pdf")
    miss = els_markup.mark(clean, comm, marked)
    book(os.path.join(out, f"{pre}_schedules.xlsx"), r, allsched, comm)
    dump = dict(submission=sub, recommended=r["best"], comments=comm, options=[
        {k: v for k, v in o.items() if k in ("key", "title", "status", "reason", "outside", "volume", "steel", "consents", "settle", "wall", "slope", "h1", "run", "reach", "scenarios", "rk", "wall_study", "strut_study")} | ({"side_walls": [None if not q else {k: v for k, v in q.items() if k != "zone"} for q in o["side_walls"]]} if o.get("side_walls") else {}) for o in r["options"]])
    with open(os.path.join(out, "results.json"), "w") as f:
        json.dump(dump, f, indent=1, default=float)
    return r, files, clean, marked, comm, miss


def book(path, r, sched, comm):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    def put(ws, rows, widths, start=1):
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                c = ws.cell(start + i, j + 1, v)
                c.alignment = Alignment(wrap_text=True, vertical="top")
                if i == 0:
                    c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="DDE6F0")
        for j, w in enumerate(widths): ws.column_dimensions["ABCDEFGHIJKLMN"[j]].width = max(w, ws.column_dimensions["ABCDEFGHIJKLMN"[j]].width or 0)
    ws = wb.active
    ws.title = "Options"
    put(ws, [["Option", "Scheme", "Status", "Land outside (m2)", "Excavation (m3)", "Steel (t)", "Reason", "Consents"]] +
        [[o["key"], o["title"], o["status"], round(o["outside"]), round(o["volume"]), o["steel"], o["reason"], "\n".join(o["consents"])] for o in r["options"]], [8, 40, 18, 14, 14, 10, 60, 80])
    ws.freeze_panes = "A2"
    for o in r["options"]:
        ws = wb.create_sheet(f"Option {o['key']}")
        row = 1
        for k, t, rows in sched:
            if k != o["key"]: continue
            ws.cell(row, 1, t).font = Font(bold=True, size=12)
            put(ws, rows, [24] * len(rows[0]), row + 1)
            row += len(rows) + 3
    ws = wb.create_sheet("Review comments")
    put(ws, [["Ref", "Sheet", "Option", "Severity", "Comment", "Response by", "Response", "Closed"]] +
        [[f"R{i}", c["sheet"], c["option"], c["severity"], c["text"], "", "", ""] for i, c in enumerate(comm, 1)], [7, 12, 8, 10, 90, 16, 50, 10])
    ws.freeze_panes = "A2"
    wb.save(path)


def to_dwg(files):
    """DWG needs an outside converter; AutoCAD itself opens the DXF and can save it as DWG."""
    out = []
    oda = shutil.which("ODAFileConverter")
    lib = shutil.which("dxf2dwg")
    for f in files:
        t = f[:-4] + ".dwg"
        if oda:
            d = os.path.dirname(os.path.abspath(f))
            subprocess.run([oda, d, d, "ACAD2018", "DWG", "0", "1", os.path.basename(f)], check=False, capture_output=True, timeout=120)
        elif lib:
            # LibreDWG writes the 2000 format reliably; newer formats do not survive a round trip
            import ezdxf
            old = ezdxf.readfile(f)
            old.dxfversion = "R2000"
            tmp = os.path.join(tempfile.mkdtemp(), "r2000.dxf")
            old.saveas(tmp)
            subprocess.run([lib, "--as", "r2000", "-y", "-o", t, tmp], check=False, capture_output=True, timeout=120)
        if os.path.exists(t) and os.path.getsize(t) > 1000: out.append(t)
    return out


def main(a):
    if len(a) < 2: sys.exit(__doc__)
    try:
        site = calc.Site(json.load(open(a[0])))
        r, files, clean, marked, comm, miss = build(site, a[1])
    except (ValueError, KeyError) as e:
        sys.exit(f"INPUT ERROR: {e}")
    print(f"Open cut: {r['slope']['angle']} deg, FoS {r['slope']['fos']:.2f} ({r['slope']['why']}); leaves the site: {r['leaves']}")
    for o in r["options"]:
        print(f"Option {o['key']}: {o['status']:<19} {o['title']} | outside {o['outside']:.0f} m2 | dig {o['volume']:.0f} m3 | steel {o['steel']:.0f} t")
    print("Recommended:", r["best"], "| comments:", len(comm))
    for m in miss: print("WARNING", m)
    for f in files + [clean, marked]: print(f)
    if "--dwg" in a:
        d = to_dwg(files)
        print("\n".join(d) if d else "DWG not written: no ODAFileConverter or dxf2dwg found. Open the DXF in AutoCAD and use SAVEAS.")


if __name__ == "__main__":
    main(sys.argv[1:])
