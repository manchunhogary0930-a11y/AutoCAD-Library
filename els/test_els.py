"""Checks of the hand methods against closed forms and of the option rules. Run: python3 test_els.py"""
import copy
import json
import math
import os
import tempfile
import unittest

import numpy as np

import els
import els_calc as c
import els_scenario as sc
import els_site
from shapely.geometry import Point

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = json.load(open(os.path.join(HERE, "sample_site.json")))


def site(**kw):
    d = copy.deepcopy(BASE)
    p = kw.pop("parameters", {})
    d.update(kw)
    d["parameters"] = {**d["parameters"], **p}
    return c.Site(d)


SAND = [dict(name="SAND", top=5.0, gamma=19, phi=34, c=0, N=15)]


class Hand(unittest.TestCase):
    def test_cantilever(self):
        s = site(strata=SAND, surcharge=0, groundwater_high=-50, formation_level=2.0, parameters=dict(gwl_rise=0))
        s.gwl = -60
        ka, kp = (math.tan(math.radians(45 + g * 17)) ** 2 for g in (-1, 1))
        d = 3 / ((kp / (1.5 * ka)) ** (1 / 3) - 1)          # Ka(H+d)^3 = Kp d^3 / 1.5
        self.assertAlmostEqual(c._embed(s, 5, 2, 0, None), d, delta=0.12)

    def test_single_prop(self):
        s = site(strata=SAND, surcharge=0, formation_level=0.0)
        s.gwl = -60
        ka, kp = (math.tan(math.radians(45 + g * 17)) ** 2 for g in (-1, 1))
        H, a = 5.0, 1.0
        f = lambda d: ka * (H + d) ** 2 * (2 / 3 * (H + d) - a) - kp / 1.5 * d * d * (H - a + 2 / 3 * d)
        lo, hi = 0.1, 10
        for _ in range(60):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if f(m) > 0 else (lo, m)
        self.assertAlmostEqual(c._embed(s, 5, 0, 0, 4.0), lo, delta=0.12)
        T, M = c._stage(s, 5, 0, -lo - 0.5, 0, [4.0])
        T0 = 19 / 2 * (ka * (H + lo) ** 2 - kp / 1.5 * lo * lo)
        self.assertAlmostEqual(T[0], T0, delta=0.05 * T0)
        z = math.sqrt(2 * T0 / (19 * ka))                   # zero shear above dig level
        self.assertLess(z, H)
        self.assertAlmostEqual(M, T0 * (z - a) - 19 * ka * z ** 3 / 6, delta=0.05 * M)

    def test_multi_prop_total_load(self):
        s = site(strata=SAND, surcharge=0, formation_level=-5.0)
        s.gwl = -60
        T, _ = c._stage(s, 5, -5, -12, 0, [4.0, 1.0, -2.0])
        self.assertTrue(all(t > 0 for t in T))
        ka = math.tan(math.radians(28)) ** 2
        self.assertGreater(sum(T), 0.8 * 19 / 2 * ka * 100)

    def test_slope(self):
        s = site(strata=[dict(name="S", top=5.0, gamma=19, phi=35, c=0)], surcharge=0, formation_level=0.0)
        s.gwl = -60
        self.assertAlmostEqual(c.bishop(s, 30, 5, 0), math.tan(math.radians(35)) / math.tan(math.radians(30)), delta=0.03)
        # Taylor's chart: slope 30 deg, mobilised phi 20 deg, stability number 0.025
        F = 1.4
        s = site(strata=[dict(name="S", top=5.0, gamma=19, phi=math.degrees(math.atan(F * math.tan(math.radians(20)))), c=F * .025 * 19 * 5)], surcharge=0, formation_level=0.0)
        s.gwl = -60
        self.assertAlmostEqual(c.bishop(s, 30, 5, 0), F, delta=0.07)

    def test_chs(self):
        kg, I, Z = c._chs(508, 16)                           # BD sample drawing: 194 kg/m, 74900 cm4, 2950 cm3
        self.assertAlmostEqual(kg, 194, delta=1); self.assertAlmostEqual(I, 74900, delta=100); self.assertAlmostEqual(Z, 2950, delta=5)

    def test_strut_strength(self):
        # BS 5950 Annex C by hand: pE = 316.1, lambda0 = 15.1, eta = 0.357, phi = 392.0
        self.assertAlmostEqual(c._pc(80, 355), 188.5, delta=1)
        self.assertAlmostEqual(c._pc(10, 345), 345, delta=2)


class Rules(unittest.TestCase):
    def opts(self, **kw):
        s = site(**kw)
        r = c.options(s)
        self.assertGreaterEqual(len(r["options"]), 3)
        for o in r["options"]:
            if o["type"] in ("wall", "hybrid", "tied") and o["status"] != "Not feasible":
                self.assertTrue(s.boundary.contains(o.get("line") or o["ring"]))
            if "slope" in o: self.assertLessEqual(o["slope"]["angle"], 30)
        return s, r, {o["key"]: o for o in r["options"]}

    def test_sample(self):
        _, r, o = self.opts()
        self.assertTrue(r["leaves"])
        self.assertEqual(o["A"]["type"], "wall"); self.assertEqual(o["B"]["status"], "Subject to consent"); self.assertEqual(o["C"]["type"], "hybrid")

    def test_cap_of_30(self):
        _, r, _ = self.opts(strata=[dict(name="CDG", top=5.0, gamma=19, phi=40, c=15, N=25)], groundwater_high=-9)
        self.assertEqual(r["slope"]["angle"], 30)

    def test_fits_inside(self):
        _, r, o = self.opts(site_boundary=[[835060, 819450], [835180, 819450], [835180, 819580], [835060, 819580]], neighbours=[], adjoining_land=[])
        self.assertFalse(r["leaves"]); self.assertEqual(o["B"]["status"], "Feasible"); self.assertEqual(o["B"]["outside"], 0)

    def test_land_refused_or_unknown(self):
        land = copy.deepcopy(BASE["adjoining_land"])
        land[0]["borrow"] = "no"
        _, _, o = self.opts(adjoining_land=land)
        self.assertEqual(o["B"]["status"], "Not feasible")
        _, _, o = self.opts(adjoining_land=[])
        self.assertEqual(o["B"]["status"], "Subject to consent")
        self.assertTrue(any("no owner" in t for t in o["B"]["consents"]))

    def test_tight_site_uses_tiebacks(self):
        _, _, o = self.opts(site_boundary=[[835107, 819504], [835129, 819504], [835129, 819520], [835107, 819520]])
        self.assertEqual(o["C"]["type"], "tied"); self.assertGreater(o["C"]["outside"], 0)
        self.assertTrue(any("streamlined" in t for t in o["C"]["consents"]))

    def test_no_room_for_wall(self):
        _, _, o = self.opts(site_boundary=[[835108.8, 819505.8], [835127.2, 819505.8], [835127.2, 819518.2], [835108.8, 819518.2]])
        self.assertEqual(o["A"]["status"], "Not feasible")

    def test_deep_rock_and_clay(self):
        _, _, o = self.opts(formation_level=-7.0, rockhead_level=-9.0)
        self.assertEqual(o["A"]["wall"]["kind"], "pipe")
        self.assertEqual(o["A"]["wall"]["toe"], -10.0)
        st = copy.deepcopy(BASE["strata"]); st[-1]["top"] = -16.0; st.insert(2, dict(name="MARINE CLAY", top=-1.0, gamma=16, phi=22, c=0, su=12, N=2))
        _, _, o = self.opts(strata=st, formation_level=-1.5)
        self.assertLess(o["A"]["wall"]["heave"], 1.5)
        self.assertEqual(o["A"]["status"], "Needs further design")
        self.assertIn(o["A"]["wall"]["kind"], ("pipe", "bored"))      # no sheet pile carries it
        self.assertTrue(o["A"]["wall"]["fos_short"] is not None)

    def test_overstressed_is_not_feasible(self):
        _, r, o = self.opts(parameters=dict(wall_type="sheet"), formation_level=-12.0)
        self.assertEqual(o["A"]["status"], "Needs further design")
        self.assertNotEqual(r["best"], "A")

    def test_l_shaped_cap(self):
        cap = [[835109, 819506], [835127, 819506], [835127, 819512], [835118, 819512], [835118, 819518], [835109, 819518]]
        _, _, o = self.opts(pile_caps=[dict(name="PC1", polygon=cap)])
        self.assertTrue(any("not rectangular" in n[1] for n in o["A"]["notes"]))

    def test_bad_input(self):
        for kw in (dict(pile_cap=[]), dict(parameters=dict(max_angle=20)), dict(formation_level=6), dict(strata=[]), dict(site_boundary=[[0, 0], [1, 1], [0, 1], [1, 0]])):
            with self.assertRaises(ValueError): site(**kw)


class Alternatives(unittest.TestCase):
    """Wall types, strut levels, uneven ground and raking struts."""
    def test_concrete_moments(self):
        import els_walls as W
        # slab by hand: d = 0.705, T = 0.004*0.8*0.87*500e3 = 1392 kN, a = 1392/(0.45*35e3) = 0.0884, z = 0.661
        self.assertAlmostEqual(W.slab_moment(.8, .004), 920, delta=3)
        # round section against a fine bar ring and a numerical compression block
        D, r = .9, .02
        As = r * math.pi * D * D / 4
        ys = np.cos(np.linspace(0, 2 * math.pi, 2000, endpoint=False)) * (D / 2 - .107)
        y = np.linspace(-D / 2, D / 2, 20001); b = 2 * np.sqrt(np.maximum(D * D / 4 - y * y, 0))
        def solve(x):
            on = y >= D / 2 - .9 * x
            f = .45 * 35e3 * b * on * (y[1] - y[0])
            s = np.clip(.0035 * (x - (D / 2 - ys)) / x * 2e5, -435, 435) * 1000 * As / 2000
            return f.sum() + s.sum(), (f * y).sum() + (s * ys).sum()
        lo, hi = .05, .9
        for _ in range(50):
            m = (lo + hi) / 2
            lo, hi = (lo, m) if solve(m)[0] > 0 else (m, hi)
        self.assertAlmostEqual(W.circle_moment(D, r), solve(lo)[1], delta=.02 * solve(lo)[1])

    def test_wall_types(self):
        import els_walls as W
        s = site(); line = s.cap.buffer(1.35, join_style=2)
        w = c.wall_design(s, line, s.egl, s.q)
        r = {x["kind"]: x for x in W.study(s, w, 4.0)}
        self.assertEqual(set(r), set(W.NAMES))
        self.assertEqual(r["planking"]["verdict"], "Not suitable"); self.assertTrue(r["sheet"]["best"])
        self.assertEqual({x["kind"] for x in W.study(s, w, .5) if "m of room" in x["why"]}, {"bored", "diaphragm"})
        hard = site(strata=[dict(name="CDG", top=5.0, gamma=19, phi=35, c=5, N=60)])
        self.assertIn("pre-boring", next(x for x in W.study(hard, c.wall_design(hard, line, 5, 20)) if x["kind"] == "sheet")["why"])
        for k in W.NAMES:
            self.assertEqual(c.wall_design(site(parameters=dict(wall_type=k)), line, 5, 20)["kind"], k)
        with self.assertRaises(ValueError): c.wall_design(site(parameters=dict(wall_type="brick")), line, 5, 20)

    def test_strut_levels(self):
        import els_walls as W
        s = site(parameters=dict(strut_levels=[3.0])); line = s.cap.buffer(1.35, join_style=2)
        w = c.wall_design(s, line, 5, 20)
        self.assertEqual(w["struts"], [3.0])
        r = W.strut_study(site(), line, 5, 20, [4.0, 2.0])
        mid = next(x for x in r if x["levels"] == [3.0])
        self.assertEqual(mid["M"], w["M"]); self.assertEqual(sum(x["best"] for x in r), 1); self.assertEqual(sum(x["drawn"] for x in r), 1)
        with self.assertRaises(ValueError): c.wall_design(site(parameters=dict(strut_levels=[3.0, 2.5])), line, 5, 20)

    def uneven(self, high):
        return [[x, y, z] for x in (835100, 835117, 835134) for y, z in ((819500, 5.0), (819526, high))]

    def test_uneven_ground_adds_tiebacks(self):
        o = {x["key"]: x for x in c.options(site(ground_points=self.uneven(7.5)))["options"]}
        self.assertEqual(o["E"]["type"], "tied")
        h = [x["level"] for x in o["E"]["side_walls"]]
        self.assertGreater(max(h) - min(h), 2)
        for x in o["E"]["side_walls"]: self.assertAlmostEqual(x["wall"]["H"], x["level"] + .5, delta=.01)
        self.assertEqual(o["A"]["status"], "Needs further design")           # top strut is above the low side
        self.assertEqual(o["A"]["wall"]["top"], max(h))
        for k in "AC":                     # no option may prop against air on the low side and still be called feasible
            if k in o and o[k].get("wall", {}).get("struts") and max(o[k]["wall"]["struts"]) > min(h) - .3: self.assertNotEqual(o[k]["status"], "Feasible")
        for r in o["A"]["strut_study"]: self.assertFalse(r["ok"] and max(r["levels"] or [0]) > min(h) - .3)
        if "rk" in o["F"]: self.assertLessEqual(o["F"]["rk"]["level"], min(h) - .5)
        self.assertNotIn("E", [x["key"] for x in c.options(site(ground_points=self.uneven(5.6)))["options"]])

    def test_tieback_layers(self):
        s = site(groundwater_high=1.0, formation_level=0.5); line = s.cap.buffer(1.35, join_style=2)
        long = lambda w: max(r["fixed"] for r in w["supports"])
        a, b = c.wall_design(s, line, 5, 20, tied=True), c.tied_design(s, line, 5)
        self.assertLessEqual(long(b), long(a)); self.assertGreaterEqual(len(b["struts"]), len(a["struts"]))

    def test_raking_struts(self):
        import els_rake as R
        s = site()
        F = next(x for x in c.options(s)["options"] if x["key"] == "F")
        k, g = F["rk"], F["geom"]
        self.assertEqual(F["status"], "Feasible")
        self.assertLessEqual(k["berm_angle"], 30); self.assertGreaterEqual(k["hold"], 1.5); self.assertGreaterEqual(F["wall"]["fos_first"], 1.49)
        self.assertTrue(s.boundary.contains(F["ring"])); self.assertTrue(s.cap.buffer(.01).contains(g["core"]))
        self.assertGreaterEqual(g["core"].distance(g["face"].exterior), k["berm_run"])
        self.assertAlmostEqual(k["berm_run"], k["berm_width"] + (k["berm_crest"] + .5) / math.tan(math.radians(k["berm_angle"])), delta=.1)
        x = k["sides"][0]; b = math.atan2(k["level"] - k["base"], x["run"])
        self.assertAlmostEqual(x["N"], 1.4 * k["T"] * x["spacing"] / math.cos(b), delta=.02 * x["N"])
        self.assertAlmostEqual(x["V"], k["T"] * x["spacing"] * math.tan(b), delta=.02 * x["V"])
        # the strut stays above the berm: check at the edge of the berm top
        self.assertGreater(k["level"] - k["berm_width"] * math.tan(b), k["berm_crest"] + .2)
        # square corner: force 1.41 x load x length for a 45 degree strut
        sq = dict(face=Point(0, 0).buffer(10, cap_style=3), core=Point(0, 0).buffer(4, cap_style=3))
        sides, rk, cs = R.layout(s, sq, 3.0)
        self.assertEqual(len(rk), 12); self.assertAlmostEqual(cs[0]["k"], 3 * math.sqrt(2), delta=.01); self.assertAlmostEqual(cs[0]["thrust"], 3, delta=.01)
        for i, a, b in rk: self.assertAlmostEqual(math.dist(a, b), 6, delta=.01)

    def test_raking_needs_room(self):
        o = {x["key"]: x for x in c.options(site(site_boundary=[[835107, 819504], [835129, 819504], [835129, 819520], [835107, 819520]]))["options"]}
        self.assertEqual(o["F"]["status"], "Not feasible")


class WholeSite(unittest.TestCase):
    """60 x 40 m site at +10. One pile cap 2 m from the west side, one in the middle."""
    def solve(self, **kw):
        d = dict(site_boundary=[[0, 0], [60, 0], [60, 40], [0, 40]], ground_points=[[0, 0, 10], [60, 0, 10], [60, 40, 10], [0, 40, 10]],
                 pile_caps=[dict(name="W", formation_level=6.0, polygon=[[2, 12], [12, 12], [12, 28], [2, 28]]),
                            dict(name="M", formation_level=7.0, polygon=[[30, 15], [40, 15], [40, 25], [30, 25]])],
                 strata=[dict(name="CDG", depth=0, gamma=19, phi=35, c=5, N=20)], groundwater_depth=5)
        d.update(kw)
        s = els_site.SitePlan(d)
        return s, els_site.solve(s)

    def test_wall_only_where_the_slope_leaves(self):
        s, r = self.solve()
        A, B, C = r["options"]
        self.assertEqual({w["cap"] for w in A["walls"] + C["walls"]}, {"W"})
        self.assertAlmostEqual(max(w["h"] for w in A["walls"]), 4.0, delta=0.01)
        self.assertAlmostEqual(max(w["h"] for w in C["walls"]), 4 - 2 * math.tan(math.radians(30)), delta=0.03)
        self.assertAlmostEqual(r["residual"].max(), 4 - 2 * math.tan(math.radians(30)), delta=0.03)
        run = 4 / math.tan(math.radians(30))
        self.assertGreater(B["outside"], (run - 2) * 16)
        self.assertLess(B["outside"], (run - 2) * (16 + 2 * run))
        self.assertEqual(A["outside"] + C["outside"], 0)
        self.assertLess(A["volume"], C["volume"]); self.assertLess(C["volume"], B["volume"])

    def test_walls_follow_the_outline(self):
        for w1 in (1, 2, 3):
            s, r = self.solve(ground_points=[[0, 0, 10.2], [60, 0, 9.6], [60, 40, 10], [0, 40, 10.6]], wall_types=[
                dict(type="B", max_height=w1, layers=0), dict(type="A", max_height=w1 + .7, layers=1), dict(type="C", max_height=6, layers=2)])
            for o in r["options"]:
                for w in o["walls"]:
                    cap = next(c["poly"] for c in s.caps if c["name"] == w["cap"])
                    self.assertTrue(cap.exterior.buffer(0.15).contains(w["line"]))

    def test_types_and_cap(self):
        s, r = self.solve(parameters=dict(max_cut_angle=45))
        self.assertEqual(s.a, 30)
        self.assertEqual({w["type"] for w in r["options"][0]["walls"]}, {"A"})
        self.assertEqual({w["type"] for w in r["options"][2]["walls"]}, {"B"})

    def test_slope_too_steep_for_the_soil(self):
        _, r = self.solve(strata=[dict(name="FILL", depth=0, gamma=19, phi=30, c=0, N=8)])
        self.assertEqual([o["status"] for o in r["options"][1:]], ["Needs further design"] * 2)

    def test_volume_of_a_pit(self):
        _, r = self.solve(pile_caps=[dict(name="M", formation_level=7.0, polygon=[[25, 15], [35, 15], [35, 25], [25, 25]])])
        a, run = 100, 3 / math.tan(math.radians(30))
        v = 100 * 3 + 40 * run * 3 / 2 + math.pi * run ** 2 * 3 / 3
        self.assertAlmostEqual(r["options"][2]["volume"], v, delta=0.03 * v)
        self.assertEqual([len(o["walls"]) for o in r["options"]], [0, 0, 0])

    def test_refused_land_and_bad_input(self):
        land = [dict(name="LOT 2", tenure="private", borrow="no", polygon=[[-20, -5], [0, -5], [0, 45], [-20, 45]])]
        self.assertEqual(self.solve(adjoining_land=land)[1]["options"][1]["status"], "Not feasible")
        with self.assertRaises(ValueError): self.solve(ground_level=5)


class Stages(unittest.TestCase):
    """sample_stage.json: a 4.5 m cap 3 m from the road side and a 2.8 m podium 3 m from agreed land."""
    @classmethod
    def setUpClass(cls):
        import els_stage
        cls.S = els_stage
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_stage.json")) as f: cls.d = json.load(f)
        cls.site = els_stage.Plan(cls.d)
        cls.opts = {o.key: o for o in els_stage.make(cls.site)}

    def test_which_side_gets_a_wall(self):
        A, B, C = (self.opts[k] for k in "ABC")
        self.assertEqual([len(o.walls) for o in (A, B, C)], [2, 0, 1])
        self.assertEqual(A.out.area, 0)
        self.assertTrue(all(-15 <= x <= 0.01 for x in (C.out.bounds[0], C.out.bounds[2])))
        self.assertEqual([o.status for o in (A, B, C)], ["Feasible", "Subject to consent", "Feasible"])
        self.assertTrue(self.site.b.contains(A.walls[1]["line"]))

    def test_levels_and_berm(self):
        C, t = self.opts["C"], math.tan(math.radians(30))
        self.assertAlmostEqual(C.level(30, 10)[0], 4.5); self.assertAlmostEqual(C.level(30, 43)[0], 6.2 + 3 * t)
        self.assertAlmostEqual(C.level(30, 2.5)[0], 4.5 + .5 * t); self.assertAlmostEqual(C.level(30, 2.5, 1)[0], 7 - .5 * t)
        self.assertAlmostEqual(C.level(30, 1)[0], 9.0)          # ground behind the wall is untouched

    def test_toe_levels(self):
        for r in self.opts["A"].runs:
            if r.get("inline"): continue              # overlap piles take the toe of the wall they continue
            self.assertLessEqual(r["toe"], r["cases"][0]["toe"] + 1e-9); self.assertLess(r["cases"][0]["toe"] - r["toe"], .5)
            self.assertLess(r["toe_alt"][0][1], r["toe"])      # weaker soil needs a deeper toe
            self.assertAlmostEqual(r["h"], 9 - r["fel"], delta=.01)
        # a flat floor gives the same toe as the wall design on its own
        w = self.opts["A"].walls[1]
        r = next(r for r in w["runs"] if r["length"] > 15)
        cs = self.S._calc_site(self.site, self.d["soil_cases"][0], r["cases"][0]["eff"], 0, .5)
        cs.gwl = self.S._gwl(self.site, cs.fl)
        self.assertAlmostEqual(cs.gwl, 6.2 + 2.8 / 3, delta=.01)      # given water +6.0 is below the dig: a third of the depth
        self.assertAlmostEqual(c.wall_design(cs, cs.cap, cs.egl, cs.q)["toe"], r["cases"][0]["toe"], delta=.15)

    def test_lower_floor_in_front_deepens_the_toe(self):
        deep = json.loads(json.dumps(self.d))
        deep["pile_caps"].append(dict(name="PIT", formation_level=2.5, polygon=[[22, 6], [38, 6], [38, 12], [22, 12]]))
        toe = lambda opts: next(r["toe"] for o in opts if o.key == "C" for r in o.runs if r["type"] == "2")
        self.assertLess(toe(self.S.make(self.S.Plan(deep))), toe(self.opts.values()))

    def test_backfill_volume(self):
        d = json.loads(json.dumps(self.d))
        d.update(pile_caps=[dict(name="C", formation_level=6.0, top=8.0, backfill=8.5, polygon=[[20, 20], [30, 20], [30, 30], [20, 30]])], wall_line=[])
        o = self.S.make(self.S.Plan(d))[1]
        run = 3 / math.tan(math.radians(30))
        dig = 100 * 3 + 40 * run * 3 / 2 + math.pi * run ** 2
        self.assertAlmostEqual(o.vol, dig, delta=.02 * dig); self.assertAlmostEqual(o.concrete, 200, delta=4)
        self.assertAlmostEqual(o.fill, dig - 200 - 50, delta=.03 * dig)

    def test_struts_at_a_turning_corner(self):
        d = json.loads(json.dumps(self.d))
        base = next(o for o in self.S.make(self.S.Plan(d)) if o.key == "A")
        self.assertEqual(base.clash, [])
        # cap 3 m from two sides of the boundary, so a strutted wall turns through 90 degrees round its corner
        x0, y0, x1, y1 = self.S.Plan(d).b.bounds
        d["site_boundary"] = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
        d["pile_caps"] = [dict(d["pile_caps"][0], polygon=[[x0 + 3, y0 + 3], [x0 + 28, y0 + 3], [x0 + 28, y0 + 25], [x0 + 3, y0 + 25]])]
        for k in ("land", "wall_line", "sections"): d.pop(k, None)
        o = next(o for o in self.S.make(self.S.Plan(d)) if o.key == "A")
        ds = [t for t in o.struts if t["kind"] == "DS"]
        self.assertGreaterEqual(len(ds), 1); self.assertEqual(o.clash, [])
        self.assertGreater(len(o.struts), 4)
        for t in o.struts:
            self.assertLess(o.cast.distance(Point(t["members"][0][1])), .05)      # bears on concrete already cast
            for z in (r["zone"] for r in o.runs if "zone" in r): self.assertFalse(z.buffer(-.3).contains(Point(t["members"][0][1])))
        # square struts pushed into the corner are reported
        a, b = o.struts[-1]["members"][0][:2]
        o.struts.append(dict(id="X", members=[((a[0] - 2, a[1] - 2), (b[0] + 2, b[1] + 2), "MS")]))
        self.assertTrue(self.S.clashes(o))

    def corner(self):
        """Cap 3 m inside two or three sides of the boundary, so that the strutted wall turns corners round it."""
        d = json.loads(json.dumps(self.d))
        d["site_boundary"] = [[0, 0], [60, 0], [60, 50], [0, 50]]
        d["pile_caps"] = [dict(d["pile_caps"][0], polygon=[[20, 3], [38, 3], [38, 40], [20, 40]])]
        for k in ("wall_line", "sections"): d.pop(k, None)
        return d

    def test_wings_at_the_wall_ends(self):
        for o in self.opts.values():
            for w in o.walls:
                self.assertTrue(w["runs"][0]["type"][0] == "W" or o.remarks); self.assertTrue(w["runs"][-1]["type"][0] == "W" or o.remarks)
                for end, inside in ((0, .3), (-1, .3)):
                    x, y = w["line"].coords[end]
                    self.assertTrue(self.site.b.buffer(.05).contains(Point(x, y)) or o.key == "C")
                    near = o.level(x + np.array([-.2, .2, 0, 0]), y + np.array([0, 0, -.2, .2]))
                    self.assertGreater(near.min(), 9 - .75 if not o.remarks else 7)       # nothing much left to retain at the tip
                self.assertAlmostEqual(sum(r["length"] for r in w["runs"]), w["line"].length, delta=.01)

    def test_wall_to_wall_struts(self):
        d = self.corner()
        o = {o.key: o for o in self.S.make(self.S.Plan(d))}["D"]
        self.assertEqual(o.clash, [])
        box = [t for t in o.struts if "level" in t]
        self.assertTrue({"CS", "XS"} >= {t["kind"] for t in box}); self.assertTrue(any(t["kind"] == "CS" for t in box))
        for t in box:
            a, b, _ = t["members"][0]
            for p in (a, b): self.assertLess(min(w["line"].distance(Point(p)) for w in o.walls), .01)
            self.assertGreater(t["level"], 8.0)               # clear of the top of the cap
        xs = [t for t in box if t["kind"] == "XS"]
        if xs:
            r = [r for r in o.runs if r.get("brace") and r["type"] == "2"]
            self.assertEqual(len(xs), 1); self.assertAlmostEqual(xs[0]["L"], 20, delta=.1)      # 18 m cap and 1 m each side
            self.assertGreaterEqual(o.brace["shear"], 1.5); self.assertAlmostEqual(r[0]["length"], r[2]["length"], delta=.3)
            # the struts square on to the end wall carry all of it: sum of N x sin 45
            T = r[1]["T"]
            top = sum(t["N"] * math.sin(math.pi / 4) for t in box if t["kind"] == "CS") / 1.4
            self.assertAlmostEqual(top, T * r[1]["length"], delta=.12 * T * r[1]["length"])

    def test_cut_extent_of_each_level(self):
        d = json.loads(json.dumps(self.d))
        sq = lambda a, b: [[a, a], [b, a], [b, b], [a, b]]
        d.update(site_boundary=sq(0, 70), pile_caps=[dict(name="POD", formation_level=7.0, polygon=sq(20, 50)), dict(name="CAP", formation_level=5.0, top=8.0, backfill=8.5, polygon=sq(26, 44)), dict(name="PIT", formation_level=3.0, polygon=sq(32, 36))], wall_line=[])
        s = self.S.Plan(d)
        o = self.S.make(s)[1]
        run = lambda h: h / math.tan(math.radians(30))
        self.assertEqual([c["fl"] for c in o.cuts], [3.0, 5.0, 7.0])
        for c, half, up in zip(o.cuts, (2, 9, 15), (2, 2, 2)):
            area = (2 * half) ** 2 + 8 * half * run(up) + math.pi * run(up) ** 2
            if c["fl"] > 3: area -= prev
            self.assertAlmostEqual(c["area"].area, area, delta=.02 * area + 1)
            prev = area + (prev if c["fl"] > 3 else 0)
        self.assertAlmostEqual(sum(c["area"].area for c in o.cuts), o.crest.area, delta=.01 * o.crest.area)

    def test_bad_input(self):
        for k, v in (("groundwater_level", None), ("strut_level", None), ("ground_points", [[0, 0, 9], [1, 1, 8], [2, 0, 9]])):
            with self.assertRaises(ValueError): self.S.Plan(dict(self.d, **{k: v}))

    def test_slopes_are_flattened_to_the_target(self):
        low = dict(self.d, soil_cases=[dict(name="weak", strata=[dict(name="S", depth=0, gamma=19, phi=30, c=2)])])
        rows = self.S.slopes(self.S.Plan(low))
        self.assertTrue(any(r[1] < 30 for r in rows))
        self.assertTrue(all(r[1] <= 30 and r[2] >= 1.4 for r in rows))

    def test_ground_has_no_step_behind_the_wall_ends(self):
        for k in "AD":
            o = self.opts[k]
            near = [w["line"].buffer(.6) for w in o.walls]
            x0, y0, x1, y1 = o.crest.bounds
            for x in np.arange(x0 - 1, x1 + 1, .7):
                z = [(y, o.level(x, y)[0]) for y in np.arange(y0 - 1, y1 + 1, .2)]
                for (a, p), (b, q) in zip(z, z[1:]):
                    if abs(p - q) > .3: self.assertTrue(any(n.distance(Point(x, (a + b) / 2)) < .2 for n in near), (k, x, a, p, q))

    def test_monitoring_points(self):
        for k, o in self.opts.items():
            pts = self.S.monitor(self.site, o)
            self.assertEqual(len({p[1] for p in pts}), len(pts))
            self.assertEqual(any(p[0] in ("IN", "WT") for p in pts), bool(o.walls))
            for c, n, x, y in pts:
                if c in ("GS", "SP"): self.assertFalse(o.crest.contains(Point(x, y)), (k, n))

    def test_other_soil_case_is_never_shallower_at_the_side_walls(self):
        for r in self.opts["D"].runs:
            if r["governs"] == "friction along the side walls": self.assertLessEqual(r["toe_alt"][0][1], r["toe"])

    def test_sheets(self):
        import ezdxf, pymupdf, els_stage_draw
        with tempfile.TemporaryDirectory() as t:
            opts, files, pdf = els_stage_draw.build(self.site, t, [dict(page=1, find="SLOPE STABILITY", severity="Query", text="Check the soil values.")])
            import openpyxl
            wb = openpyxl.load_workbook(os.path.join(t, [x for x in os.listdir(t) if x.endswith(".xlsx")][0]))
            self.assertEqual(wb.sheetnames, ["Options", "Option A", "Option B", "Option C", "Option D", "Review comments"])
            self.assertEqual(wb["Review comments"].cell(3, 4).value, "Check the soil values.")
            with pymupdf.open(os.path.join(t, [x for x in os.listdir(t) if x.endswith("markup.pdf")][0])) as m: self.assertTrue(list(m[0].annots()))
            n = 0
            for f in files:
                q = ezdxf.readfile(f)
                self.assertFalse(q.audit().has_errors); n += len(q.layouts) - 1
                for l in q.layouts:
                    for e in l.query("TEXT"): self.assertLess(len(e.dxf.text), 240)      # longer text breaks the DWG converter
            p = pymupdf.open(pdf)
            self.assertEqual((len(files), len(p), n), (5, 28, 28))
            text = "".join(g.get_text() for g in p)
            for w in ("TOE LEVEL", "CREST POINTS", "OPEN CUT EXTENT OF EACH PILE CAP LEVEL", "SECTION A", "STAGE 3: BACKFILL", "TRIGGER LEVELS", "MONITORING PLAN"): self.assertIn(w, text)


class Scenarios(unittest.TestCase):
    """GEO Publication No. 1/2023 limit states against hand calculations."""
    def clay(self, **kw):
        d = dict(site_boundary=[[-60, -60], [60, -60], [60, 60], [-60, 60]], pile_caps=[dict(name="C", polygon=[[-5, -10], [5, -10], [5, 10], [-5, 10]])],
                 ground_level=0, formation_level=-4, groundwater_high=-30, surcharge=0, strata=[dict(name="CLAY", top=0, gamma=18, phi=25, su=40)])
        d.update(kw)
        return c.Site(d)

    def test_design_water(self):
        self.assertEqual(c.dgwl(3, 0, 6, 1.5), 4.5)                 # observed above formation: add the rise
        self.assertEqual(c.dgwl(-5, 0, 6, 1), 2)                    # observed below formation: a third of the depth

    def test_settlement_triggers(self):                             # worked figures in 9.2.2.3
        self.assertEqual(sc.triggers(10)[2:], [20, 30, 50]); self.assertEqual(sc.triggers(25)[2:], [20, 60, 100]); self.assertEqual(sc.triggers(5), [10, 15, 20, 25, 30])

    def test_toe_fos_matches_embedment(self):
        s = site()
        for strut in (None, 2.0):
            d = c._embed(s, 5, -1, 20, strut)
            toe = -1 - d * (1.2 if strut is None else 1)
            self.assertAlmostEqual(c.toe_fos(s, 5, -1, toe, 20, strut), 1.5, delta=.06)

    def test_short_term_toe(self):
        # propped at -1, dug to -4, clay su 20 to -7 over sand phi' 35, dry, unit weight 18 throughout
        s = self.clay(strata=[dict(name="CLAY", top=0, gamma=18, phi=25, su=20), dict(name="SAND", top=-7, gamma=18, phi=35)]); s.gwl = -60
        d = c._embed(s, 0, -4, 0, -1.0, True)
        ka = math.tan(math.radians(27.5)) ** 2
        back = lambda z: max(18 * z - 40, 0) if z < 7 else ka * 18 * z
        front = lambda z: 0 if z < 4 else (18 * (z - 4) + 40) / 2 if z < 7 else 18 * (z - 4) / ka / 1.5
        f = lambda d: sum((back(z) - front(z)) * (z - 1) * .001 for z in (1 + .001 * i for i in range(int((3 + d) * 1000))))
        self.assertGreater(d, 3); self.assertLess(f(d), 5); self.assertGreater(f(d - .25), 0)
        weak = self.clay(strata=[dict(name="CLAY", top=0, gamma=18, phi=25, su=8)])
        w = c.wall_design(weak, weak.cap, 0, 0)
        self.assertFalse(w["ok"]); self.assertTrue(any("Short-term toe" in n[1] for n in w["notes"]))

    def test_base_heave(self):
        s = self.clay()
        # H/B 0.4: Terzaghi, 40 x 5.7 / (4 x 18 - 40 x 4 / 7)
        f, name, _ = c.base_heave(s, 0, -4, 0, 10, 20)
        self.assertEqual(name, "Terzaghi"); self.assertAlmostEqual(f, 228 / (72 - 160 / 7), delta=.01)
        # H/B 2, B/L 0.5: Nc = 5.14 x 1.4 x 1.1 = 7.92, Fig 7.7 reads about 7.8
        f, name, _ = c.base_heave(s, 0, -8, 10, 4, 8)
        self.assertEqual(name, "Bjerrum & Eide"); self.assertAlmostEqual(f, 40 * 7.916 / 154, delta=.01)
        self.assertIsNone(c.base_heave(site(), 5, -.5, 20, 10, 20))

    def test_uplift(self):
        # dig -4; clay -2 to -7 over sand; water -1: 3 x 17 / (9.81 x 6)
        st = [dict(name="FILL", top=0, gamma=19, phi=32), dict(name="CLAY", top=-2, gamma=17, phi=24, su=30), dict(name="SAND", top=-7, gamma=19, phi=34)]
        s = self.clay(strata=st, groundwater_high=-2)
        f, name, base = c.uplift(s, -4)
        self.assertAlmostEqual(f, 51 / (9.81 * 6), delta=.001); self.assertEqual((name, base), ("CLAY", -7))
        w = c.wall_design(s, s.cap, 0, 0)
        self.assertFalse(w["ok"])
        s = self.clay(strata=st, groundwater_high=-2, parameters=dict(pressure_relief=True))
        self.assertFalse(any(n[0] == "Major" and "Uplift" in n[1] for n in c.wall_design(s, s.cap, 0, 0)["notes"]))

    def test_support_loads(self):
        s = site(groundwater_high=-30, strata=[dict(name="S", top=5, gamma=19, phi=35)]); s.gwl = -60
        ka = math.tan(math.radians(27.5)) ** 2
        T, kind = c.apparent(s, 5, -5, 0, [4, 1, -2])               # 0.65 Ka g H over 2.5, 3 and 3 m
        for a, b in zip(T, (2.5, 3, 3)): self.assertAlmostEqual(a, .65 * ka * 190 * b, delta=1)
        self.assertEqual(kind, "sand")
        s = site(formation_level=1.5, parameters=dict(strut_layers=1))
        w = c.wall_design(s, s.cap, 5, 20)
        self.assertAlmostEqual(w["supports"][0]["T"], 1.25 * max(q["T"][0] for q in w["stages"] if q["T"]), delta=.6)

    def test_overall_stability(self):
        # undrained, uniform su: every circle by exact moments, 60 x 60 centres, against the coarse search
        s = self.clay()
        H, D, su, g = 6, 3, 40, 18
        best = 99
        for i in range(60):
            for j in range(60):
                xc, yc = -9 + i * .3, .2 + j * .4
                for R in (math.hypot(xc, yc + H + D) + k for k in (0, .45, 1.5, 3)):
                    if R <= yc + H: continue
                    xr, xl = xc + math.sqrt(R * R - yc * yc), xc - math.sqrt(R * R - (yc + H) ** 2)
                    if xr <= .2 or xl >= -.2: continue
                    arc = math.pi - math.asin(min((yc) / R, 1)) - math.asin(min((yc + H) / R, 1))
                    m = g * H * (((xr - xc) ** 2) - xc ** 2) / 2      # the block above the dig level drives; the rest balances about the centre
                    # less the soil above the dig level that lies outside the circle
                    lost = sum(g * max((yc - math.sqrt(max(R * R - (x - xc) ** 2, 0))) + H, 0) * (x - xc) * .05 for x in (.025 + .05 * k for k in range(int(xr / .05))))
                    m -= lost
                    if m > 0: best = min(best, su * arc * R * R / m)
        self.assertAlmostEqual(c.overall(s, 0, -H, -H - D, 0, True), best, delta=.06 * best)
        rock = self.clay(rockhead_level=-9)
        self.assertIsNone(c.overall(rock, 0, -6, -10, 0))

    def test_table(self):
        s = site()
        for o in c.options(s)["options"]:
            rows = sc.simple(s, o)
            self.assertTrue(all(len(r) == 7 for r in rows)); self.assertEqual(sum(r[-1] == "NOT MET" for r in rows), 0)
            ref = {r[0] for r in rows}
            self.assertTrue({"G1", "G2", "G3", "G4", "S2", "S3"} <= ref)
            self.assertTrue({"U1", "U5", "U6", "U7", "U8", "S1"} <= ref if "wall" in o else {"U1a", "U6"} <= ref)


class Output(unittest.TestCase):
    def test_files(self):
        import ezdxf, pymupdf
        s = site(site_boundary=[[835107, 819504], [835129, 819504], [835129, 819520], [835107, 819520]])
        with tempfile.TemporaryDirectory() as t:
            r, files, clean, marked, comm, miss = els.build(s, t)
            self.assertEqual(miss, []); self.assertEqual(len(files), 4)
            n = 0
            for f in files:
                d = ezdxf.readfile(f)
                self.assertFalse(d.audit().has_errors)
                n += len(d.layouts) - 1
            a, b = pymupdf.open(clean), pymupdf.open(marked)
            self.assertEqual(len(a), n); self.assertEqual(round(a[0].rect.width * 25.4 / 72), 841)
            self.assertTrue(a[0].search_for("COMPARISON OF OPTIONS"))
            marks = [x for p in b for x in p.annots() if x.info["content"].startswith("R") and "[" in x.info["content"]]
            self.assertEqual(len(marks), len(comm))


if __name__ == "__main__":
    unittest.main()
