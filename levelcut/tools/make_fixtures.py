"""Makes LevelCut.Tests/fixtures/shapes.dxf with an independent library (ezdxf), so the reader is not tested against itself."""
import math, pathlib, ezdxf
from ezdxf.math import Matrix44
doc = ezdxf.new("R2018"); doc.header["$INSUNITS"] = 4  # mm
m = doc.modelspace()
def L(n, **k):
    if n not in doc.layers: doc.layers.add(n, **k)
    return {"layer": n}
K = 1000.0
# D-shaped hatch, 10 m chord on x = 0, clockwise and counter-clockwise arc edges
for i, ccw in enumerate((True, False)):
    h = m.add_hatch(color=1, dxfattribs={**L("ARC-HATCH"), "elevation": (0, 0, (3 + i) * K)})
    p = h.paths.add_edge_path()
    y0 = i * 40 * K
    if ccw:
        p.add_line((0, y0 + 5 * K), (0, y0 - 5 * K)); p.add_arc((0, y0), 5 * K, -90, 90, ccw=True)
    else:
        p.add_line((0, y0 - 5 * K), (0, y0 + 5 * K)); p.add_arc((0, y0), 5 * K, -90, 90, ccw=False)
# hatch with a hole
h = m.add_hatch(color=2, dxfattribs={**L("HOLE-HATCH"), "elevation": (0, 0, 7 * K)})
h.paths.add_polyline_path([(100 * K, 0), (120 * K, 0), (120 * K, 20 * K), (100 * K, 20 * K)], is_closed=True, flags=1)
h.paths.add_polyline_path([(105 * K, 5 * K), (115 * K, 5 * K), (115 * K, 15 * K), (105 * K, 15 * K)], is_closed=True, flags=16)
# half circle by bulge, drawn at z = 2 m
m.add_lwpolyline([(200 * K, 0, 1), (200 * K, 10 * K, 0)], format="xyb", close=True, dxfattribs={**L("BULGE"), "elevation": 2 * K})
# nested, scaled, rotated blocks with a sloping line inside
a = doc.blocks.new("INNER"); a.add_line((0, 0, 0), (10 * K, 0, 1 * K))
b = doc.blocks.new("OUTER"); b.add_blockref("INNER", (5 * K, 0, 0), dxfattribs={"rotation": 90})
m.add_blockref("OUTER", (300 * K, 0, 4 * K), dxfattribs={**L("BLOCK-LAYER"), "xscale": 2, "yscale": 2, "zscale": 2})
# mirrored by its normal (0, 0, -1): x flips
m.add_lwpolyline([(-400 * K, 0), (-410 * K, 0), (-410 * K, 10 * K), (-400 * K, 10 * K)], close=True, dxfattribs={**L("MIRROR"), "elevation": -5 * K, "extrusion": (0, 0, -1)})
# 3D face, plane z = x - 500 m + 10
m.add_3dface([(500 * K, 0, 10 * K), (510 * K, 0, 20 * K), (510 * K, 10 * K, 20 * K), (500 * K, 10 * K, 10 * K)], dxfattribs=L("FACE"))
# mm level text, an extruded wall, a 2D SOLID, and text aligned in the middle
sq = lambda x, y, s: [(x, y), (x + s, y), (x + s, y + s), (x, y + s)]
m.add_lwpolyline(sq(600 * K, 0, 10 * K), close=True, dxfattribs=L("AREA"))
m.add_text("+3500", height=300, dxfattribs=L("TXT")).set_placement((605 * K, 5 * K), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
m.add_lwpolyline(sq(620 * K, 0, 10 * K), close=True, dxfattribs=L("AREA"))
m.add_mtext("{\\fArial|b0;FFL}\\P+4.250\\PSSL +4.200", dxfattribs={**L("TXT"), "char_height": 300, "attachment_point": 5}).set_location((625 * K, 5 * K))
m.add_lwpolyline(sq(640 * K, 0, 10 * K), close=True, dxfattribs=L("AREA"))
m.add_text("+1.00", height=300, dxfattribs=L("TXT")).set_placement((642 * K, 5 * K)); m.add_text("+2.00", height=300, dxfattribs=L("TXT")).set_placement((646 * K, 5 * K))
m.add_line((700 * K, 0, 1 * K), (700 * K, 10 * K, 1 * K), dxfattribs={**L("X-WALL"), "thickness": 3 * K})
m.add_solid([(720 * K, 0, 6 * K), (730 * K, 0, 6 * K), (720 * K, 10 * K, 6 * K), (730 * K, 10 * K, 6 * K)], dxfattribs=L("SOLID2D"))
m.add_circle((750 * K, 5 * K), 5 * K, dxfattribs=L("PLAIN"))
m.add_ellipse((780 * K, 5 * K, 9 * K), (10 * K, 0), 0.5, dxfattribs=L("ELL"))
m.add_linear_dim(base=(600 * K, -5 * K), p1=(600 * K, 0), p2=(610 * K, 0), dxfattribs=L("DIM")).render()
L("OFF-LAYER"); doc.layers.get("OFF-LAYER").off(); m.add_line((600 * K, 3 * K, 50 * K), (650 * K, 3 * K, 50 * K), dxfattribs={"layer": "OFF-LAYER"})
m.add_text("平台 標高 +8.80", height=300, dxfattribs=L("TXT")).set_placement((805 * K, 5 * K), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
m.add_lwpolyline(sq(800 * K, 0, 10 * K), close=True, dxfattribs=L("平台"))
out = pathlib.Path(__file__).parent.parent / "LevelCut.Tests" / "fixtures"
doc.saveas(out / "shapes.dxf")
doc.saveas(out / "shapes-binary.dxf", fmt="bin")
