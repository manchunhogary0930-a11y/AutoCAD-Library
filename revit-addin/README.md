# PlanSync Revit add-in

Lets the PlanSync web app create, open and delete perspective 3D views in the Revit project you have open. The browser sends its camera, and Revit makes a view with the same eye point and direction.

```
Browser (PlanSync)  ── ws://127.0.0.1:47811/plansync ──►  PlanSync.Revit.dll inside Revit
  hello / createView / openView / deleteView               ExternalEvent → Transaction → View3D.CreatePerspective
  ◄── replies, warnings, status pushes ───────────────────
```

| Folder | What it is |
|---|---|
| `src/PlanSync.Bridge.Core` | WebSocket server, pairing, message handling, camera maths. Plain .NET Standard 2.0 with no packages, no Revit. |
| `src/PlanSync.Revit` | The add-in: ribbon button, main-thread executor, the Revit API calls. Compiles the core sources into one DLL. |
| `src/PlanSync.Bridge.DevHost` | The real bridge with a fake in-memory Revit, for working on the web app without Revit. |
| `tests/PlanSync.Bridge.Tests` | 78 tests: JSON, camera maths, naming, pairing, origins, and real WebSocket sessions. |

## Install (Windows)

Needs the [.NET 8 SDK](https://dotnet.microsoft.com/download) to build. Revit itself does not need to be installed to build.

```powershell
.\install.ps1 -RevitVersion 2024
```

The script builds the add-in and copies it for your user only:

- `%AppData%\Autodesk\Revit\Addins\2024\PlanSync.addin`
- `%AppData%\Autodesk\Revit\Addins\2024\PlanSync\PlanSync.Revit.dll`

Use `-RevitVersion 2025` or `2026` for those versions. To remove it, run `.\install.ps1 -RevitVersion 2024 -Uninstall`.

Start Revit and choose **Always Load** when Revit asks about the unsigned add-in.

## Use

1. Open a project in Revit.
2. Go to **Add-Ins › PlanSync › Connect**. The bridge starts and Revit shows a six-digit pairing code. The code lasts 10 minutes.
3. In the web app, open **Send to Revit › More options**, set **Connection** to **Local Revit add-in**, and enter the code.
4. Press **Create 3D view**. The view appears in Revit's Project Browser under 3D Views, named like `IM-SAMPLE-1219-01`.
5. **Open in Revit** makes it the active view. **Undo** in the web app deletes it. Ctrl+Z in Revit also works, because each change is one Revit transaction.

A browser only needs the code once per Revit session; it keeps a token after that. **Disconnect browsers** in the same dialog stops the bridge and forgets every paired browser.

## Settings

Optional file `%AppData%\PlanSync\bridge.json`:

```json
{
  "port": 47811,
  "allowedOrigins": ["https://plansync.example.com"],
  "allowNullOrigin": true,
  "allowLoopbackOrigins": true,
  "autoStart": false,
  "pairingCodeMinutes": 10,
  "requestTimeoutSeconds": 30
}
```

- `allowedOrigins` lists the web addresses of the real PlanSync web app once it is hosted.
- `allowNullOrigin` lets pages opened from a file (like `prototype/index.html`) connect. Set it to `false` once the app has a real address.
- `autoStart` starts the bridge with Revit instead of waiting for the Connect button.

The log is at `%AppData%\PlanSync\bridge.log`.

## Security

- The server listens on `127.0.0.1` only, so other computers cannot reach it. Binding to loopback also means Windows asks for no firewall exception or admin rights.
- The handshake refuses any `Host` header that is not `localhost` or `127.0.0.1`. That blocks DNS-rebinding pages.
- It refuses any browser `Origin` that is not allowed. Browsers always send `Origin`, so other websites are stopped before pairing.
- Every request needs pairing first. Codes expire after 10 minutes. Five wrong codes lock pairing for 30 seconds and replace the code.
- Undo can only delete views that the bridge itself made in this Revit session, in the same project.

## Develop without Revit

```bash
dotnet test                                                    # all tests
dotnet run --project src/PlanSync.Bridge.DevHost -- --code 123456
```

Then open `prototype/index.html`, choose **Local Revit add-in**, and pair with `123456`. Type `nodoc`, `readonly` or `doc` in the dev host to see how the web app reacts.

## Build for each Revit version

```bash
dotnet build src/PlanSync.Revit -c Release -p:RevitVersion=2024   # .NET Framework 4.8
dotnet build src/PlanSync.Revit -c Release -p:RevitVersion=2025   # .NET 8
dotnet build src/PlanSync.Revit -c Release -p:RevitVersion=2026   # .NET 8
```

The Revit API comes from the reference-only `Nice3point.Revit.Api.*` NuGet packages, so this also builds on Linux and macOS.

## Not yet checked inside Revit

All three builds compile, and the bridge is tested end to end with the dev host and a browser. The parts that only run inside Revit have not been run in Revit yet:

| Part | What to check |
|---|---|
| View creation | The view's eye and direction match the web camera. Check with a known point, e.g. a camera at 1.6 m above Level 1 looking at a grid line. |
| Field of view | Not applied yet. The view keeps Revit's default perspective framing, and the reply says so in its warnings. Revit sets a perspective view's angle through its crop region, and the right formula needs testing in Revit. |
| Far clip | The add-in turns far clipping off so the whole model shows. Confirm the parameter is writable on new perspective views. |
| Shared coordinates | `"basis": "shared"` works out the transform's direction from the survey point. Check this on a project with a moved survey point. |
| Open in Revit | When the browser has focus, Windows may refuse to bring Revit to the front. Revit then flashes in the taskbar and the reply has `"foreground": false`. |
| Status updates | Opening, closing and switching projects should update the web app's badge. |
