"""Geometry for every block in the AutoCAD Library (ACL).

This file is the single source of truth. ``build_library.py`` turns these
definitions into DXF block files and into AutoLISP ``entmake`` code, so the
drawings and the AutoLISP tools always carry the same geometry.

Conventions
-----------
* Units are millimetres.
* Annotation symbols (section marker, north arrows) are drawn at their
  *printed* size. Insert them at the drawing scale, e.g. x100 for 1:100.
* Furniture (chair) is drawn at real size.
* All block geometry sits on layer 0 with ByLayer colour, so a block takes
  the colour and linetype of the layer it is inserted on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

Point = tuple[float, float]


# --------------------------------------------------------------------------
# Primitives
# --------------------------------------------------------------------------
@dataclass
class Line:
    p1: Point
    p2: Point


@dataclass
class Circle:
    c: Point
    r: float


@dataclass
class Arc:
    """Counter-clockwise arc from ``a0`` to ``a1`` (degrees)."""

    c: Point
    r: float
    a0: float
    a1: float


@dataclass
class Poly:
    """Light-weight polyline. ``bulges`` (optional) has one value per vertex."""

    pts: list[Point]
    closed: bool = False
    bulges: list[float] | None = None


@dataclass
class Solid:
    """Filled triangle or quadrilateral, points given in polygon order."""

    pts: list[Point]


@dataclass
class Text:
    p: Point  # middle-centre alignment point
    h: float
    s: str
    rot: float = 0.0  # degrees


@dataclass
class AttDef:
    tag: str
    prompt: str
    default: str
    p: Point  # middle-centre alignment point
    h: float


@dataclass
class Insert:
    name: str
    p: Point
    rot: float = 0.0  # degrees
    sx: float = 1.0
    sy: float = 1.0


@dataclass
class Block:
    name: str
    description: str
    family: str
    entities: list = field(default_factory=list)

    @property
    def has_attributes(self) -> bool:
        return any(isinstance(e, AttDef) for e in self.entities)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def polar(r: float, deg: float, c: Point = (0.0, 0.0)) -> Point:
    a = math.radians(deg)
    return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))


def readable_angle(deg: float) -> float:
    """Text angle for a symbol rotated by ``deg``: flip by 180 when the text
    would otherwise read upside down, as drawing standards ask."""
    a = deg % 360.0
    return a + 180.0 if 90.0 + 1e-6 < a <= 270.0 + 1e-6 else a


def mirror_y(entities: list) -> list:
    """Mirror geometry about the X axis. Text keeps reading the right way."""
    out = []
    for e in entities:
        if isinstance(e, Line):
            out.append(Line((e.p1[0], -e.p1[1]), (e.p2[0], -e.p2[1])))
        elif isinstance(e, Circle):
            out.append(Circle((e.c[0], -e.c[1]), e.r))
        elif isinstance(e, Arc):
            out.append(Arc((e.c[0], -e.c[1]), e.r, -e.a1, -e.a0))
        elif isinstance(e, Poly):
            b = [-v for v in e.bulges] if e.bulges else None
            out.append(Poly([(x, -y) for x, y in e.pts], e.closed, b))
        elif isinstance(e, Solid):
            out.append(Solid([(x, -y) for x, y in e.pts]))
        else:  # Text / AttDef / Insert: keep as they are (readable text)
            out.append(e)
    return out


# --------------------------------------------------------------------------
# 1. Section marker (剖面索號)
# --------------------------------------------------------------------------
SEC_R = 6.0  # circle radius, printed mm
SEC_TRI = 1.7 * SEC_R  # half base / height of the view-direction triangle
SEC_NUM_Y = 2.7  # attribute offsets from the circle centre
SEC_NUM_H = 3.0
SEC_SHEET_H = 2.5
SEC_TAIL_H = 1.4 * SEC_R
SEC_TAIL_W = 0.7 * SEC_R


def _triangle_fill(r: float, t: float, segs: int = 12) -> list[Solid]:
    """Fill between a circle (radius r) and the triangle (0,t),(+-t,0).

    The triangle edges lie outside the circle, so the fill is a band of thin
    quads that leaves the circle (and its text) clear.
    """

    def edge(theta: float) -> float:
        c, s = math.cos(theta), math.sin(theta)
        return t / (c + s) if theta <= math.pi / 2 else t / (s - c)

    solids = []
    n = 2 * segs
    for i in range(n):
        a0 = math.pi * i / n
        a1 = math.pi * (i + 1) / n
        p = [
            (r * math.cos(a0), r * math.sin(a0)),
            (edge(a0) * math.cos(a0), edge(a0) * math.sin(a0)),
            (edge(a1) * math.cos(a1), edge(a1) * math.sin(a1)),
            (r * math.cos(a1), r * math.sin(a1)),
        ]
        solids.append(Solid(p))
    return solids


def section_head(up: bool = True) -> Block:
    ents: list = [
        Circle((0, 0), SEC_R),
        Poly([(-SEC_TRI, 0), (0, SEC_TRI), (SEC_TRI, 0)], closed=True),
        *_triangle_fill(SEC_R, SEC_TRI),
    ]
    if not up:
        ents = mirror_y(ents)
    ents += [
        AttDef("SECNO", "Section number", "1", (0, SEC_NUM_Y), SEC_NUM_H),
        AttDef("SHEET", "Sheet number", "S701", (0, -SEC_NUM_Y), SEC_SHEET_H),
    ]
    side = "U" if up else "D"
    return Block(
        f"ACL_SECMARK_HEAD_{side}",
        "Section marker head: circle with section no. and sheet no., "
        f"view triangle {'above' if up else 'below'} the cut line. "
        "Base point = circle centre, cut line runs along +X.",
        "section-marker",
        ents,
    )


def section_tail(up: bool = True) -> Block:
    ents: list = [
        Solid([(0, 0), (0, SEC_TAIL_H), (-SEC_TAIL_W, 0)]),
        Line((-SEC_TAIL_W, 0), (0, 0)),
    ]
    if not up:
        ents = mirror_y(ents)
    side = "U" if up else "D"
    return Block(
        f"ACL_SECMARK_TAIL_{side}",
        "Section marker tail flag at the far end of the cut line. "
        "Base point = end of cut line, line arrives from -X.",
        "section-marker",
        ents,
    )


# --------------------------------------------------------------------------
# 2. Table and chair set (桌椅組)
# --------------------------------------------------------------------------
CHAIR_W = 450.0
CHAIR_D = 450.0
CHAIR_PITCH = 600.0  # minimum width per seat along a table edge
CHAIR_GAP = 50.0  # gap from table edge to chair front


def _rounded_rect(x0: float, y0: float, x1: float, y1: float, r: float) -> Poly:
    b = math.tan(math.radians(90) / 4)  # bulge of a 90 deg arc
    pts = [
        (x0 + r, y0), (x1 - r, y0),
        (x1, y0 + r), (x1, y1 - r),
        (x1 - r, y1), (x0 + r, y1),
        (x0, y1 - r), (x0, y0 + r),
    ]
    bulges = [0, b, 0, b, 0, b, 0, b]
    return Poly(pts, True, bulges)


def chair() -> Block:
    """Chair facing +Y. Base point = middle of the seat front edge."""
    w, d = CHAIR_W, CHAIR_D
    ents = [
        _rounded_rect(-w / 2 + 45, -d + 60, w / 2 - 45, 0, 40),  # seat
        _rounded_rect(-w / 2, -d, w / 2, -d + 70, 30),  # backrest
        _rounded_rect(-w / 2, -d + 70, -w / 2 + 40, -120, 15),  # left arm
        _rounded_rect(w / 2 - 40, -d + 70, w / 2, -120, 15),  # right arm
    ]
    return Block(
        "ACL_CHAIR",
        "Chair 450x450, real size. Faces +Y; base point = middle of seat front.",
        "table-chair",
        ents,
    )


def seat_positions(length: float, width: float) -> list[tuple[Point, float]]:
    """Chair positions (base point, rotation deg) around a table centred on 0,0.

    The rule the AutoLISP command TCHAIRS uses as well:
    long sides get floor(L / 600) chairs each, ends get floor(W / 600), and
    every side gets at least one chair.
    """
    n_side = max(1, int(length // CHAIR_PITCH))
    n_end = max(1, int(width // CHAIR_PITCH))
    out: list[tuple[Point, float]] = []
    for i in range(n_side):
        x = -length / 2 + length / n_side * (i + 0.5)
        out.append(((x, -width / 2 - CHAIR_GAP), 0.0))  # bottom, faces up
        out.append(((x, width / 2 + CHAIR_GAP), 180.0))  # top, faces down
    for j in range(n_end):
        y = -width / 2 + width / n_end * (j + 0.5)
        out.append(((-length / 2 - CHAIR_GAP, y), 270.0))  # left end
        out.append(((length / 2 + CHAIR_GAP, y), 90.0))  # right end
    return out


def table_set(length: float, width: float) -> Block:
    ents: list = [
        Poly(
            [(-length / 2, -width / 2), (length / 2, -width / 2),
             (length / 2, width / 2), (-length / 2, width / 2)],
            closed=True,
        )
    ]
    ents += [Insert("ACL_CHAIR", p, rot) for p, rot in seat_positions(length, width)]
    n = len(ents) - 1
    return Block(
        f"ACL_TCHAIR_{int(length)}x{int(width)}",
        f"Table {int(length)}x{int(width)} with {n} chairs. Base point = table centre.",
        "table-chair",
        ents,
    )


# Ready-made sizes. TCHAIRS makes any other size on demand.
TABLE_SIZES = [(800, 800), (1200, 800), (1800, 900), (2400, 1000), (3000, 1200)]


# --------------------------------------------------------------------------
# 3. North arrows (指北針), 9 styles
# --------------------------------------------------------------------------
NR = 10.0  # outer radius, printed mm


def _n(y: float, h: float = 0.32 * NR) -> Text:
    return Text((0, y), h, "N")


def _kite_point(tip: Point, side_a: Point, side_b: Point) -> list:
    """One point of a compass star: left half filled, right half outlined."""
    return [
        Solid([(0, 0), tip, side_a]),
        Poly([(0, 0), tip, side_b], closed=True),
    ]


def north_01() -> list:
    """Compass rose, 8 points, ring and N."""
    ents: list = [Circle((0, 0), 0.72 * NR), Circle((0, 0), 0.62 * NR)]
    for k in range(8):
        a = 90 + 45 * k
        length = 0.95 * NR if k % 2 == 0 else 0.55 * NR
        w = 0.14 * NR
        ents += _kite_point(polar(length, a), polar(w, a + 45), polar(w, a - 45))
    ents.append(_n(1.25 * NR))
    return ents


def north_02() -> list:
    """Slim 4-point star with N."""
    ents: list = []
    for k in range(4):
        a = 90 + 90 * k
        length = 1.0 * NR if k == 0 else 0.7 * NR
        w = 0.1 * NR
        ents += _kite_point(polar(length, a), polar(w, a + 45), polar(w, a - 45))
    ents.append(Circle((0, 0), 0.35 * NR))
    ents.append(_n(1.3 * NR))
    return ents


def north_03() -> list:
    """Circle with solid triangle on top, N inside."""
    t = 0.85 * NR
    return [
        Circle((0, 0), NR),
        Solid([(-t, 0.2 * NR), (0, NR), (t, 0.2 * NR)]),
        _n(-0.35 * NR, 0.45 * NR),
    ]


def north_04() -> list:
    """Bold arrow inside a circle, N under the head."""
    hw, sw = 0.6 * NR, 0.22 * NR
    return [
        Circle((0, 0), NR),
        Solid([(-hw, 0.15 * NR), (0, 0.9 * NR), (hw, 0.15 * NR)]),
        Solid([(-sw, -0.85 * NR), (sw, -0.85 * NR), (sw, 0.15 * NR), (-sw, 0.15 * NR)]),
        Text((0.55 * NR, -0.45 * NR), 0.3 * NR, "N"),
    ]


def north_05() -> list:
    """Classic half-filled arrow in a circle."""
    tip, base, notch = (0, 0.95 * NR), 0.6 * NR, (0, -0.35 * NR)
    left, right = (-base, -0.8 * NR), (base, -0.8 * NR)
    return [
        Circle((0, 0), NR),
        Solid([tip, left, notch]),
        Poly([tip, right, notch], closed=True),
        _n(1.3 * NR),
    ]


def north_06() -> list:
    """Triangle outline with N inside."""
    return [
        Poly([(-0.9 * NR, -0.65 * NR), (0, NR), (0.9 * NR, -0.65 * NR)], closed=True),
        _n(-0.25 * NR, 0.5 * NR),
    ]


def north_07() -> list:
    """Double circle, needle and N on top."""
    return [
        Circle((0, 0), NR),
        Circle((0, 0), 0.85 * NR),
        Solid([(-0.18 * NR, 0), (0, 0.85 * NR), (0.18 * NR, 0)]),
        Poly([(-0.18 * NR, 0), (0, -0.85 * NR), (0.18 * NR, 0)], closed=True),
        _n(1.3 * NR),
    ]


def north_08() -> list:
    """Plain arrow, no circle, N above."""
    return [
        Line((0, -NR), (0, NR)),
        Solid([(-0.3 * NR, 0.35 * NR), (0, NR), (0.3 * NR, 0.35 * NR)]),
        Line((-0.35 * NR, -NR), (0.35 * NR, -NR)),
        _n(1.3 * NR),
    ]


def north_09() -> list:
    """Chevron in a circle with N."""
    return [
        Circle((0, 0), NR),
        Solid([(-0.65 * NR, -0.5 * NR), (0, 0.85 * NR), (0, 0.25 * NR)]),
        Solid([(0.65 * NR, -0.5 * NR), (0, 0.85 * NR), (0, 0.25 * NR)]),
        Text((0, -0.55 * NR), 0.32 * NR, "N"),
    ]


NORTH_STYLES = [
    north_01, north_02, north_03, north_04, north_05,
    north_06, north_07, north_08, north_09,
]


def north_arrow(style: int) -> Block:
    fn = NORTH_STYLES[style - 1]
    return Block(
        f"ACL_NORTH_{style:02d}",
        f"North arrow style {style}: {fn.__doc__.strip()} "
        "Base point = centre; north = +Y at rotation 0.",
        "north-arrow",
        fn(),
    )


# --------------------------------------------------------------------------
def all_blocks() -> list[Block]:
    """Every library block, in dependency order (nested blocks first)."""
    blocks = [
        section_head(True), section_head(False),
        section_tail(True), section_tail(False),
        chair(),
    ]
    blocks += [table_set(length, width) for length, width in TABLE_SIZES]
    blocks += [north_arrow(i) for i in range(1, 10)]
    return blocks
