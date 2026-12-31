using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using PlanSync.Bridge.Protocol;
using PlanSync.Bridge.Security;
using PlanSync.Bridge.Server;
using PlanSync.Bridge.Testing;

namespace PlanSync.Host
{
    public sealed class AppHostOptions
    {
        public const int DefaultPagePort = 47810;
        public int PagePort { get; set; } = DefaultPagePort;
        public int BridgePort { get; set; } = BridgeOptions.DefaultPort;
        /// <summary>Start the demo Revit when the bridge port is free.</summary>
        public bool Demo { get; set; } = true;
        public int DemoDelayMs { get; set; } = 600;
    }

    public enum DemoRevitState { ModelOpen, NoModel, ReadOnly }

    /// <summary>
    /// Everything behind the app window: the page server on 127.0.0.1 and, unless the real
    /// Revit add-in already has the bridge port, a demo Revit on it.
    /// </summary>
    public sealed class AppHost : IDisposable
    {
        public const string DemoDocument = "Sample Tower.rvt";
        private const int MaxLogLines = 1000;

        private readonly AppHostOptions _options;
        private readonly LinkedList<string> _log = new LinkedList<string>();
        private readonly object _logGate = new object();
        private WebHost? _web;
        private string? _token;

        public AppHost(AppHostOptions? options = null) => _options = options ?? new AppHostOptions();

        /// <summary>Raised for every log line, on any thread.</summary>
        public event Action<string>? LogLine;
        /// <summary>Raised when the demo Revit's pairing code changes, on any thread.</summary>
        public event Action<string>? CodeChanged;

        public string Url => _web?.Url ?? "";
        public int PagePort => _web?.Port ?? 0;
        public string BridgeUrl => $"ws://127.0.0.1:{_options.BridgePort}{BridgeOptions.Path}";
        public bool DemoRunning => Bridge != null;
        /// <summary>True when the bridge port was taken, which normally means Revit with the PlanSync add-in.</summary>
        public bool RealRevitExpected { get; private set; }
        public bool PagePortMoved { get; private set; }
        public DemoRevitState DemoState { get; private set; } = DemoRevitState.ModelOpen;

        public InMemoryExecutor? Revit { get; private set; }
        public BridgeServer? Bridge { get; private set; }
        public PairingManager? Pairing { get; private set; }
        public string? PairingCode => Pairing?.CurrentCode;

        public IReadOnlyList<string> LogHistory { get { lock (_logGate) return new List<string>(_log); } }

        public static string Version =>
            typeof(AppHost).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0] ?? "";

        public void Start()
        {
            if (_web != null) return;

            if (_options.Demo)
            {
                var revit = new InMemoryExecutor("{3D}", "Level 1", "Site") { Delay = TimeSpan.FromMilliseconds(_options.DemoDelayMs), Status = Status(DemoRevitState.ModelOpen) };
                var pairing = new PairingManager(TimeSpan.FromHours(12));
                var bridge = new BridgeServer(new BridgeOptions { Port = _options.BridgePort }, revit, pairing) { Log = Write };
                try
                {
                    bridge.Start();
                    _token = pairing.TryPair(pairing.CurrentCode).Token;
                    pairing.CodeChanged += c => CodeChanged?.Invoke(c);
                    Revit = revit; Pairing = pairing; Bridge = bridge;
                }
                catch (SocketException)
                {
                    bridge.Dispose();
                    RealRevitExpected = true;
                    Write($"Port {_options.BridgePort} is in use, probably by Revit with the PlanSync add-in. Using it instead of the demo Revit.");
                }
            }
            else RealRevitExpected = true;

            var web = new WebHost(BuildPage(BridgeUrl, _token), LoadVendorFiles());
            try { web.Start(_options.PagePort); }
            catch (SocketException)
            {
                web.Start(0);
                PagePortMoved = true;
                Write($"Port {_options.PagePort} is in use; the app page uses {web.Port} instead.");
            }
            _web = web;
            Write($"App page on {web.Url}");
        }

        public void SetDemoState(DemoRevitState state)
        {
            if (Revit == null || Bridge == null) return;
            DemoState = state;
            Revit.Status = Status(state);
            Bridge.BroadcastStatus();
            Write(state switch
            {
                DemoRevitState.NoModel => "Demo Revit: no model open",
                DemoRevitState.ReadOnly => "Demo Revit: model open read-only",
                _ => "Demo Revit: model open",
            });
        }

        public string? NewPairingCode() => Pairing?.NewCode();

        private static BridgeStatus Status(DemoRevitState state) => state == DemoRevitState.NoModel
            ? new BridgeStatus { Revit = "Demo Revit" }
            : new BridgeStatus { State = BridgeStatus.Connected, Revit = "Demo Revit", Document = DemoDocument, ReadOnly = state == DemoRevitState.ReadOnly };

        private void Write(string message)
        {
            var line = DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) + "  " + message;
            lock (_logGate)
            {
                _log.AddLast(line);
                while (_log.Count > MaxLogLines) _log.RemoveFirst();
            }
            LogLine?.Invoke(line);
        }

        /// <summary>The embedded web app, told where the bridge is and (for the demo Revit) handed a ready token.</summary>
        public static string BuildPage(string bridgeUrl, string? token)
        {
            using var s = typeof(AppHost).Assembly.GetManifestResourceStream("PlanSync.index.html")
                ?? throw new InvalidOperationException("The app page is missing from this build.");
            using var r = new StreamReader(s, Encoding.UTF8);
            var html = r.ReadToEnd();
            // Both values are plain ASCII (ws URL, base64url token), so they are safe inside a script string.
            var config = "<script>window.PLANSYNC_PORTABLE={\"bridge\":\"" + bridgeUrl + "\""
                + (token != null ? ",\"token\":\"" + token + "\"" : "") + "};</script>\n";
            var at = html.IndexOf("</head>", StringComparison.OrdinalIgnoreCase);
            return at < 0 ? config + html : html.Insert(at, config);
        }

        /// <summary>The bundled third-party files (pdf.js), from the zip embedded at build time, by served path.</summary>
        public static Dictionary<string, byte[]> LoadVendorFiles()
        {
            var files = new Dictionary<string, byte[]>(StringComparer.Ordinal);
            using var s = typeof(AppHost).Assembly.GetManifestResourceStream("PlanSync.vendor.zip");
            if (s == null) return files;
            using var zip = new ZipArchive(s, ZipArchiveMode.Read);
            foreach (var e in zip.Entries)
            {
                if (e.FullName.EndsWith("/", StringComparison.Ordinal) || e.Length == 0) continue;
                using var es = e.Open();
                using var m = new MemoryStream((int)e.Length);
                es.CopyTo(m);
                files["/vendor/" + e.FullName.Replace('\\', '/')] = m.ToArray();
            }
            return files;
        }

        public void Dispose()
        {
            Bridge?.Dispose();
            _web?.Dispose();
        }
    }
}
