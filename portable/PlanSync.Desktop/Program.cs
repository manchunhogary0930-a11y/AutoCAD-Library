using System;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using PlanSync.Host;

namespace PlanSync.Desktop
{
    internal static class Program
    {
        private const string Usage =
@"PlanSync.exe [--port <n>] [--bridge-port <n>] [--no-demo] [--delay-ms <n>]

  --port         Port for the app page on this PC (default 47810)
  --bridge-port  Port of the Revit bridge (default 47811)
  --no-demo      Never start the demo Revit; only use the real Revit add-in
  --delay-ms     How long the demo Revit takes per request (default 600)";

        [STAThread]
        private static int Main(string[] args)
        {
            ApplicationConfiguration.Initialize();

            AppHostOptions options;
            try { options = ParseArgs(args); }
            catch (Exception e) when (e is ArgumentException || e is FormatException || e is OverflowException)
            {
                MessageBox.Show(e.Message + "\n\n" + Usage, "PlanSync", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 2;
            }

            // One window per user: a second start brings the first one forward.
            using var single = new Mutex(true, @"Local\PlanSync.Desktop.SingleInstance", out var first);
            if (!first)
            {
                BringOtherInstanceForward();
                return 0;
            }

            Application.Run(new MainForm(options));
            return 0;
        }

        private static AppHostOptions ParseArgs(string[] args)
        {
            var o = new AppHostOptions();
            for (var i = 0; i < args.Length; i++)
            {
                string Next() => i + 1 < args.Length ? args[++i] : throw new ArgumentException($"{args[i]} needs a value.");
                switch (args[i])
                {
                    case "--port": o.PagePort = Port(Next()); break;
                    case "--bridge-port": o.BridgePort = Port(Next()); break;
                    case "--no-demo": o.Demo = false; break;
                    case "--delay-ms": o.DemoDelayMs = int.Parse(Next(), CultureInfo.InvariantCulture); break;
                    default: throw new ArgumentException($"Unknown option {args[i]}.");
                }
            }
            return o;
        }

        private static int Port(string v)
        {
            var p = int.Parse(v, CultureInfo.InvariantCulture);
            if (p < 1024 || p > 65535) throw new ArgumentException("Ports must be 1024 to 65535.");
            return p;
        }

        private static void BringOtherInstanceForward()
        {
            using var me = Process.GetCurrentProcess();
            foreach (var p in Process.GetProcessesByName(me.ProcessName))
            {
                using (p)
                {
                    if (p.Id == me.Id || p.MainWindowHandle == IntPtr.Zero) continue;
                    if (IsIconic(p.MainWindowHandle)) ShowWindow(p.MainWindowHandle, SwRestore);
                    SetForegroundWindow(p.MainWindowHandle);
                    return;
                }
            }
        }

        private const int SwRestore = 9;
        [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hWnd);
        [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
        [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hWnd);
    }
}
