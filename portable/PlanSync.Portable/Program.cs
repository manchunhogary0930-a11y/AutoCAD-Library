using System;
using System.Globalization;
using System.IO;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading;
using PlanSync.Bridge.Protocol;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;
using PlanSync.Bridge.Testing;

namespace PlanSync.Portable
{
    internal static class Program
    {
        private const string Usage =
@"PlanSync Portable - drawings and model workspace

Usage: PlanSync.exe [options]
  --port <n>         Port for the app page (default 47810)
  --bridge-port <n>  Port of the Revit bridge (default 47811)
  --no-demo          Do not start the demo Revit; only connect to the real add-in
  --no-browser       Do not open a window; just print the address
  --delay-ms <n>     How long the demo Revit takes per request (default 600)
  --help             Show this text";

        private static int Main(string[] args)
        {
            try { return Run(args); }
            catch (Exception e)
            {
                Console.Error.WriteLine("PlanSync could not start: " + e.Message);
                PauseIfDoubleClicked();
                return 1;
            }
        }

        private static int Run(string[] args)
        {
            Console.OutputEncoding = Encoding.UTF8;
            if (OperatingSystem.IsWindows()) Console.Title = "PlanSync Portable";

            var pagePort = 47810;
            var bridgePort = BridgeOptions.DefaultPort;
            var demo = true;
            var browser = true;
            var delay = 600;
            for (var i = 0; i < args.Length; i++)
            {
                string Next() => i + 1 < args.Length ? args[++i] : throw new ArgumentException($"{args[i]} needs a value");
                switch (args[i])
                {
                    case "--port": pagePort = PortArg(Next()); break;
                    case "--bridge-port": bridgePort = PortArg(Next()); break;
                    case "--no-demo": demo = false; break;
                    case "--no-browser": browser = false; break;
                    case "--delay-ms": delay = int.Parse(Next(), CultureInfo.InvariantCulture); break;
                    case "-h": case "--help": case "/?": Console.WriteLine(Usage); return 0;
                    default: Console.Error.WriteLine($"Unknown option {args[i]}\n\n{Usage}"); return 2;
                }
            }

            // Already running? Just bring up another window on it.
            if (WebHost.IsRunningOn(pagePort))
            {
                var url0 = $"http://127.0.0.1:{pagePort}/";
                Console.WriteLine($"PlanSync Portable is already running at {url0}");
                if (browser) Browser.Open(url0);
                return 0;
            }

            Console.WriteLine("PlanSync Portable " + Version());
            Console.WriteLine(new string('-', 60));

            // Demo Revit, unless the real add-in (or something else) already has the bridge port.
            InMemoryExecutor? revit = null;
            PairingManager? pairing = null;
            BridgeServer? bridge = null;
            string? token = null;
            if (demo)
            {
                revit = new InMemoryExecutor("{3D}", "Level 1", "Site")
                {
                    Delay = TimeSpan.FromMilliseconds(delay),
                    Status = DemoStatus(false),
                };
                pairing = new PairingManager(TimeSpan.FromHours(12));
                bridge = new BridgeServer(new BridgeOptions { Port = bridgePort }, revit, pairing) { Log = Log };
                try
                {
                    bridge.Start();
                    token = pairing.TryPair(pairing.CurrentCode).Token;
                }
                catch (SocketException)
                {
                    bridge.Dispose();
                    bridge = null; revit = null; pairing = null;
                    Console.WriteLine($"Port {bridgePort} is in use, probably by Revit with the PlanSync add-in.");
                    Console.WriteLine("The app will connect to it. Pair with the code Revit shows (Add-ins > PlanSync > Connect).");
                }
            }
            var bridgeUrl = $"ws://127.0.0.1:{bridgePort}{BridgeOptions.Path}";

            using var web = new WebHost(BuildPage(bridgeUrl, token)) { Log = Log };
            try { web.Start(pagePort); }
            catch (SocketException)
            {
                web.Start(0);
                Console.WriteLine($"Port {pagePort} is in use; using {web.Port} instead.");
            }

            Console.WriteLine($"App address:   {web.Url}");
            if (bridge != null)
            {
                Console.WriteLine($"Revit:         demo (no Revit needed), {bridge.Address}");
                Console.WriteLine($"Pairing code:  {pairing!.CurrentCode}  (the app window pairs by itself; use this for other browsers)");
                pairing.CodeChanged += c => Console.WriteLine($"New pairing code: {c}");
            }
            else if (!demo)
            {
                Console.WriteLine($"Revit:         real add-in only, {bridgeUrl}");
            }
            else
            {
                Console.WriteLine($"Revit:         real add-in, {bridgeUrl}");
            }

            if (browser)
            {
                var how = Browser.Open(web.Url);
                Console.WriteLine(how.Length > 0 ? $"Opened in:     {how}" : $"Could not open a browser. Open {web.Url} yourself.");
            }
            Console.WriteLine(new string('-', 60));
            Console.WriteLine(Commands(bridge != null));
            Console.WriteLine("Close this window or type quit to stop. Nothing is installed or written to disk.");

            var quit = new ManualResetEventSlim();
            Console.CancelKeyPress += (_, e) => { e.Cancel = true; quit.Set(); };

            if (Console.IsInputRedirected)
            {
                quit.Wait();
            }
            else
            {
                while (!quit.IsSet)
                {
                    var line = Console.ReadLine();
                    if (line == null) { quit.Wait(); break; }
                    var cmd = line.Trim().ToLowerInvariant();
                    switch (cmd)
                    {
                        case "": break;
                        case "quit": case "exit": case "q": quit.Set(); break;
                        case "open": Browser.Open(web.Url); break;
                        case "code" when pairing != null: pairing.NewCode(); break;
                        case "views" when revit != null:
                        case "status" when revit != null:
                            foreach (var v in revit.Views) Console.WriteLine($"  {v.Id}  {v.Name}{(v.CreatedByBridge ? "  (made by PlanSync)" : "")}");
                            Console.WriteLine($"  browsers connected: {bridge!.ConnectionCount}, paired: {bridge.PairedCount}");
                            break;
                        case "nodoc" when revit != null:
                            revit.Status = new BridgeStatus { Revit = "Demo Revit" }; bridge!.BroadcastStatus(); Console.WriteLine("  Demo Revit: no model open"); break;
                        case "doc" when revit != null:
                            revit.Status = DemoStatus(false); bridge!.BroadcastStatus(); Console.WriteLine("  Demo Revit: model open"); break;
                        case "readonly" when revit != null:
                            revit.Status = DemoStatus(true); bridge!.BroadcastStatus(); Console.WriteLine("  Demo Revit: model open read-only"); break;
                        default: Console.WriteLine(Commands(bridge != null)); break;
                    }
                }
            }

            Console.WriteLine("Stopping...");
            bridge?.Dispose();
            return 0;
        }

        private static BridgeStatus DemoStatus(bool readOnly) => new BridgeStatus
        {
            State = BridgeStatus.Connected,
            Revit = "Demo Revit",
            Document = "Sample Tower.rvt",
            ReadOnly = readOnly,
        };

        private static string Commands(bool demo) => demo
            ? "Commands: open (new window), views, code (new pairing code), nodoc / doc / readonly (demo Revit state), quit"
            : "Commands: open (new window), quit";

        /// <summary>The embedded web app, told where the bridge is and (for the demo Revit) handed a ready token.</summary>
        internal static string BuildPage(string bridgeUrl, string? token)
        {
            using var s = typeof(Program).Assembly.GetManifestResourceStream("PlanSync.index.html")
                ?? throw new InvalidOperationException("The app page is missing from this build.");
            using var r = new StreamReader(s, Encoding.UTF8);
            var html = r.ReadToEnd();
            // Both values are plain ASCII (ws URL, base64url token), so they are safe inside a script string.
            var config = "<script>window.PLANSYNC_PORTABLE={\"bridge\":\"" + bridgeUrl + "\""
                + (token != null ? ",\"token\":\"" + token + "\"" : "") + "};</script>\n";
            var at = html.IndexOf("</head>", StringComparison.OrdinalIgnoreCase);
            return at < 0 ? config + html : html.Insert(at, config);
        }

        private static int PortArg(string v)
        {
            var p = int.Parse(v, CultureInfo.InvariantCulture);
            if (p < 1024 || p > 65535) throw new ArgumentException("Ports must be 1024 to 65535");
            return p;
        }

        private static string Version() =>
            typeof(Program).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0] ?? "";

        private static void Log(string s) => Console.WriteLine(DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) + "  " + s);

        private static void PauseIfDoubleClicked()
        {
            if (!OperatingSystem.IsWindows() || Console.IsInputRedirected) return;
            Console.Error.WriteLine("Press Enter to close.");
            Console.ReadLine();
        }
    }
}
