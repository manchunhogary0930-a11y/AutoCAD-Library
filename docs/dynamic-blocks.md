# Making the true dynamic blocks (動態圖塊) in the Block Editor

The block files in `blocks/` are plain blocks. A DXF file cannot carry
dynamic-block parameters and actions, and they can only be added inside
AutoCAD's Block Editor (`BEDIT`). The AutoLISP commands give you the same
results without any of this. If you also want grips that you can drag, follow
these steps once per block and save the result in your own template or tool
palette.

Before you start, load `lisp/acl-library.lsp` with `APPLOAD` and run
`ACLBLOCKS`, so all the library blocks are in the drawing.

Test each block with `BTESTBLOCK` before you close the Block Editor.

---

## 1. Section marker: flip, stretch and rotate (剖面索號)

Goal: one block, `ACL_SECMARK_DYN`, with a grip to stretch the cut line, a
grip to flip the view side and a grip to rotate.

1. `BEDIT`, type the new name `ACL_SECMARK_DYN`, OK.
2. Build the geometry at printed size, with the base point at 0,0:
   - `INSERT` `ACL_SECMARK_HEAD_U` at 0,0 and `EXPLODE` it. The two
     attributes (SECNO, SHEET) come back as attribute definitions.
   - `LINE` from `10.2,0` to `45.8,0` (the cut line).
   - `INSERT` `ACL_SECMARK_TAIL_U` at `50,0` and `EXPLODE` it.
3. **Stretch the cut line.**
   - Parameters tab: *Linear*. Start point 0,0, end point 50,0, label
     `Cut length`. In Properties set *Number of grips* = 1 (end only).
   - Actions tab: *Stretch*. Select the linear parameter, then its end point
     at 50,0. Draw the stretch frame around the tail only (for example from
     44,-10 to 56,12), and select the tail objects and the cut line.
4. **Flip the view side.**
   - Parameters tab: *Flip*. Reflection line from -20,0 to 60,0, label
     `View side`.
   - Actions tab: *Flip*. Select the flip parameter and then the triangle,
     its fill, the circle and the tail. **Do not select the two attributes**,
     so the numbers stay readable after a flip.
5. **Rotate.**
   - Parameters tab: *Rotation*. Base point 0,0, radius 15, default angle 0,
     label `Angle`.
   - Actions tab: *Rotate*. Select the rotation parameter, then everything:
     all geometry, both attributes, the linear parameter and the flip
     parameter, so the grips turn with the block.
6. `BCLOSE` and save. Insert it at the drawing scale (100 for 1:100).

Attributes turn with a Rotate action. When the cut line points left, the text
reads upside down. If that matters, use the `SECMARK` command, which always
places the text the right way up.

---

## 2. Table and chairs: chairs are added as the table grows (桌椅組)

Goal: `ACL_TCHAIR_DYN`. Drag the end of the table and a chair is added every
600 mm, the same rule `TCHAIRS` uses.

1. `BEDIT`, new block `ACL_TCHAIR_DYN`.
2. Geometry, real size in mm, table centred on 0,0:
   - `RECTANG` from -600,-400 to 600,400 (table 1200 x 800).
   - `INSERT` `ACL_CHAIR`:
     - bottom side: at -300,-450, rotation 0
     - top side: at -300,450, rotation 180
     - left end: at -650,0, rotation 270
     - right end: at 650,0, rotation 90

     Put only **one** chair on each long side. The array adds the rest.
3. **Length with steps of 600.**
   - Parameters tab: *Linear*. Start -600,0, end 600,0, label `Length`,
     *Number of grips* = 1.
   - In Properties, *Value Set*: *Dist type* = Increment, *Dist increment*
     = 600, *Dist minimum* = 600, *Dist maximum* = 6000.
4. **Stretch the table.**
   - Actions tab: *Stretch*. Select the `Length` parameter and its end point
     at 600,0. Draw the stretch frame around the right edge of the table and
     the right-end chair (for example 550,-600 to 1200,600). Select the table
     rectangle and the right-end chair.
5. **Add chairs.**
   - Actions tab: *Array*. Select the `Length` parameter, then the top and
     bottom chairs, and set the column offset to 600. As the length grows,
     AutoCAD adds one column of chairs every 600 mm.
6. **Flip left and right (左右鏡射).**
   - Parameters tab: *Flip*. Reflection line from 0,-1000 to 0,1000.
   - Actions tab: *Flip*. Select everything.
7. **Rotate the whole set (整組一起旋轉).**
   - Parameters tab: *Rotation*. Base point 0,0, radius 900.
   - Actions tab: *Rotate*. Select everything, including the `Length` and
     flip parameters.
8. `BCLOSE` and save. Insert it at scale 1 on layer `A-FURN`.

The ends always get one chair here. For wide tables with two chairs at each
end, use `TCHAIRS`, which counts the end chairs as well.

---

## 3. North arrow: one block, 9 styles (指北針可見性圖塊)

Goal: `ACL_NORTH_DYN`. A drop-down grip picks one of the 9 styles and a
rotation grip turns it to north.

1. `BEDIT`, new block `ACL_NORTH_DYN`.
2. `INSERT` `ACL_NORTH_01` to `ACL_NORTH_09`, all at 0,0, scale 1, rotation 0.
   They sit on top of each other. Leave them as nested blocks.
3. **Visibility.**
   - Parameters tab: *Visibility*. Place it near 15,15, label `Style`.
   - `BVSTATE`. Rename the first state `Style 1` and add `Style 2` to
     `Style 9` with *Hide all existing objects in new state*.
   - For each state: make it current in the *Visibility State* drop-down
     on the Block Editor ribbon, then use `BVSHOW` on that style's nested
     block (Style 3 shows `ACL_NORTH_03`, and so on). Every other style
     stays hidden.
4. **Rotate to north.**
   - Parameters tab: *Rotation*. Base point 0,0, radius 12, label `North`.
   - Actions tab: *Rotate*. Select the rotation parameter and all 9 nested
     blocks.
5. `BCLOSE` and save. Insert at the drawing scale (100 for 1:100). Click the
   block and use the triangle grip to change style (隨時再換樣式) and the
   round grip to turn it (方位也能轉).

`NARROW` and `NSTYLE` do the same with the plain blocks.
