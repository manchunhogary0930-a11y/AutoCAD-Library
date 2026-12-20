# AutoCAD-Library

This repository holds two projects:

| Project | What it is |
|---|---|
| [AutoCAD Library (ACL)](#autocad-library-acl-blocks-and-autolisp-tools) | Reusable AutoCAD blocks (section marker, table and chairs, north arrows) and the AutoLISP commands that place them. Folders: `blocks/`, `lisp/`, `scripts/`, `tests/`, `docs/dynamic-blocks.md`, `docs/ai-prompts.md`, `docs/previews/` |
| [PlanSync](#plansync-drawings-and-model-workspace) | A web workspace for drawing sheets and the 3D model, with a Revit add-in behind **Send to Revit**. Folders: `docs/feature-spec.md`, `prototype/`, `revit-addin/` |

## AutoCAD Library (ACL): blocks and AutoLISP tools

Reusable AutoCAD blocks and AutoLISP tools. The first three families are:

| Family | Blocks | Commands |
|---|---|---|
| Section marker (剖面索號) | `ACL_SECMARK_HEAD_U/D`, `ACL_SECMARK_TAIL_U/D` | `SECMARK` |
| Table and chairs (桌椅組) | `ACL_CHAIR`, `ACL_TCHAIR_<L>x<W>` | `TCHAIRS`, `TCSIZE` |
| North arrow (指北針), 9 styles | `ACL_NORTH_01` to `ACL_NORTH_09` | `NARROW`, `NSTYLE` |

![Block catalogue](docs/previews/catalogue.png)

### Portable app (Windows, no install)

`ACL-Library.exe` carries the whole library in one file. Double-click it and
a block browser opens in your web browser: pictures of every block, a
download button for each DXF, a **Download everything (.zip)** button, and
**Unpack**, which writes the library into a folder (by default
`ACL-Library` next to the exe) and shows the path to `APPLOAD`. A console
window stays open while it runs; close it or press **Quit** to stop.

`ACL-Library.exe -extract D:\CAD\ACL` unpacks without opening the browser.

To build it: `portable/build.sh` (needs Go 1.22+) writes
`portable/dist/ACL-Library.exe`; `portable/build.sh all` adds Windows ARM,
Linux and macOS builds. The block pictures come from
`python scripts/block_svg.py`.

### Quick start

1. Download this repository (green **Code** button, **Download ZIP**) and
   unzip it somewhere permanent.
2. In AutoCAD, run `APPLOAD` and load `lisp/acl-library.lsp`. To load it
   every time, add it to the *Startup Suite* in the same dialog.
3. Type `ACLHELP` to list the commands.

The block geometry is built into `acl-library.lsp`, so the commands work in
any drawing without the DXF files.

#### Commands

| Command | What it does |
|---|---|
| `SECMARK` | Asks for the section and sheet numbers, the circle centre, the end of the cut line, and which side you are looking to. Draws the marker at any angle and keeps the text the right way up. |
| `TCHAIRS` | Asks for the table centre, length, width and rotation. The chairs follow the size: one per 600 mm along each side, at least one on every side. The set is one block, so it moves and rotates as a group. |
| `TCSIZE` | Pick a table set and give a new size. The table is redrawn and the chairs re-counted, in place. |
| `NARROW` | Pick style 1 to 9, the location and the direction of north. |
| `NSTYLE` | Select north arrows and switch them to another style. |
| `ACLSCALE` | Sets the scale for section markers and north arrows. The default is 1:100. |
| `ACLBLOCKS` | Defines every library block in the current drawing so you can use `INSERT`, DesignCenter or tool palettes. |

#### Using the DXF block files instead

`blocks/<family>/<BLOCK>.dxf` holds one file per block. You can `INSERT`
one, or drag it from DesignCenter or a tool palette. The file name becomes
the block name. `blocks/acl-catalogue.dxf` shows them all laid out at 1:100.

To get dynamic grips (drag to add chairs, a drop-down list of 9 north arrow
styles), build the dynamic versions once in the Block Editor. The steps are
in [docs/dynamic-blocks.md](docs/dynamic-blocks.md). Prompts for asking an AI
to do it, in English and Chinese, are in [docs/ai-prompts.md](docs/ai-prompts.md).

### Standards

- **Units:** millimetres (`INSUNITS` = 4).
- **Scale:** annotation symbols (section markers, north arrows) are drawn at
  printed size: the section circle is 12 mm across and a north arrow is
  about 20 mm across. Insert them at the drawing scale, which the commands
  do for you (`ACLSCALE`). Furniture is drawn at real size.
- **Layers:** block contents are on layer 0, ByLayer, so a block takes on the
  layer it is inserted on. The commands use:

  | Layer | Colour | Use |
  |---|---|---|
  | `A-ANNO-SYMB` | 7 | Section markers, north arrows |
  | `A-ANNO-TEXT` | 2 | Annotation text |
  | `A-FURN` | 4 | Furniture |

- **Names:** every block starts with `ACL_`.
- **Rotation:** the commands assume the World UCS.

### Folder layout

```
blocks/                 DXF block files (built), one folder per family
  acl-catalogue.dxf     every block, labelled, at 1:100
lisp/
  acl-library.lsp       load this in AutoCAD (built)
  src/acl-tools.lsp     the commands (hand-written)
scripts/
  acl_geometry.py       the block geometry: the one source for DXF and LISP
  build_library.py      writes blocks/, lisp/acl-library.lsp, docs/previews/
tests/                  checks for the geometry, DXF files and AutoLISP
docs/                   dynamic-block steps, AI prompts, preview images
```

### Changing or adding blocks

Edit `scripts/acl_geometry.py` (the geometry) or `lisp/src/acl-tools.lsp` (the
commands), then rebuild and test:

```bash
pip install -r requirements.txt
```

```bash
python scripts/build_library.py
```

```bash
python -m pytest -q
```

Don't edit `lisp/acl-library.lsp` or the files in `blocks/` by hand. The build
overwrites them.

### Status

The DXF files pass `ezdxf` audits and the AutoLISP passes static checks for
brackets, definitions and ASCII. **The commands have not been run in AutoCAD
yet.** Please try them in a test drawing first and report any problems.

## PlanSync: drawings and model workspace

A web workspace that shows 2D drawing sheets and the 3D building model side by side, with walk-through at eye height and a one-click "Send to Revit" that turns the browser camera into a Revit perspective view.

| File | What it is |
|---|---|
| [`docs/feature-spec.md`](docs/feature-spec.md) | Feature specification: requirements with priorities, the Revit bridge protocol, camera conversion, data model, milestones |
| [`prototype/index.html`](prototype/index.html) | Clickable UI prototype in one file, with no dependencies. Open it in a browser. |
| [`revit-addin/`](revit-addin/README.md) | Revit add-in (2024, 2025, 2026) behind **Send to Revit**, with its bridge, tests and a dev host |

### What the prototype does

- Sheet list and 3D view list with search, plus a 2D sheet viewer (pan, zoom, markup, measure).
- 3D viewer with orbit and walk modes, eye-height setting, click-to-walk, keyboard and touch joystick.
- A floor mini-map that tracks the camera, and 2D–3D sync.
- Floor cut, layer switches, and two cafeteria design options.
- A **Send to Revit** panel. It is simulated by default. Under More options it can connect to the real add-in (or the dev host), pair with the code Revit shows, and create, open and undo views.
- Side-by-side and 4-pane layouts, plus Projects, Issues and Kiosk tabs.

The building, project and issues are sample data. The 3D view uses a small built-in software renderer, so the file works offline.
