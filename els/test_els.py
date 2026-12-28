"""Checks of the hand methods against closed forms and of the option rules. Run: python3 test_els.py"""
import copy
import json
import math
import os
import tempfile
import unittest

import els
import els_calc as c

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
        self.assertEqual(o["A"]["wall"]["kind"], "pipe")      # no sheet pile carries it
        self.assertTrue(any("short-term" in n[1] for n in o["A"]["notes"]))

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
