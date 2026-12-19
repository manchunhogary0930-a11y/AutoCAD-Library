# Feature specification: Drawings & Model workspace with Revit link

| | |
|---|---|
| Status | Draft 0.1 |
| Date | 2026-12-19 |
| Working name | PlanSync (圖模同步) |
| Prototype | [`prototype/index.html`](../prototype/index.html) |
| Source | Review of a 49-second screen recording (WhatsApp video, 2026-12-20) of an existing BIM showcase web app |

## 1. Summary

A web workspace where a project team browses **2D drawing sheets** and the **3D building model** side by side, walks through the model at eye height, and sends the current camera to **Autodesk Revit** as a new perspective 3D view in one click.

The video shows this flow working end to end. It uses the Autodesk sample project "Snowdon Towers":

1. Pick sheet *A100 Parking Deck Floor Plan*. The 3D pane loads the model view linked to it.
2. Switch the list to *3D views* and open a saved view. The camera jumps to the roof garden.
3. Turn on walk mode at 160 cm eye height and walk into the ground-floor cafeteria. A floor-plan mini-map tracks the camera.
4. Open **Send to Revit** (status *connected*) and press the button. A toast says *"Saved: added 3D view IM-SHOWCASE-1208-02"* and offers **Undo**.
5. Revit 2024.3 comes to the front with that view open, using the same camera.

This spec describes that product so it can be rebuilt as our own. Every requirement is tagged with a priority and with whether the clickable prototype covers it.

**Priorities:** P0 = needed for the first release. P1 = soon after. P2 = later.
**Prototype column:** ✅ working, ◐ mocked or partial, — not in the prototype.

## 2. Goals and non-goals

**Goals**

- Anyone on the project can find a sheet or a 3D view in under 10 seconds and see the two together.
- A designer can turn a viewpoint they found in the browser into a real Revit view without retyping coordinates.
- The workspace runs in a browser on a laptop, a tablet, or a kiosk screen in a showroom ("展示站").

**Non-goals for v1**

- Editing model geometry in the browser.
- Replacing Revit or AutoCAD sheet publishing.
- Real-time collaborative editing. Markups are saved per user and shared on save.

## 3. Users and scenarios

| User | Scenario | What success looks like |
|---|---|---|
| Architect or designer | Finds a good interior angle while walking the model and wants it as a render view in Revit | The Revit view exists with the same camera, named to the project's convention, in under 5 s |
| Project manager | Checks that every sheet has a matching 3D view before a submission | The sheet list shows which sheets have a linked 3D view |
| Client or visitor at a showroom kiosk | Walks through the building on a touch screen | Walking works with a joystick and drag, and they can't open admin tools |
| BIM coordinator | Marks up a sheet and links an issue to a location | The markup is saved on the sheet, and the issue opens at the same 3D camera |

## 4. Layout

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│ Brand  [Projects | Issues | Drawings & Model | Kiosk settings]  Project▾ ↶ ↷ ? 👤 │  top bar
├──────────────────────────────────────────────────────────────────────────────────┤
│ Drawings                                              [Manage submission templates] │
├────────────┬─────────────────────────────┬──────────────────────────────────────┤
│ Project ▾  │ Side-by-side | 4-pane  ●Status│ Model 3D  Synced from A101 … View|Markup│
│ Sheets|3D  │ A101 First floor ‹ › View|Markup│  3D sync ◉   + Upload   ⋯          │
│ ────────── │                             │ ┌──────────────────────────────┐ ↻  │
│ A101 …  3D │   2D sheet (pan / zoom,      │ │ 3D canvas          nav cube  │ 🚶 │
│ A102 …  3D │   title block, camera        │ │                    eye 160 ▾ │ 📏 │
│ …          │   marker)                    │ │  [Send to Revit panel]       │ ▣  │
│ Floor index│                             │ │                              │ R  │
│ [1F▾] map  │ − 15% + Fit 100%            │ └──────────────────────────────┘ ⋯  │
│ Layers &   │                             │  Working copy · internal    Unit: m  │
│ options    │                             │                                      │
└────────────┴─────────────────────────────┴──────────────────────────────────────┘
                              toast: Saved: added 3D view "…"  [Undo] ✕
```

On screens narrower than 900 px the left panel moves below the panes, and the panes stack: 3D first, then the sheet.

## 5. Functional requirements

### 5.1 Navigation and app shell (NAV)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| NAV-1 | Top tabs: Projects, Issues, Drawings & Model, Kiosk settings. The active tab is a filled pill. | P0 | ✅ |
| NAV-2 | A project picker shows the current project and switches projects. | P0 | ◐ |
| NAV-3 | Global Undo and Redo cover markups and created 3D views. They are disabled when there is nothing to undo. | P0 | ✅ |
| NAV-4 | Help opens a panel listing mouse, keyboard and touch controls. | P1 | ✅ |
| NAV-5 | A layout switch chooses side-by-side (2 panes) or a 4-pane grid. The 4-pane grid adds a second sheet and a camera-properties pane. | P1 | ✅ |
| NAV-6 | A status badge shows the design stage, e.g. "In progress · Basic design". | P1 | ✅ |
| NAV-7 | "Manage submission templates" opens the template list for drawing submissions. | P2 | — |
| NAV-8 | Interface text in Traditional Chinese and English. Sheet names show both. | P0 | ✅ |

### 5.2 Sheet and view browser (SHT)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| SHT-1 | Two tabs, **Sheets (n)** and **3D views (n)**, each with a live count. | P0 | ✅ |
| SHT-2 | A sheet row shows the sheet number, a bilingual name and a "3D" badge when a 3D view is linked. The selected row is highlighted. | P0 | ✅ |
| SHT-3 | A 3D view card shows a thumbnail and the view name. Views created from the browser appear here straight away. | P0 | ✅ |
| SHT-4 | A search box filters sheets and views by number or name. | P1 | ✅ |
| SHT-5 | Previous and next arrows in the sheet pane header step through sheets. | P0 | ✅ |
| SHT-6 | Uploading new sheets (PDF or DWG) and a new model version through "+ Upload". | P1 | — |

### 5.3 2D sheet viewer (V2D)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| V2D-1 | Shows the sheet with its title block. Pan by dragging, zoom with the wheel or a pinch, and buttons for − / + / Fit / 100%. | P0 | ✅ |
| V2D-2 | **View** and **Markup** modes. Markup adds freehand pen strokes, which are saved per sheet and can be undone. | P0 | ✅ |
| V2D-3 | A measure tool: click two points to get the distance in metres. | P1 | ✅ |
| V2D-4 | With 3D sync on, the sheet shows where the 3D camera is and which way it faces when the camera is on that floor. | P1 | ✅ |
| V2D-5 | Sheet sources: vector PDF (PDF.js) or DWG/RVT sheets through the Autodesk Platform Services (APS) 2D viewer. | P0 | — (procedural SVG) |

### 5.4 3D viewer (V3D)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| V3D-1 | Orbit (drag), pan (right-drag or Shift-drag) and zoom (wheel or pinch) around the model. | P0 | ✅ |
| V3D-2 | A navigation cube or view buttons for Home, Front, Right, Top, and a reset-view button. | P0 | ✅ |
| V3D-3 | A tool rail with: reset, walk, issue pin, measure, section box, isolate, visibility, explode, layers, Revit, more. | P0 | ◐ (reset, walk, section, furniture, layers, Revit) |
| V3D-4 | A **section box or floor cut** hides everything above the selected floor. | P0 | ✅ |
| V3D-5 | Footer labels: "Working copy · internal view" watermark and "Unit: m". | P1 | ✅ |
| V3D-6 | Model source: APS Viewer (SVF2) for Revit and AutoCAD files, or IFC through an open-source engine. | P0 | — (built-in demo model) |
| V3D-7 | Keeps 30 fps or better on a 2022 mid-range laptop while moving. Lowers render resolution while moving and sharpens when still. | P0 | ✅ |

### 5.5 Walk mode (WLK)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| WLK-1 | A walk-mode switch. When on, a hint reads: *"WASD to move · drag to turn · click the floor to walk there · touch: joystick to move, drag to turn"*. | P0 | ✅ |
| WLK-2 | Eye-height dropdown (人視高) with 120 / 150 / 160 / 170 / 180 cm. The camera stays at floor level plus eye height. | P0 | ✅ |
| WLK-3 | Clicking a floor walks the camera there smoothly. | P0 | ✅ |
| WLK-4 | On a touch screen, an on-screen joystick moves and dragging turns. | P0 | ✅ |
| WLK-5 | Changing floor in the floor index moves a walking camera to that floor. | P1 | ✅ |
| WLK-6 | Collision with walls and going up stairs. | P2 | — |

### 5.6 Floor index mini-map (MAP)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| MAP-1 | A small plan of the selected floor with a floor dropdown. | P0 | ✅ |
| MAP-2 | A live camera marker with a view cone and an eye-height label. **The label must read the same value as the eye-height dropdown.** The video shows 160 cm in the dropdown and 170 cm on the map, which is a bug to avoid. | P0 | ✅ |
| MAP-3 | Clicking the map moves the camera there in walk mode. | P1 | ✅ |

### 5.7 2D–3D sync (SYN)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| SYN-1 | A **3D sync** switch. When on, choosing a sheet loads its linked 3D view, and the header reads "Synced from A101: the sheet's 3D view". | P0 | ✅ |
| SYN-2 | When on, choosing a 3D view switches the sheet pane to that view's floor plan. | P1 | ✅ |
| SYN-3 | Links between sheets and 3D views are stored on the server and can be edited by a BIM coordinator. | P1 | — |

### 5.8 Send to Revit (RVT)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| RVT-1 | A panel shows the connection state: **Connected** (green), **Offline** (grey) with how to start the add-in, or **Busy**. | P0 | ◐ (simulated) |
| RVT-2 | The main button creates a perspective 3D view in the open Revit model with the browser's camera (eye, target, up, field of view). | P0 | ◐ |
| RVT-3 | While working the button reads "Processing…". On success it becomes **Open in Revit** and shows "✓ Created <view name>" plus a warning count. | P0 | ✅ |
| RVT-4 | A toast "Saved: added 3D view <name>" with **Undo**. Undo deletes the view in Revit and removes it from the list. | P0 | ✅ (browser side) |
| RVT-5 | "More options": name prefix, view template, crop to section box, and a payload preview with Copy for developers. | P1 | ✅ |
| RVT-6 | View names follow `<prefix>-<MMDD>-<nn>`, e.g. `IM-SHOWCASE-1208-02`. The add-in adds the next free number and never overwrites an existing view. | P0 | ✅ |
| RVT-7 | "Open in Revit" brings Revit to the front and makes the new view active. | P0 | ◐ |
| RVT-8 | The same flow for AutoCAD (named perspective view). See section 7. | P2 | — |

### 5.9 Layers and design options (LYR)

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| LYR-1 | Switches for categories: furniture, lighting, planting, glazing. | P0 | ✅ |
| LYR-2 | A design-option picker that swaps between options, e.g. Option A round tables and Option B long tables. | P1 | ✅ |

### 5.10 Other tabs

| ID | Requirement | Pri | Proto |
|---|---|---|---|
| ISS-1 | An Issues list with title, status, assignee and sheet. Opening an issue moves the 3D camera to its saved view. | P1 | ◐ |
| KSK-1 | Kiosk settings: start view, idle reset time, and which tools visitors may use. | P2 | ◐ |

## 6. Revit bridge

### 6.1 Parts

```
Browser (workspace)  ──WebSocket ws://127.0.0.1:47811──►  Revit add-in (C#, .NET 4.8 / .NET 8)
   camera, options          JSON messages                    ExternalEvent → Transaction
   ◄── status, results, warnings ─────────────────────────    View3D.CreatePerspective
```

- The add-in runs a small WebSocket server on localhost only. It accepts connections only from the workspace's own origin and only after a pairing code typed once in Revit.
- Revit API calls must run on Revit's main thread. The socket thread queues requests, and an `ExternalEvent` handler runs them inside a `Transaction`.
- Revit 2024 and earlier use .NET Framework 4.8. Revit 2025 and later use .NET 8. Build one add-in per target.

### 6.2 Messages

All messages are JSON with a `type` and a request `id`.

```jsonc
// browser → add-in
{ "type": "hello", "id": "1", "client": "plansync", "version": "0.1", "token": "<pairing token>" }

// add-in → browser
{ "type": "status", "id": "1", "state": "connected",      // connected | busy | no-document
  "revit": "2024.3", "document": "Sample Tower.rvt", "units": "ft" }

// browser → add-in
{ "type": "createView", "id": "2",
  "name": { "prefix": "IM-SAMPLE", "date": "1219" },       // add-in picks the next free nn
  "camera": {
    "eye":     [12.40, 6.10, 1.60],                        // metres, project coordinates
    "forward": [0.94, 0.34, -0.03],                        // unit vector
    "up":      [0.03, 0.01, 1.00],                         // unit vector, perpendicular to forward
    "hfovDeg": 70
  },
  "options": { "viewTemplate": "3D - Presentation", "cropToSectionBox": false } }

// add-in → browser
{ "type": "createView.result", "id": "2", "ok": true,
  "viewId": 451223, "viewName": "IM-SAMPLE-1219-03",
  "warnings": ["Name IM-SAMPLE-1219-02 already exists; used -03."] }

// browser → add-in
{ "type": "openView", "id": "3", "viewId": 451223 }
{ "type": "deleteView", "id": "4", "viewId": 451223 }      // used by Undo
```

Error replies use `"ok": false` and a `code`: `NOT_PAIRED`, `NO_DOCUMENT`, `READ_ONLY`, `VIEW_TYPE_MISSING`, `TRANSACTION_FAILED`.

### 6.3 Camera conversion

- Revit stores lengths in decimal feet, so divide metres by 0.3048. 1.60 m is 5.249 ft.
- The browser's coordinates must match Revit's **internal origin**. If the web model was exported relative to the survey point or project base point, apply that offset (and its rotation) before converting. Store the offset with each model version.
- `up` must be perpendicular to `forward`: `right = forward × Z`, then `up = right × forward`, both normalised.
- In Revit: `var v = View3D.CreatePerspective(doc, viewFamilyTypeId); v.SetOrientation(new ViewOrientation3D(eye, up, forward));`
- Revit has no direct field-of-view setting for a perspective view. The angle comes from the crop region and the focal distance: set the crop box so that `halfWidth / focalDistance = tan(hfov / 2)`. **This needs checking against Revit 2024 and 2025 before release.**
- Eye height: the eye's Z is the floor level plus the chosen eye height. The add-in should report the value it used, so the browser can show the same number (see MAP-2).

## 7. AutoCAD variant

This repository is "AutoCAD-Library", so the same bridge should be able to target AutoCAD:

- An AutoCAD .NET plugin (ObjectARX .NET API) runs the same WebSocket server.
- `createView` makes a `ViewTableRecord` with `PerspectiveEnabled = true`, `Target`, `ViewDirection` and `LensLength`, and adds it to the `ViewTable` as a named view.
- Lens length from field of view (35 mm film equivalent, 36 mm wide frame): `lens = 18 / tan(hfov / 2)` mm. **Check against AutoCAD's own lens setting before release.**
- AutoCAD drawings are often 2D. When the DWG has no 3D geometry, offer only "open this sheet" rather than "create 3D view".

## 8. Data model

```ts
interface Camera { eye: [number, number, number]; yawDeg: number; pitchDeg: number;
                   hfovDeg: number; mode: "orbit" | "walk"; eyeHeightM?: number; floorId: string }
interface Floor  { id: string; name: string; levelM: number }
interface Sheet  { id: string; number: string; nameZh: string; nameEn: string;
                   floorId?: string; linked3dViewId?: string; source: { kind: "pdf" | "aps"; urn: string } }
interface View3D { id: string; name: string; camera: Camera; thumbnail?: string;
                   createdBy: string; createdAt: string; revitViewId?: number }
interface Markup { id: string; sheetId: string; kind: "pen" | "measure";
                   points: [number, number][]; author: string; createdAt: string }
interface Issue  { id: string; title: string; status: "open" | "in-review" | "closed";
                   assignee: string; sheetId?: string; view3dId?: string }
```

## 9. Non-functional requirements

| Area | Requirement |
|---|---|
| Performance | First sheet visible within 2 s and model within 6 s on a 50 Mbps link for a 200 MB Revit model (SVF2). 30 fps or better while walking. |
| Touch | Every control is at least 44 px. Pinch to zoom and two-finger pan on sheets and in 3D. |
| Accessibility | Keyboard access to every tool. Visible focus. Text contrast of 4.5:1 or better. Reduced motion turns off camera fly animations. |
| Security | The bridge listens on 127.0.0.1 only, checks the origin, and needs a pairing token. No model data leaves the browser through the bridge. |
| Offline kiosk | Kiosk mode caches the published model version and runs without a network connection. |
| Languages | zh-Hant and en. All strings live in a message file. |

## 10. Suggested stack

- **Front end:** TypeScript and React (or plain web components for the kiosk build).
- **3D and 2D:** Autodesk Platform Services Viewer when files start in Revit or AutoCAD, since it reads RVT and DWG directly. three.js plus an IFC loader if the team wants an open format.
- **Back end:** a small API for projects, sheets, links, markups and issues (Node or .NET, with Postgres), plus APS Model Derivative jobs for conversion.
- **Desktop:** a Revit add-in and an AutoCAD plugin in C#, sharing one bridge library.

## 11. Milestones

| Milestone | Contents |
|---|---|
| M1 Viewer | App shell, sheet list, 2D viewer, 3D viewer, sync (NAV, SHT, V2D, V3D, SYN) |
| M2 Walk | Walk mode, eye height, mini-map, layers (WLK, MAP, LYR) |
| M3 Revit | Bridge, add-in, Send to Revit with Undo (RVT-1 to RVT-7) |
| M4 Team | Markups saved on the server, issues, kiosk mode |
| M5 AutoCAD | AutoCAD plugin (RVT-8) |

## 12. Open questions

1. Which file formats arrive first: RVT only, or DWG and PDF sets as well?
2. Should Undo in the browser delete the Revit view, or only hide it in the list? Deleting is what the video's Undo implies.
3. Does the kiosk need sign-in, or is it a locked public mode?
4. What are the naming rules for views beyond `<prefix>-<MMDD>-<nn>`?
5. Is there one Revit user per browser, or can a coordinator send views to a colleague's Revit?

## 13. Prototype notes

`prototype/index.html` is one file with no dependencies. It draws its own small demo building (three floors) with a built-in software renderer, so it opens offline. The Revit connection is simulated: the payload it shows is the exact message from section 6.2, so it can be used to test a real add-in later. Sample project data in the prototype is made up.
