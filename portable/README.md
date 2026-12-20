# PlanSync Portable

One Windows `.exe` for reviewing PlanSync. Copy it anywhere and double-click it. There is no installer, and it needs no .NET, no Revit and no internet.

Download: [`dist/PlanSync.exe`](dist/PlanSync.exe) (about 11 MB, Windows 10 or 11, 64-bit).

## What happens when you open it

1. A small console window opens. It shows the app address, the Revit mode and the commands you can type.
2. The app opens in its own window. It uses Microsoft Edge's app mode (no tabs or address bar), or Chrome, or your default browser.
3. **Send to Revit** is already connected to a **demo Revit** inside the exe. Create view, Open, Undo and Redo all work, and the console logs each request as Revit would get it.
4. If Revit is already running with the PlanSync add-in (see [`revit-addin/`](../revit-addin/README.md)), there is no demo. The app talks to the real Revit instead, and you pair once with the code Revit shows.

Close the console window, or type `quit`, to stop it.

### Console commands

| Command | What it does |
|---|---|
| `open` | Opens another app window |
| `views` | Lists the demo Revit's views, including the ones PlanSync made |
| `nodoc`, `doc`, `readonly` | Makes the demo Revit act as if no model is open, a model is open, or the model is read-only, so you can see how the app reacts |
| `code` | Makes a new pairing code, for pairing another browser by hand |
| `quit` | Stops the app |

### Options

```
PlanSync.exe --port 47810 --bridge-port 47811 --no-demo --no-browser --delay-ms 600
```

| Option | Default | Use |
|---|---|---|
| `--port` | 47810 | Port for the app page. If it's taken, the app picks a free one. |
| `--bridge-port` | 47811 | Port of the Revit bridge. It must match the add-in's `bridge.json`. |
| `--no-demo` | off | Never start the demo Revit; only use the real add-in |
| `--no-browser` | off | Only print the address |
| `--delay-ms` | 600 | How long the demo Revit takes per request |

If you open the exe while it's already running, it only opens another window on the running copy.

## Design notes for review

**Why one exe with a browser window.** The app is a single web page. A small, self-contained .NET 8 program serves that page on `127.0.0.1` and opens Edge in app mode. Every Windows 10 and 11 PC has Edge, so the exe stays about 11 MB and needs nothing installed. The alternatives were Electron (about 150 MB) and WebView2 inside WinForms (about 60 MB, and it can't be tested without Windows). Edge app mode looks the same as those to a reviewer.

**What's inside.**

| Part | Source |
|---|---|
| The web app, embedded as a resource | [`prototype/index.html`](../prototype/index.html) |
| The Revit bridge (WebSocket server, pairing, protocol), the same code the Revit add-in uses | [`revit-addin/src/PlanSync.Bridge.Core`](../revit-addin/src/PlanSync.Bridge.Core) |
| The demo Revit (in-memory views, same error rules) | `PlanSync.Bridge.Core/Testing/InMemoryExecutor.cs` |
| Page server, browser launch, console | [`PlanSync.Portable/`](PlanSync.Portable) |

**How the page finds Revit.** Before serving the page, the exe adds one line to it: `window.PLANSYNC_PORTABLE = { bridge, token }`. With the demo Revit, the exe pairs itself and hands the page a ready token, so the reviewer never sees a pairing code. With the real add-in, no token is given and the reviewer pairs once. Opened outside the exe, the page behaves exactly as before.

**Safety.**
- Both ports listen on `127.0.0.1` only, so other computers can't reach them.
- The page server answers only requests whose Host is this computer. This blocks DNS-rebinding pages.
- The page server only answers `GET`/`HEAD` for the one page, and never reads or writes files.
- The demo token lives only in memory and ends when the exe closes.
- The exe writes nothing to disk. The browser keeps the app's own settings, such as the token and saved views, in its local storage for `127.0.0.1:47810`.

**Known limits.**
- **Unsigned:** the exe isn't code-signed, so Windows SmartScreen will say "Windows protected your PC". Choose *More info → Run anyway*. Signing needs a code-signing certificate.
- **Windows build not run on Windows:** the exe was built on Linux. The same code was tested here as a Linux build: the app pairs by itself; create, open, undo and reload work; another copy hands over to the running one; the real-add-in mode works; requests from other hosts get 403 and POSTs get 405. Edge app mode and the console on Windows were not seen running.
- **Fonts:** the page asks Google Fonts for its typefaces. Offline, it falls back to system fonts.
- **Sample data only:** the building is the prototype's built-in sample. No real models are loaded.

## Building

Needs the .NET 8 SDK on Windows, macOS or Linux.

```bash
cd portable
dotnet publish PlanSync.Portable -c Release -r win-x64 -o dist
```

`-r linux-x64` or `-r osx-arm64` build the same app for those systems. The page is embedded at build time, so rebuild after changing `prototype/index.html`.
