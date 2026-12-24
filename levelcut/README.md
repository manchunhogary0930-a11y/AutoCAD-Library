# LevelCut

Open a DWG or DXF plan, see the level of every line, area and hatch, draw a line, and get a section to scale.

**Download: [`dist/LevelCut.exe`](dist/LevelCut.exe)** (1.4 MB). Copy it anywhere and double-click it. There is no installer. It needs Windows 10 or 11 with .NET Framework 4.8 and the Microsoft Edge WebView2 Runtime, which both normally come with Windows. It does not need AutoCAD or the internet, and drawings never leave the PC.

The exe is not code-signed, so Windows may say "Windows protected your PC" the first time: choose **More info**, then **Run anyway**.

## Use it

1. **Open** a drawing (or drop it on the window, or start with **Try the sample site**). Check the **drawing unit** at the top right.
2. **Look at the levels.** Lines are coloured by level; grey means no level was found. Click anything to see its level, where it came from and how certain it is. On a line that slopes you also get the level at both ends of the segment you clicked.
3. **Fix what is missing.** Set a level for the selected objects, or for a whole layer. **Number contours** gives a run of contours their levels in one stroke. **Uncertain** and **Without level** step through what needs a look.
4. **Cut section**: click two points. Drag the ends to move it, drag a middle to bend it. Cut as many as you like.
5. **Output**: choose the scale (or **Fit**), vertical stretch, paper and format, then **Export**.

LevelCut remembers your levels and sections for each drawing. The drawing file itself is never changed.

## How a level is found

In this order; the first that applies wins.

| From | Example | Certainty |
|---|---|---|
| You | a level you set for the object or its layer | high |
| Z value | contour with elevation 25, 3D polyline, 3D face, hatch elevation | high |
| Label on the line | `25` on a contour or in a gap in it | high |
| Text inside | `+14.50 mPD`, `FFL +16.20`, `EL. 12.3`, `標高 +8.80` inside an area or hatch | high or medium |
| Matching outline | a hatch whose boundary line has a level, or the reverse | medium |
| Layer name | `S-SLAB_+21.50`, `PLATFORM 12.5mPD` | medium or low |
| Joined line | a contour piece joined end to end to one with a level | medium |

Spot levels (text or block attributes) help shape the ground. If two different levels are written in one area, LevelCut says so and does not guess. `LEVEL 3` is read as a floor name, not a level.

How each layer is cut can be changed under the layer: **Ground** (joined into a ground line), **Slab or area** (a level line across the width, with a depth if you give one), **Position only**, or **Ignore**. Ground is dashed where the data behind it is far apart.

## Formats

| Format | What you get |
|---|---|
| PDF, SVG | The sheet, to exact scale. Print at 100 %. |
| PNG | The sheet at 150, 300 or 600 dpi |
| DXF, DWG | The section at full size (2013 format): x is chainage, y is level, in m or mm. With vertical stretch, y is stretched from the bottom level. |
| CSV | Every crossing with chainage, level, source, certainty and coordinates |

## Limits

- Reads DWG from R14 to 2018 and later, and DXF. Older DWGs must be saved again in AutoCAD.
- 3D solids (`3DSOLID`), regions and external references are not cut; the drawing's notes say when there are any. Only model space is used.
- Levels are recognised by rules. Check them, above all the uncertain ones, before relying on a section.

## Build and test

Any system with the .NET 8 SDK can build it; running it needs Windows.

```bash
dotnet build LevelCut -c Release            # bin/Release/net48/LevelCut.exe, everything inside
dotnet build LevelCut.Tests -c Release      # then run LevelCut.Tests.exe (with mono on Linux)
```

UI test without Windows: `LevelCut.Tests.exe serve 5055 out`, then `node tools/ui-test.js`. CI (`.github/workflows/levelcut.yml`) runs the real exe on Windows: it opens a DWG, cuts a section and exports every format.

DWG and DXF reading and writing: [ACadSharp](https://github.com/DomCR/ACadSharp) (MIT). Triangulation after [Delaunator](https://github.com/mapbox/delaunator) (ISC). Window: Microsoft Edge WebView2.
