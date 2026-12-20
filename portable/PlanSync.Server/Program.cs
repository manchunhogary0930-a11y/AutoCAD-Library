using System;
using System.Globalization;
using System.Text;
using System.Threading;
using PlanSync.Host;

namespace PlanSync.Server
{
    internal static class Program
    {
        private const string Usage =
@"plansync-server - PlanSync without a window (macOS, Linux, tests)

Usage: plansync-server [options]
  --port <n>         Port for the app page (default 47810)
  --bridge-port <n>  Port of the Revit bridge (default 47811)
  --no-demo          Do not start the demo Revit; only connect to the real add-in
  --no-browser       Do not open a browser; just print the address
  --delay-ms <n>     How long the demo Revit takes per request (default 600)
  --help             Show this text";

        private static int Main(string[] args)
        {
            Console.OutputEncoding = Encoding.UTF8;
            var options = new AppHostOptions();
            var browser = true;
            try
            {
                for (var i = 0; i < args.Length; i++)
                {
                    string Next() => i + 1 < args.Length ? args[++i] : throw new ArgumentException($"{args[i]} needs a value");
                    switch (args[i])
                    {
                        case "--port": options.PagePort = PortArg(Next()); break;
                        case "--bridge-port": options.BridgePort = PortArg(Next()); break;
                        case "--no-demo": options.Demo = false; break;
                        case "--no-browser": browser = false; break;
                        case "--delay-ms": options.DemoDelayMs = int.Parse(Next(), CultureInfo.InvariantCulture); break;
                        case "-h": case "--help": Console.WriteLine(Usage); return 0;
                        default: Console.Error.WriteLine($"Unknown option {args[i]}\n\n{Usage}"); return 2;
                    }
                }
            }
            catch (Exception e) when (e is ArgumentException || e is FormatException || e is OverflowException)
            {
                Console.Error.WriteLine(e.Message);
                return 2;
            }

            if (WebHost.IsRunningOn(options.PagePort))
            {
                var url0 = $"http://127.0.0.1:{options.PagePort}/";
                Console.WriteLine($"PlanSync is already running at {url0}");
                if (browser) Browser.Open(url0);
                return 0;
            }

            using var host = new AppHost(options);
            host.LogLine += Console.WriteLine;
            host.CodeChanged += c => Console.WriteLine($"New pairing code: {c}");
            Console.WriteLine("PlanSync server " + AppHost.Version);
            host.Start();

            Console.WriteLine($"App address:   {host.Url}");
            if (host.DemoRunning)
                Console.WriteLine($"Revit:         demo, {host.BridgeUrl}\nPairing code:  {host.PairingCode}  (the app pairs by itself; use this for other browsers)");
            else
                Console.WriteLine($"Revit:         real add-in, {host.BridgeUrl}");
            if (browser && Browser.Open(host.Url).Length == 0) Console.WriteLine($"Could not open a browser. Open {host.Url} yourself.");
            Console.WriteLine(Commands(host.DemoRunning));

            var quit = new ManualResetEventSlim();
            Console.CancelKeyPress += (_, e) => { e.Cancel = true; quit.Set(); };
            if (Console.IsInputRedirected) { quit.Wait(); return 0; }

            while (!quit.IsSet)
            {
                var line = Console.ReadLine();
                if (line == null) { quit.Wait(); break; }
                var demo = host.DemoRunning;
                switch (line.Trim().ToLowerInvariant())
                {
                    case "": break;
                    case "quit": case "exit": case "q": quit.Set(); break;
                    case "open": Browser.Open(host.Url); break;
                    case "code" when demo: host.NewPairingCode(); break;
                    case "views" when demo:
                        foreach (var v in host.Revit!.Views) Console.WriteLine($"  {v.Id}  {v.Name}{(v.CreatedByBridge ? "  (made by PlanSync)" : "")}");
                        break;
                    case "nodoc" when demo: host.SetDemoState(DemoRevitState.NoModel); break;
                    case "doc" when demo: host.SetDemoState(DemoRevitState.ModelOpen); break;
                    case "readonly" when demo: host.SetDemoState(DemoRevitState.ReadOnly); break;
                    default: Console.WriteLine(Commands(demo)); break;
                }
            }
            return 0;
        }

        private static string Commands(bool demo) => demo
            ? "Commands: open, views, code, nodoc / doc / readonly, quit"
            : "Commands: open, quit";

        private static int PortArg(string v)
        {
            var p = int.Parse(v, CultureInfo.InvariantCulture);
            if (p < 1024 || p > 65535) throw new ArgumentException("Ports must be 1024 to 65535");
            return p;
        }
    }
}
