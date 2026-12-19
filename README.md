# AutoCAD-Library

## PlanSync: drawings and model workspace

A web workspace that shows 2D drawing sheets and the 3D building model side by side, with walk-through at eye height and a one-click "Send to Revit" that turns the browser camera into a Revit perspective view.

| File | What it is |
|---|---|
| [`docs/feature-spec.md`](docs/feature-spec.md) | Feature specification: requirements with priorities, the Revit bridge protocol, camera conversion, data model, milestones |
| [`prototype/index.html`](prototype/index.html) | Clickable UI prototype in one file, with no dependencies. Open it in a browser. |

### What the prototype does

- Sheet list and 3D view list with search, plus a 2D sheet viewer (pan, zoom, markup, measure).
- 3D viewer with orbit and walk modes, eye-height setting, click-to-walk, keyboard and touch joystick.
- A floor mini-map that tracks the camera, and 2D–3D sync.
- Floor cut, layer switches, and two cafeteria design options.
- A simulated **Send to Revit** panel. It shows the exact `createView` message from the spec and adds the new view with Undo.
- Side-by-side and 4-pane layouts, plus Projects, Issues and Kiosk tabs.

The building, project and issues are sample data. The 3D view uses a small built-in software renderer, so the file works offline.
