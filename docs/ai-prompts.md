# Prompts for asking an AI to make or change blocks

Use these with an AI assistant that can write AutoLISP or drive AutoCAD. Each
prompt is in English and Traditional Chinese (繁體中文). Paste one, then attach
or paste `lisp/acl-library.lsp` if the assistant should build on this
library.

Check what the AI produces in a copy of your drawing first, and test dynamic
blocks with `BTESTBLOCK`.

---

## Section marker (剖面索號)

**English**

> Make an AutoCAD dynamic block called ACL_SECMARK_DYN for a section marker.
> It has a 12 mm circle split by a horizontal line, with attribute SECNO
> above the line and SHEET below it, a filled triangle on one side showing
> the viewing direction, a cut line and a flag at the far end. Add a Linear
> parameter and Stretch action for the cut line length, a Flip parameter and
> action across the cut line (leave the attributes out of the flip so the
> text stays readable), and a Rotation parameter and action for the whole
> block. Units are mm at printed size. Give me step-by-step Block Editor
> instructions.

**繁體中文**

> 幫我製作一個 AutoCAD 動態圖塊 ACL_SECMARK_DYN（剖面索號）：直徑 12 mm 的圓，
> 中間一條水平線，線上方是屬性 SECNO，下方是屬性 SHEET；一側有實心三角形表示
> 視線方向，再加剖切線及末端旗形箭頭。請加入：線性參數＋拉伸動作（剖切線長度）、
> 翻轉參數＋翻轉動作（以剖切線為軸，屬性不要翻轉，保持文字可讀）、旋轉參數＋
> 旋轉動作（整個圖塊）。單位 mm，按出圖尺寸。請給我 Block Editor 的逐步做法。

---

## Table and chair set (桌椅組)

**English**

> Make an AutoCAD dynamic block called ACL_TCHAIR_DYN: a rectangular table,
> starting at 1200 x 800 mm, using the existing block ACL_CHAIR (450 x 450,
> faces +Y, base point at the middle of the seat front). Put one chair on
> each long side and one at each end, 50 mm from the table edge. When I
> drag the table end, it should stretch in steps of 600 mm and add one more
> chair on each long side for every 600 mm (Linear parameter with a value
> set, Stretch action, Array action with column offset 600). Add a Flip for
> left and right and a Rotation for the whole set.

**繁體中文**

> 幫我製作 AutoCAD 動態圖塊 ACL_TCHAIR_DYN：長方形桌，起始 1200 x 800 mm，
> 椅子用現有圖塊 ACL_CHAIR（450 x 450，面向 +Y，基準點在座位前緣中點）。
> 兩條長邊各一張椅、兩端各一張椅，離桌邊 50 mm。拉長桌子時，以 600 mm 為一級
> 拉伸，每多 600 mm 兩邊各自動增加一張椅（線性參數＋數值集、拉伸動作、
> 陣列動作欄距 600）。另加左右鏡射（翻轉）及整組旋轉。

---

## North arrow with 9 styles (指北針)

**English**

> Make an AutoCAD visibility block called ACL_NORTH_DYN from the nine blocks
> ACL_NORTH_01 to ACL_NORTH_09, all inserted at 0,0. Add a Visibility
> parameter with states Style 1 to Style 9, each state showing only its own
> block, and a Rotation parameter and Rotate action so I can turn it to
> north. Give me the Block Editor steps, including BVSTATE, BVSHOW and
> BVHIDE.

**繁體中文**

> 用 ACL_NORTH_01 至 ACL_NORTH_09 九個圖塊（全部插入在 0,0）幫我做一個
> AutoCAD 可見性圖塊 ACL_NORTH_DYN：加入可見性參數，狀態 Style 1 至 Style 9，
> 每個狀態只顯示對應的圖塊；再加旋轉參數＋旋轉動作，可以轉到正北方向。
> 請列出 Block Editor 步驟，包括 BVSTATE、BVSHOW、BVHIDE。

---

## Adding a new block to this library

> In the AutoCAD-Library repository, add a new block family to
> scripts/acl_geometry.py using the existing primitives (Line, Circle, Arc,
> Poly, Solid, Text, AttDef, Insert). Follow the conventions in README.md:
> millimetres, layer 0 geometry, ACL_ name prefix, annotation symbols at
> printed size. Add an AutoLISP command for it in lisp/src/acl-tools.lsp,
> rebuild with python scripts/build_library.py, and add tests.
