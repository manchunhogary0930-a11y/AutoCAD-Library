# PlanSync for Windows (portable desktop app)

**PlanSync.exe** is a Windows desktop app: its own window, taskbar icon, menu bar and status bar. It isn't a browser tab, and it doesn't open a console. Copy the one file anywhere and double-click it. There's no installer, and it needs no .NET, no Revit and no internet.

## Downloads

| File | Size | Needs | Pick it when |
|---|---|---|---|
| [`dist/PlanSync-Lite.exe`](dist/PlanSync-Lite.exe) | **3.6 MB** | .NET Framework 4.8, which comes with Windows 10 (since 2019 updates) and Windows 11 | Most PCs: small to download and email |
| [`dist/PlanSync.exe`](dist/PlanSync.exe) | 66 MB | Nothing; it carries its own .NET 8 | Older or locked-down PCs where .NET Framework 4.8 is missing |

Both are the same app, with the same window, menus and demo Revit. Both need the Microsoft Edge WebView2 Runtime, which Windows 10 and 11 already have. Only one runs at a time: starting the other brings the open window forward.

## Using it

- **Send to Revit** is already connected to a **demo Revit** built into the app, so Create view, Open, Undo and Redo all work without Revit.
- If Revit is running with the PlanSync add-in (see [`revit-addin/`](../revit-addin/README.md)), the app uses the real Revit instead. Pair once with the code Revit shows.
- Opening the exe again brings the open window to the front. The app remembers its window size and position.

### Opening PDF drawings

Click **開啟 PDF 圖紙 Open PDF drawings** at the top of the sheet list, or drag a PDF onto the window. Each page becomes a sheet (P01, P02…) in the list, named from its largest title text (for example `G/F` and `PODIUM PLAN LAYOUT`). Then:
- **‹ ›**, the list and search work as for the built-in sheets; the side-by-side and 4-pane layouts show the next page beside it.
- Zoom and pan stay smooth: each page is drawn once, and a sharp render of just the part on screen follows when you stop moving.
- **量度 Measure** gives distances in paper millimetres (on an A3 sheet, the full width reads 420 mm). Multiply by the drawing scale for real lengths.
- **✕** next to the file name closes the set.

The PDF is read inside the app and never uploaded. The PDF engine is Mozilla's [pdf.js](https://mozilla.github.io/pdf.js/) 6.5 (Apache-2.0), built into the exe with its JPEG 2000, JBIG2 and colour-profile decoders, so scanned and image-based drawing sets open too.

**Measured with a real 11-page A3 GBP set** (4.5 MB, 157 JPEG 2000 and JPEG images; 1920×1080 window; 4-core 2.3 GHz Xeon, software rendering, no GPU):

| Step | Time |
|---|---|
| Open the file, index all 11 pages and show page 1 | 0.8 s |
| Show a page not seen before | 0.23–0.83 s (median 0.3 s) |
| Next page after a second on the current one (pre-loaded) | 50–85 ms |
| Sharp render after zooming (200–900 %) | 10–15 ms |
| Pan and wheel-zoom | 60 fps, no frame over 17 ms |
| 3D walk while a page renders | 60 fps; slowest frame 67 ms |
| Memory | +350–400 MB with the whole set open; most of it is given back when you close the set |

A PC with a GPU renders faster than this. Past about 650 % the detail is limited by the images inside the PDF (this set was scanned at 220 ppi), not by the app.

### Menus

| Menu | Items |
|---|---|
| 檔案 File | Reload (F5) · Open in browser · Exit |
| 檢視 View | Zoom in, Zoom out, Actual size (Ctrl +, Ctrl −, Ctrl 0) · Full screen (F11) · Developer tools (F12) |
| Revit | Which Revit is in use · Demo Revit state: Model open, No model open, Model read-only · Demo Revit views… · New pairing code… · Activity log… (Ctrl L) |
| 說明 Help | About PlanSync (versions, addresses, data folder) |

The status bar shows which Revit is in use (demo or add-in), the model, the pairing code and the app's local address. **Revit › Activity log** shows each connection, pairing, view created and view deleted as the bridge sees it.

### Command-line options

```
PlanSync.exe --port 47810 --bridge-port 47811 --no-demo --delay-ms 600
```

| Option | Default | Use |
|---|---|---|
| `--port` | 47810 | Local port for the app page. If it's taken, the app picks a free one. |
| `--bridge-port` | 47811 | Port of the Revit bridge. It must match the add-in's `bridge.json`. |
| `--no-demo` | off | Never start the demo Revit; only use the real add-in |
| `--delay-ms` | 600 | How long the demo Revit takes per request |

### What it writes

Everything goes in `%LOCALAPPDATA%\PlanSync`:
- `WebView2\`: the page's own storage, such as the Revit token and saved views
- `window.txt`: window size and position

The full version unpacks .NET's native parts to `%TEMP%\.net\PlanSync\` at start-up. The Lite version writes WebView2's 160 KB loader DLL once to `%LOCALAPPDATA%\PlanSync\lite\`. To remove the app completely, delete the exe and those folders.

## Design notes for review

**Why WebView2 inside a WinForms window.** The app is one web page (`prototype/index.html`), with a 3D renderer, a sheet viewer and the Revit panel. Rewriting that in native controls would mean building the app twice. Instead, a native Windows window hosts the page through **Microsoft Edge WebView2**, the component Teams, Outlook and Office use. It comes with Windows 11 and is installed on Windows 10 by Windows Update. WebView2 is configured to behave like an app, not a browser:
- no browser right-click menu, address bar, Find or Print
- links to other sites open in your normal browser
- the menu bar has its own shortcut keys

Electron was the alternative. It would bundle its own browser (about 150 MB) and needs a Node.js build, so it gains nothing here.

**Parts.**

| Project | What it is |
|---|---|
| [`PlanSync.Desktop`](PlanSync.Desktop) | The Windows app: window, menus, status bar, activity log, single instance, window position. Output: `PlanSync.exe` (.NET 8, self-contained). |
| [`PlanSync.Lite`](PlanSync.Lite) | The same source files built for .NET Framework 4.8 into one assembly. WebView2's libraries are packed inside and load from memory. Output: `PlanSync-Lite.exe`. |
| [`PlanSync.Host`](PlanSync.Host) | Shared engine: serves the embedded page on `127.0.0.1` and runs the demo Revit on the bridge port, or steps aside for the real add-in |
| [`PlanSync.Server`](PlanSync.Server) | The same engine without a window, for macOS, Linux and automated tests (`plansync-server`). It opens the default browser. |
| [`revit-addin/src/PlanSync.Bridge.Core`](../revit-addin/src/PlanSync.Bridge.Core) | The Revit bridge (WebSocket server, pairing, protocol), the same code the Revit add-in uses |

**How the page finds Revit.** Before serving the page, the engine adds one line: `window.PLANSYNC_PORTABLE = { bridge, token }`. With the demo Revit, the engine pairs itself and hands the page a ready token, so reviewers never see a pairing code. With the real add-in, no token is given, so pairing works exactly as it does with Revit. Opened as a plain file, the page behaves as before.

**Safety.**
- Both ports listen on `127.0.0.1` only, so other computers can't reach them.
- The page server answers only requests whose Host is this computer, which blocks DNS-rebinding pages. It answers only `GET`/`HEAD` for the one page.
- The window only shows pages from its own local address; everything else goes to the normal browser.
- The demo token lives only in memory and ends when the app closes.

**Known limits.**
- **Unsigned:** the exe isn't code-signed, so Windows SmartScreen says "Windows protected your PC". Choose *More info → Run anyway*. Signing needs a code-signing certificate.
- **Size:** the full exe is about 66 MB, because WinForms can't be trimmed and it bundles the .NET 8 runtime. The Lite exe avoids that by using the .NET Framework 4.8 that is part of Windows. On a monitor with a different scale from the main one, the Lite window may look slightly soft (system DPI awareness).
- **No WebView2 Runtime:** on PCs without it (rare: some Windows 10 LTSC or locked-down builds), the app offers Microsoft's download page or opens the app in the browser instead.
- **Fonts:** the page asks Google Fonts for its typefaces. Offline, it falls back to system fonts.
- **Sample data only:** the building is the prototype's built-in sample.

## Building

Needs the .NET 8 SDK. The Windows app builds on Windows, or on macOS or Linux with Microsoft's SDK (Linux distribution builds of .NET leave out the Windows desktop parts).

```bash
cd portable
dotnet publish PlanSync.Desktop -c Release -r win-x64 -o dist
```

The Lite exe (needs nothing beside it):

```bash
dotnet build PlanSync.Lite -c Release
```

It appears as `PlanSync.Lite/bin/Release/net48/PlanSync-Lite.exe`. The WebView2 DLLs next to it in that folder are only build leftovers; they're already inside the exe.

The headless engine, for any OS:

```bash
dotnet publish PlanSync.Server -c Release -r linux-x64 -o out
```

The page is embedded at build time, so rebuild after changing `prototype/index.html`.

The GitHub workflow [`plansync-desktop.yml`](../.github/workflows/plansync-desktop.yml) runs on a Windows machine. It runs the bridge tests and builds both exes. It then starts each one, Lite from a folder where it sits alone, and checks that its window loads the app. Both exes are attached to each run.
