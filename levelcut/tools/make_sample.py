"""Makes LevelCut/web/sample.dxf: an invented hillside site that shows every way a level is recognised.
   pip install ezdxf contourpy numpy;  python tools/make_sample.py"""
import math, pathlib
import numpy as np, contourpy, ezdxf

doc = ezdxf.new("R2010", setup=False)
doc.header["$INSUNITS"] = 6
msp = doc.modelspace()
E0, N0 = 835200.0, 818400.0
for name, color in [("TOPO-CONTOUR", 33), ("TOPO-CONTOUR-TEXT", 33), ("TOPO-SPOT", 3), ("PLATFORM", 5), ("PLATFORM-HATCH", 151), ("LEVEL-TEXT", 2),
                    ("S-SLAB_+21.50", 6), ("SITE-BOUNDARY", 1), ("RETAINING-WALL", 30), ("ROAD-CENTRELINE", 4), ("A-GRID", 8)]:
    doc.layers.add(name, color=color)

def f(x, y):
    return 6 + 0.17 * y + 3.2 * np.sin(x / 26.0) * np.cos(y / 34.0) + 5.5 * np.exp(-((x - 118) ** 2 + (y - 78) ** 2) / 700.0)

xs, ys = np.linspace(0, 160, 161), np.linspace(0, 110, 111)
X, Y = np.meshgrid(xs, ys)
gen = contourpy.contour_generator(X, Y, f(X, Y))
P = lambda x, y: (round(E0 + x, 3), round(N0 + y, 3))

for lv in range(4, 34):
    for line in gen.lines(float(lv)):
        if len(line) < 6: continue
        pts = [tuple(p) for p in line[::2]] + ([tuple(line[-1])] if len(line) % 2 == 0 else [])
        closed = math.dist(pts[0], pts[-1]) < 1e-6
        if lv % 2 == 0:                    # even contours: real heights
            msp.add_lwpolyline([P(*p) for p in pts], close=closed, dxfattribs={"layer": "TOPO-CONTOUR", "elevation": lv})
        elif len(pts) > 24 and not closed: # odd contours: drawn flat, broken for a written label
            m = len(pts) // 2
            (ax, ay), (bx, by) = pts[m - 1], pts[m + 1]
            ang = math.degrees(math.atan2(by - ay, bx - ax))
            if ang > 90: ang -= 180
            if ang < -90: ang += 180
            msp.add_lwpolyline([P(*p) for p in pts[:m]], dxfattribs={"layer": "TOPO-CONTOUR"})
            msp.add_lwpolyline([P(*p) for p in pts[m + 1:]], dxfattribs={"layer": "TOPO-CONTOUR"})
            t = msp.add_text(str(lv), height=1.1, dxfattribs={"layer": "TOPO-CONTOUR-TEXT", "rotation": ang})
            t.set_placement(P((ax + bx) / 2, (ay + by) / 2), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        else:
            msp.add_lwpolyline([P(*p) for p in pts], close=closed, dxfattribs={"layer": "TOPO-CONTOUR", "elevation": lv})

# spot levels: a block with an attribute
b = doc.blocks.new("SPOT")
b.add_line((-.5, 0), (.5, 0)); b.add_line((0, -.5), (0, .5))
b.add_attdef("LEVEL", (0.7, 0.3), height=0.9)
for x, y in [(12, 20), (30, 62), (52, 40), (74, 92), (98, 30), (118, 78), (141, 52), (150, 96), (20, 100), (128, 12)]:
    r = msp.add_blockref("SPOT", P(x, y), dxfattribs={"layer": "TOPO-SPOT"})
    r.add_auto_attribs({"LEVEL": f"{float(f(x, y)):.2f}"})

def area(pts, text, hatch=None, layer="PLATFORM"):
    q = [P(*p) for p in pts]
    msp.add_lwpolyline(q, close=True, dxfattribs={"layer": layer})
    if hatch:
        h = msp.add_hatch(color=256, dxfattribs={"layer": "PLATFORM-HATCH"})
        if hatch != "SOLID": h.set_pattern_fill(hatch, scale=0.4)
        h.paths.add_polyline_path(q, is_closed=True)
    if text:
        cx, cy = np.mean([p[0] for p in pts]), np.mean([p[1] for p in pts])
        msp.add_text(text, height=1.3, dxfattribs={"layer": "LEVEL-TEXT"}).set_placement(P(cx, cy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)

area([(34, 24), (66, 24), (66, 44), (34, 44)], "+14.50 mPD", "SOLID")
area([(66, 24), (92, 24), (92, 48), (66, 48)], "FFL +16.20", "ANSI31")
area([(40, 50), (84, 50), (84, 70), (40, 70)], None, None, "S-SLAB_+21.50")
area([(100, 14), (132, 14), (132, 34), (100, 34)], None)          # no level: for the user to set
msp.add_lwpolyline([P(34, 47), P(66, 47), P(66, 49.2), P(92, 49.2)], dxfattribs={"layer": "RETAINING-WALL"})
msp.add_lwpolyline([P(6, 8), P(152, 8), P(154, 104), P(8, 104)], close=True, dxfattribs={"layer": "SITE-BOUNDARY"})
road = [(x, 9 + 3 * math.sin(x / 40)) for x in range(0, 161, 8)]
msp.add_polyline3d([(*P(x, y), round(float(f(x, y)) + .2, 3)) for x, y in road], dxfattribs={"layer": "ROAD-CENTRELINE"})
for i, x in enumerate((34, 50, 66, 82)):
    msp.add_line(P(x, 18), P(x, 76), dxfattribs={"layer": "A-GRID"})
    msp.add_circle(P(x, 78), 2, dxfattribs={"layer": "A-GRID"})
    msp.add_text(str(i + 1), height=1.6, dxfattribs={"layer": "A-GRID"}).set_placement(P(x, 78), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)

out = pathlib.Path(__file__).parent.parent / "LevelCut" / "web" / "sample.dxf"
doc.saveas(out)
print(out, out.stat().st_size)
