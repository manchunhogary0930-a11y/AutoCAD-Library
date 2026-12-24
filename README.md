# AutoCAD-Library

Two apps:

- **[LevelCut](levelcut/README.md)**: open a DWG or DXF plan, see the level of each line and area, cut a section and export it to scale. Portable Windows app: [`LevelCut.exe`](levelcut/dist/LevelCut.exe) (1.4 MB).
- **PlanSync**: drawings and model workspace, below.

## PlanSync: drawings and model workspace

A web workspace that shows 2D drawing sheets and the 3D building model side by side, with walk-through at eye height and a one-click "Send to Revit" that turns the browser camera into a Revit perspective view.

| File | What it is |
|---|---|
| [`docs/feature-spec.md`](docs/feature-spec.md) | Feature specification: requirements with priorities, the Revit bridge protocol, camera conversion, data model, milestones |
| [`prototype/index.html`](prototype/index.html) | Clickable UI prototype in one file, with no dependencies. Open it in a browser. |
| [`portable/`](portable/README.md) | **PlanSync for Windows**: the app as a portable desktop app (own window, menus, status bar) with a built-in demo Revit. Download [`PlanSync-Lite.exe`](portable/dist/PlanSync-Lite.exe) (1.5 MB) or the self-contained [`PlanSync.exe`](portable/dist/PlanSync.exe) (67 MB). |
| [`revit-addin/`](revit-addin/README.md) | Revit add-in (2024, 2025, 2026) behind **Send to Revit**, with its bridge, tests and a dev host |

### What the prototype does

- Sheet list and 3D view list with search, plus a 2D sheet viewer (pan, zoom, markup, measure).
- 3D viewer with orbit and walk modes, eye-height setting, click-to-walk, keyboard and touch joystick.
- A floor mini-map that tracks the camera, and 2D–3D sync.
- Floor cut, layer switches, and two cafeteria design options.
- A **Send to Revit** panel. It is simulated by default. Under More options it can connect to the real add-in (or the dev host), pair with the code Revit shows, and create, open and undo views.
- Side-by-side and 4-pane layouts, plus Projects, Issues and Kiosk tabs.

The building, project and issues are sample data. The 3D view uses a small built-in software renderer, so the file works offline.
