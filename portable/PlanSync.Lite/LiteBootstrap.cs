using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

namespace PlanSync.Desktop
{
    /// <summary>
    /// PlanSync Lite carries the WebView2 libraries inside the exe, so it stays one small file.
    /// The managed ones load straight from memory; the native loader has to be a file, so it is
    /// written once to %LocalAppData%\PlanSync\lite\.
    /// </summary>
    internal static class LiteBootstrap
    {
        private static readonly Dictionary<string, Assembly> Loaded = new Dictionary<string, Assembly>(StringComparer.OrdinalIgnoreCase);

        public static void Install()
        {
            AppDomain.CurrentDomain.AssemblyResolve += (_, e) =>
            {
                var name = new AssemblyName(e.Name).Name;
                if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms") return null;
                lock (Loaded)
                {
                    if (Loaded.TryGetValue(name, out var done)) return done;
                    var bytes = Resource("lib." + name + ".dll");
                    if (bytes == null) return null;
                    var asm = Assembly.Load(bytes);
                    Loaded[name] = asm;
                    return asm;
                }
            };
        }

        /// <summary>Writes WebView2Loader.dll for this CPU (if not there yet) and returns its folder.</summary>
        public static string ExtractLoader()
        {
            var arch = RuntimeInformation.ProcessArchitecture switch
            {
                Architecture.X86 => "x86",
                Architecture.Arm64 => "arm64",
                _ => "x64",
            };
            var bytes = Resource($"native.{arch}.WebView2Loader.dll")
                ?? throw new InvalidOperationException("WebView2Loader.dll for " + arch + " is missing from this build.");
            var version = typeof(LiteBootstrap).Assembly.GetName().Version?.ToString() ?? "0";
            var dir = MainForm.AppData(Path.Combine("lite", version + "-" + arch + "-" + bytes.Length));
            var path = Path.Combine(dir, "WebView2Loader.dll");
            if (!File.Exists(path) || new FileInfo(path).Length != bytes.Length)
            {
                Directory.CreateDirectory(dir);
                var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
                File.WriteAllBytes(tmp, bytes);
                try { File.Move(tmp, path); }
                catch (IOException) { File.Delete(tmp); } // another copy of the app wrote it first
            }
            return dir;
        }

        private static byte[]? Resource(string name)
        {
            using var s = typeof(LiteBootstrap).Assembly.GetManifestResourceStream(name);
            if (s == null) return null;
            using var m = new MemoryStream();
            s.CopyTo(m);
            return m.ToArray();
        }
    }
}
