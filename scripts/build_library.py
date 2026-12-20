"""Build the AutoCAD Library from scripts/acl_geometry.py.

Writes:
  blocks/<family>/<BLOCK>.dxf   one file per block (INSERT it, or drag it in
                                from DesignCenter / a tool palette)
  blocks/acl-catalogue.dxf      every block laid out with labels, at 1:100
  lisp/acl-library.lsp          the AutoLISP tools with the block geometry
                                built in (APPLOAD this one file)
  docs/previews/*.png           pictures of the blocks

Run:  python scripts/build_library.py          (add --no-previews to skip PNGs)
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acl_geometry as g  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DXF_VERSION = "R2013"  # opens in AutoCAD 2013 and later
MC = TextEntityAlignment.MIDDLE_CENTER

LAYERS = {
    # name: (ACI colour, description)
    "A-ANNO-SYMB": (7, "Annotation symbols: section markers, north arrows"),
    "A-ANNO-TEXT": (2, "Annotation text"),
    "A-FURN": (4, "Furniture"),
}


# --------------------------------------------------------------------------
# DXF writer
# --------------------------------------------------------------------------
def solid_dxf_order(pts: list) -> list:
    """Polygon order -> DXF SOLID vertex order (1, 2, 4, 3)."""
    if len(pts) == 3:
        return [pts[0], pts[1], pts[2], pts[2]]
    a, b, c, d = pts
    return [a, b, d, c]


def add_entities(layout, entities: list) -> None:
    attr = {"layer": "0"}
    for e in entities:
        if isinstance(e, g.Line):
            layout.add_line(e.p1, e.p2, dxfattribs=attr)
        elif isinstance(e, g.Circle):
            layout.add_circle(e.c, e.r, dxfattribs=attr)
        elif isinstance(e, g.Arc):
            layout.add_arc(e.c, e.r, e.a0, e.a1, dxfattribs=attr)
        elif isinstance(e, g.Poly):
            bulges = e.bulges or [0.0] * len(e.pts)
            pts = [(x, y, 0, 0, b) for (x, y), b in zip(e.pts, bulges)]
            layout.add_lwpolyline(pts, format="xyseb", close=e.closed, dxfattribs=attr)
        elif isinstance(e, g.Solid):
            layout.add_solid(solid_dxf_order(e.pts), dxfattribs=attr)
        elif isinstance(e, g.Text):
            t = layout.add_text(e.s, height=e.h, rotation=e.rot, dxfattribs=attr)
            t.set_placement(e.p, align=MC)
        elif isinstance(e, g.AttDef):
            a = layout.add_attdef(e.tag, e.p, e.default, height=e.h, dxfattribs=attr)
            a.dxf.prompt = e.prompt
            a.set_placement(e.p, align=MC)
        elif isinstance(e, g.Insert):
            layout.add_blockref(
                e.name, e.p,
                dxfattribs={**attr, "rotation": e.rot, "xscale": e.sx, "yscale": e.sy},
            )
        else:
            raise TypeError(f"unknown primitive {e!r}")


def new_doc():
    doc = ezdxf.new(DXF_VERSION, setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$INSUNITS"] = 4  # millimetres
    doc.header["$INSBASE"] = (0, 0, 0)
    for name, (color, desc) in LAYERS.items():
        doc.layers.add(name, color=color).description = desc
    return doc


def define_block(doc, block: g.Block, by_name: dict[str, g.Block]) -> None:
    if block.name in doc.blocks:
        return
    for e in block.entities:  # nested blocks first
        if isinstance(e, g.Insert):
            define_block(doc, by_name[e.name], by_name)
    add_entities(doc.blocks.new(block.name), block.entities)


def write_block_files(blocks: list[g.Block]) -> list[Path]:
    by_name = {b.name: b for b in blocks}
    written = []
    for b in blocks:
        doc = new_doc()
        for e in b.entities:
            if isinstance(e, g.Insert):
                define_block(doc, by_name[e.name], by_name)
        add_entities(doc.modelspace(), b.entities)
        out = ROOT / "blocks" / b.family / f"{b.name}.dxf"
        out.parent.mkdir(parents=True, exist_ok=True)
        doc.saveas(out)
        written.append(out)
    return written


def insert_section_mark(msp, p1, p2, up: bool, no: str, sheet: str, s: float) -> None:
    """Same result as the SECMARK command: head, cut line, tail."""
    side = "U" if up else "D"
    ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    deg = math.degrees(ang)
    head = msp.add_blockref(
        f"ACL_SECMARK_HEAD_{side}", p1,
        dxfattribs={"layer": "A-ANNO-SYMB", "rotation": deg, "xscale": s, "yscale": s},
    )
    head.add_auto_attribs({"SECNO": no, "SHEET": sheet})
    ta = g.readable_angle(deg)  # keep the text readable, as SECMARK does
    for att in head.attribs:
        dy = g.SEC_NUM_Y * s * (1 if att.dxf.tag == "SECNO" else -1)
        nx, ny = -math.sin(math.radians(ta)), math.cos(math.radians(ta))
        att.dxf.rotation = ta % 360
        att.set_placement((p1[0] + nx * dy, p1[1] + ny * dy), align=MC)
    a = (p1[0] + g.SEC_TRI * s * math.cos(ang), p1[1] + g.SEC_TRI * s * math.sin(ang))
    b = (p2[0] - g.SEC_TAIL_W * s * math.cos(ang), p2[1] - g.SEC_TAIL_W * s * math.sin(ang))
    msp.add_line(a, b, dxfattribs={"layer": "A-ANNO-SYMB"})
    msp.add_blockref(
        f"ACL_SECMARK_TAIL_{side}", p2,
        dxfattribs={"layer": "A-ANNO-SYMB", "rotation": deg, "xscale": s, "yscale": s},
    )


def label(msp, p, s: str, h: float = 250) -> None:
    t = msp.add_text(s, height=h, dxfattribs={"layer": "A-ANNO-TEXT"})
    t.set_placement(p, align=MC)


def write_catalogue(blocks: list[g.Block]) -> ezdxf.document.Drawing:
    by_name = {b.name: b for b in blocks}
    doc = new_doc()
    for b in blocks:
        define_block(doc, b, by_name)
    msp = doc.modelspace()
    s = 100.0  # catalogue is laid out at 1:100

    label(msp, (9000, 12500), "AutoCAD Library (ACL): block catalogue, 1:100, mm", 500)

    label(msp, (9000, 10600), "Section markers  (SECMARK)", 350)
    insert_section_mark(msp, (0, 9000), (5000, 9000), True, "1", "S701", s)
    insert_section_mark(msp, (7000, 9000), (12000, 9000), False, "2", "S701", s)
    insert_section_mark(msp, (18500, 10000), (14500, 8000), True, "3", "S702", s)
    label(msp, (2500, 7600), "ACL_SECMARK_HEAD_U / TAIL_U")
    label(msp, (9500, 7600), "ACL_SECMARK_HEAD_D / TAIL_D")
    label(msp, (16500, 7600), "any angle, text stays readable")

    label(msp, (9000, 6000), "Table and chair sets  (TCHAIRS, TCSIZE)", 350)
    label(msp, (9000, 1500), "blocks ACL_TCHAIR_<length>x<width>, chairs ACL_CHAIR", 200)
    x = 0.0
    for length, width in g.TABLE_SIZES:
        name = f"ACL_TCHAIR_{length}x{width}"
        x += length / 2 + 700
        msp.add_blockref(name, (x, 3800), dxfattribs={"layer": "A-FURN"})
        label(msp, (x, 2000), f"{length} x {width}", 200)
        x += length / 2 + 700

    label(msp, (9000, 500), "North arrows  (NARROW, NSTYLE)", 350)
    for i in range(1, 10):
        cx = (i - 1) * 2300
        msp.add_blockref(
            f"ACL_NORTH_{i:02d}", (cx, -1500),
            dxfattribs={"layer": "A-ANNO-SYMB", "xscale": s, "yscale": s},
        )
        label(msp, (cx, -3100), f"Style {i}", 220)
        label(msp, (cx, -3450), f"ACL_NORTH_{i:02d}", 140)

    doc.set_modelspace_vport(height=18000, center=(9000, 4500))
    out = ROOT / "blocks" / "acl-catalogue.dxf"
    doc.saveas(out)
    return doc


# --------------------------------------------------------------------------
# AutoLISP writer
# --------------------------------------------------------------------------
def num(v: float) -> str:
    s = f"{v:.6f}".rstrip("0")
    if s.endswith("."):
        s += "0"
    return "0.0" if s in ("-0.0",) else s


def pt(p) -> str:
    return f"{num(p[0])} {num(p[1])} 0.0"


def lisp_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def lisp_entity(e) -> str:
    if isinstance(e, g.Line):
        return f'((0 . "LINE") (8 . "0") (10 {pt(e.p1)}) (11 {pt(e.p2)}))'
    if isinstance(e, g.Circle):
        return f'((0 . "CIRCLE") (8 . "0") (10 {pt(e.c)}) (40 . {num(e.r)}))'
    if isinstance(e, g.Arc):
        return (
            f'((0 . "ARC") (8 . "0") (10 {pt(e.c)}) (40 . {num(e.r)}) '
            f"(50 . {num(math.radians(e.a0))}) (51 . {num(math.radians(e.a1))}))"
        )
    if isinstance(e, g.Poly):
        bulges = e.bulges or [0.0] * len(e.pts)
        verts = " ".join(
            f"(10 {num(x)} {num(y)})" + (f" (42 . {num(b)})" if b else "")
            for (x, y), b in zip(e.pts, bulges)
        )
        return (
            '((0 . "LWPOLYLINE") (100 . "AcDbEntity") (8 . "0") '
            f'(100 . "AcDbPolyline") (90 . {len(e.pts)}) (70 . {1 if e.closed else 0}) '
            f"{verts})"
        )
    if isinstance(e, g.Solid):
        p = solid_dxf_order(e.pts)
        return (
            f'((0 . "SOLID") (8 . "0") (10 {pt(p[0])}) (11 {pt(p[1])}) '
            f"(12 {pt(p[2])}) (13 {pt(p[3])}))"
        )
    if isinstance(e, g.Text):
        return (
            f'((0 . "TEXT") (8 . "0") (7 . "Standard") (10 {pt(e.p)}) (11 {pt(e.p)}) '
            f"(40 . {num(e.h)}) (1 . {lisp_str(e.s)}) (50 . {num(math.radians(e.rot))}) "
            "(72 . 1) (73 . 2))"
        )
    if isinstance(e, g.AttDef):
        return (
            f'((0 . "ATTDEF") (8 . "0") (7 . "Standard") (10 {pt(e.p)}) (11 {pt(e.p)}) '
            f"(40 . {num(e.h)}) (1 . {lisp_str(e.default)}) (3 . {lisp_str(e.prompt)}) "
            f"(2 . {lisp_str(e.tag)}) (70 . 0) (72 . 1) (74 . 2))"
        )
    if isinstance(e, g.Insert):
        return (
            f'((0 . "INSERT") (8 . "0") (2 . {lisp_str(e.name)}) (10 {pt(e.p)}) '
            f"(41 . {num(e.sx)}) (42 . {num(e.sy)}) (43 . 1.0) "
            f"(50 . {num(math.radians(e.rot))}))"
        )
    raise TypeError(f"unknown primitive {e!r}")


def lisp_block_data(blocks: list[g.Block]) -> str:
    out = [
        ";;; ---------------------------------------------------------------",
        ";;; GENERATED by scripts/build_library.py from scripts/acl_geometry.py",
        ";;; Do not edit by hand: change the Python and rebuild.",
        ";;; ---------------------------------------------------------------",
        f"(setq acl:*sec-r* {num(g.SEC_R)})",
        f"(setq acl:*sec-tri* {num(g.SEC_TRI)})",
        f"(setq acl:*sec-num-y* {num(g.SEC_NUM_Y)})",
        f"(setq acl:*sec-tail-w* {num(g.SEC_TAIL_W)})",
        f"(setq acl:*chair-pitch* {num(g.CHAIR_PITCH)})",
        f"(setq acl:*chair-gap* {num(g.CHAIR_GAP)})",
        "(setq acl:*layers* '("
        + " ".join(f"({lisp_str(n)} . {c})" for n, (c, _) in LAYERS.items())
        + "))",
        "",
        ";; Each record: (NAME BLOCK-FLAGS DESCRIPTION ENTITY ...)",
        "(setq acl:*blockdata*",
        "  (list",
    ]
    # Table sets are built on demand by TCHAIRS, so only the fixed blocks go in.
    for b in blocks:
        if b.family == "table-chair" and b.name != "ACL_CHAIR":
            continue
        flags = 2 if b.has_attributes else 0
        out.append(f"    ;; {b.name}")
        out.append(f"    '({lisp_str(b.name)} {flags} {lisp_str(b.description)}")
        for e in b.entities:
            out.append(f"      {lisp_entity(e)}")
        out.append("    )")
    out += ["  )", ")", ""]
    return "\n".join(out)


def write_lisp(blocks: list[g.Block]) -> Path:
    src = (ROOT / "lisp" / "src" / "acl-tools.lsp").read_text(encoding="utf-8")
    header = (
        ";;; acl-library.lsp - AutoCAD Library tools and blocks\n"
        ";;; Load with APPLOAD, then type ACLHELP for the command list.\n"
        ";;; BUILT FILE: edit lisp/src/acl-tools.lsp or scripts/acl_geometry.py,\n"
        ";;; then run  python scripts/build_library.py\n\n"
    )
    out = ROOT / "lisp" / "acl-library.lsp"
    # AutoCAD reads LSP files most reliably as plain ASCII with CRLF.
    text = header + lisp_block_data(blocks) + "\n" + src
    text.encode("ascii")  # fail loudly on any non-ASCII character
    out.write_text(text.replace("\r\n", "\n").replace("\n", "\r\n"), encoding="ascii", newline="")
    return out


# --------------------------------------------------------------------------
# Previews
# --------------------------------------------------------------------------
def write_previews(catalogue) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    outdir = ROOT / "docs" / "previews"
    outdir.mkdir(parents=True, exist_ok=True)
    msp = catalogue.modelspace()
    views = {
        "catalogue": None,
        "section-markers": (-1200, 6800, 20000, 11000),
        "table-chair-sets": (-200, 1500, 20000, 6400),
        "north-arrows": (-1600, -3800, 20000, 1000),
    }
    written = []
    for name, box in views.items():
        fig = plt.figure(figsize=(12, 7 if box is None else 4.5))
        ax = fig.add_axes([0, 0, 1, 1])
        ctx = RenderContext(catalogue)
        Frontend(ctx, MatplotlibBackend(ax)).draw_layout(msp, finalize=True)
        ax.set_facecolor("#1e1e1e")
        fig.patch.set_facecolor("#1e1e1e")
        if box:
            ax.set_xlim(box[0], box[2])
            ax.set_ylim(box[1], box[3])
            ax.set_aspect("equal", adjustable="datalim")
        out = outdir / f"{name}.png"
        fig.savefig(out, dpi=110, facecolor=fig.get_facecolor())
        plt.close(fig)
        written.append(out)
    return written


def main() -> None:
    blocks = g.all_blocks()
    files = write_block_files(blocks)
    catalogue = write_catalogue(blocks)
    lsp = write_lisp(blocks)
    print(f"{len(files)} block files, catalogue, {lsp.relative_to(ROOT)}")
    if "--no-previews" not in sys.argv:
        for p in write_previews(catalogue):
            print("preview", p.relative_to(ROOT))


if __name__ == "__main__":
    main()
