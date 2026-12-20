"""Checks for the AutoCAD Library. Run:  python -m pytest -q

AutoCAD is not available here, so the AutoLISP is checked statically:
balanced brackets, plain ASCII, every acl: function it calls is defined,
and the built file matches its sources.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import ezdxf
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import acl_geometry as g  # noqa: E402
import build_library as b  # noqa: E402

LISP = ROOT / "lisp" / "acl-library.lsp"
LISP_SRC = ROOT / "lisp" / "src" / "acl-tools.lsp"


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "size, chairs",
    [((800, 800), 4), ((1200, 800), 6), ((1800, 900), 8),
     ((2400, 1000), 10), ((3000, 1200), 14), ((500, 500), 4)],
)
def test_chair_count_follows_table_size(size, chairs):
    assert len(g.seat_positions(*size)) == chairs


def test_chairs_face_the_table():
    # chair faces +Y at rotation 0; after rotation it must point at the centre
    import math

    for (x, y), rot in g.seat_positions(2400, 1000):
        fx, fy = -math.sin(math.radians(rot)), math.cos(math.radians(rot))
        assert fx * -x + fy * -y > 0


@pytest.mark.parametrize(
    "deg, expected",
    [(0, 0), (45, 45), (90, 90), (91, 271), (180, 360), (270, 450), (271, 271), (-30, 330)],
)
def test_readable_angle(deg, expected):
    assert g.readable_angle(deg) == pytest.approx(expected)


def test_block_names_are_unique():
    names = [blk.name for blk in g.all_blocks()]
    assert len(names) == len(set(names))
    assert len([n for n in names if n.startswith("ACL_NORTH_")]) == 9


# --------------------------------------------------------------------------
# DXF output
# --------------------------------------------------------------------------
def block_files():
    return sorted((ROOT / "blocks").glob("*/*.dxf"))


def test_every_block_has_a_file():
    names = {p.stem for p in block_files()}
    assert names == {blk.name for blk in g.all_blocks()}


@pytest.mark.parametrize("path", block_files(), ids=lambda p: p.stem)
def test_block_file_is_clean(path):
    doc = ezdxf.readfile(path)
    auditor = doc.audit()
    assert not auditor.has_errors, auditor.errors
    assert len(doc.modelspace()) > 0
    assert doc.header["$INSUNITS"] == 4


def test_section_head_has_attributes():
    doc = ezdxf.readfile(ROOT / "blocks/section-marker/ACL_SECMARK_HEAD_U.dxf")
    tags = {a.dxf.tag for a in doc.modelspace().query("ATTDEF")}
    assert tags == {"SECNO", "SHEET"}


def test_catalogue_uses_every_block():
    doc = ezdxf.readfile(ROOT / "blocks/acl-catalogue.dxf")
    assert not doc.audit().has_errors
    used = {e.dxf.name for e in doc.modelspace().query("INSERT")}
    nested = {"ACL_CHAIR"}
    assert {blk.name for blk in g.all_blocks()} - nested <= used


# --------------------------------------------------------------------------
# AutoLISP
# --------------------------------------------------------------------------
def strip_lisp(text: str) -> str:
    """Remove comments and string contents, keep brackets and code."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == ";":
            while i < n and text[i] != "\n":
                i += 1
        elif c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            out.append('""')
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def test_lisp_is_ascii_crlf():
    raw = LISP.read_bytes()
    raw.decode("ascii")
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")


@pytest.mark.parametrize("path", [LISP, LISP_SRC], ids=["built", "source"])
def test_lisp_brackets_balance(path):
    code = strip_lisp(path.read_text(encoding="ascii"))
    depth = 0
    for line_no, line in enumerate(code.splitlines(), 1):
        for ch in line:
            depth += {"(": 1, ")": -1}.get(ch, 0)
            assert depth >= 0, f"extra ')' at line {line_no}"
    assert depth == 0, f"{depth} unclosed '('"


def test_lisp_functions_are_defined():
    code = strip_lisp(LISP.read_text(encoding="ascii"))
    defined = set(re.findall(r"\(defun\s+([^\s()]+)", code, re.I))
    called = set(re.findall(r"\((acl:[^\s()]+)", code, re.I))
    assert called <= defined, called - defined
    for cmd in ["SECMARK", "TCHAIRS", "TCSIZE", "NARROW", "NSTYLE",
                "ACLSCALE", "ACLBLOCKS", "ACLHELP"]:
        assert f"c:{cmd}" in defined


def test_lisp_globals_are_set():
    code = strip_lisp(LISP.read_text(encoding="ascii"))
    used = set(re.findall(r"(acl:\*[a-z-]+\*)", code))
    assigned = set(re.findall(r"\(setq\s+(acl:\*[a-z-]+\*)", code))
    assigned |= set(re.findall(r"\s(acl:\*[a-z-]+\*)\s+\(", code))  # multi-pair setq
    missing = {v for v in used - assigned if v != "acl:*undo*"}
    assert not missing, missing


def test_lisp_block_data_matches_geometry():
    text = LISP.read_text(encoding="ascii").replace("\r\n", "\n")
    assert b.lisp_block_data(g.all_blocks()) in text
    assert LISP_SRC.read_text(encoding="ascii") in text


def test_lisp_has_every_fixed_block():
    text = LISP.read_text(encoding="ascii")
    for blk in g.all_blocks():
        if blk.name.startswith("ACL_TCHAIR_"):
            continue  # built on demand by TCHAIRS
        assert f"'(\"{blk.name}\" " in text


# --------------------------------------------------------------------------
# SVG previews (used by the portable app)
# --------------------------------------------------------------------------
def test_svg_previews_are_up_to_date():
    import json

    import block_svg

    blocks = g.all_blocks()
    by_name = {blk.name: blk for blk in blocks}
    manifest = json.loads((block_svg.OUTDIR / "blocks.json").read_text(encoding="utf-8"))
    assert [m["name"] for m in manifest["blocks"]] == [blk.name for blk in blocks]
    for blk in blocks:
        svg, _ = block_svg.block_svg(blk, by_name)
        saved = (block_svg.OUTDIR / f"{blk.name}.svg").read_text(encoding="utf-8")
        assert saved == svg, f"{blk.name}.svg is stale: run python scripts/block_svg.py"
        assert (ROOT / f"blocks/{blk.family}/{blk.name}.dxf").exists()
