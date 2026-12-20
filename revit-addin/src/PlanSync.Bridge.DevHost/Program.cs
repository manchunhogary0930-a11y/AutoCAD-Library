using System;
using System.Globalization;
using System.Threading;
using PlanSync.Bridge.Protocol;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;
using PlanSync.Bridge.Testing;

// Runs the real bridge with an in-memory stand-in for Revit.
//   dotnet run --project src/PlanSync.Bridge.DevHost -- [--port 47811] [--code 123456] [--delay-ms 800]
// Type "status" to list views, "nodoc" / "doc" / "readonly" to switch the fake Revit state, "code" for a new code, "quit" to stop.

var port = BridgeOptions.DefaultPort;
string? code = null;
var delay = 800;
for (var i = 0; i < args.Length - 1; i++)
{
    if (args[i] == "--port") port = int.Parse(args[i + 1], CultureInfo.InvariantCulture);
    if (args[i] == "--code") code = args[i + 1];
    if (args[i] == "--delay-ms") delay = int.Parse(args[i + 1], CultureInfo.InvariantCulture);
}

var revit = new InMemoryExecutor("{3D}", "Level 1", "Site") { Delay = TimeSpan.FromMilliseconds(delay) };
var pairing = new PairingManager(TimeSpan.FromHours(8));
if (code != null) pairing.SetCode(code);
pairing.CodeChanged += c => Console.WriteLine($"New pairing code: {c}");

using var server = new BridgeServer(new BridgeOptions { Port = port }, revit, pairing)
{
    Log = s => Console.WriteLine(DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) + "  " + s),
};
server.Start();
Console.WriteLine($"PlanSync dev host (no Revit). Address {server.Address}");
Console.WriteLine($"Pairing code: {pairing.CurrentCode}");
Console.WriteLine("Commands: status, nodoc, doc, readonly, code, quit");

var quit = new ManualResetEventSlim();
Console.CancelKeyPress += (_, e) => { e.Cancel = true; quit.Set(); };

if (Console.IsInputRedirected)
{
    quit.Wait();
    return;
}

while (!quit.IsSet)
{
    var line = Console.ReadLine();
    if (line == null) { quit.Wait(); break; }
    switch (line.Trim())
    {
        case "quit": quit.Set(); break;
        case "code": pairing.NewCode(); break;
        case "status":
            foreach (var v in revit.Views) Console.WriteLine($"  {v.Id}  {v.Name}{(v.CreatedByBridge ? "  (PlanSync)" : "")}");
            Console.WriteLine($"  browsers: {server.ConnectionCount}, paired: {server.PairedCount}");
            break;
        case "nodoc": revit.Status = new BridgeStatus { Revit = "Dev host" }; server.BroadcastStatus(); break;
        case "doc": revit.Status = new BridgeStatus { State = BridgeStatus.Connected, Revit = "Dev host", Document = "Sample Tower.rvt" }; server.BroadcastStatus(); break;
        case "readonly": revit.Status = new BridgeStatus { State = BridgeStatus.Connected, Revit = "Dev host", Document = "Sample Tower.rvt", ReadOnly = true }; server.BroadcastStatus(); break;
        default:
            if (line.Trim().Length > 0) Console.WriteLine("Commands: status, nodoc, doc, readonly, code, quit");
            break;
    }
}
