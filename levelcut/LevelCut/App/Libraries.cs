using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;

namespace LevelCut.App
{
    /// <summary>Loads the libraries packed inside the exe. Only the small native WebView2 loader has to become a file.</summary>
    internal static class Libraries
    {
        private static readonly Dictionary<string, Assembly?> Loaded = new Dictionary<string, Assembly?>(StringComparer.OrdinalIgnoreCase);

        public static void Install() => AppDomain.CurrentDomain.AssemblyResolve += (_, e) =>
        {
            // By name only: this also stands in for the version redirects an .exe.config would hold.
            var name = new AssemblyName(e.Name).Name;
            lock (Loaded)
            {
                if (Loaded.TryGetValue(name, out var a)) return a;
                var bytes = Unpack("lib." + name + ".dll");
                return Loaded[name] = bytes == null ? null : Assembly.Load(bytes);
            }
        };

        public static string LoaderFolder(string appData)
        {
            var arch = RuntimeInformation.ProcessArchitecture switch { Architecture.X86 => "x86", Architecture.Arm64 => "arm64", _ => "x64" };
            var bytes = Unpack("native." + arch) ?? throw new InvalidOperationException("The WebView2 loader for " + arch + " is missing from this build.");
            var dir = Path.Combine(appData, "loader", arch + "-" + bytes.Length);
            var path = Path.Combine(dir, "WebView2Loader.dll");
            if (!File.Exists(path) || new FileInfo(path).Length != bytes.Length)
            {
                Directory.CreateDirectory(dir);
                var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
                File.WriteAllBytes(tmp, bytes);
                try { File.Move(tmp, path); } catch (IOException) { File.Delete(tmp); } // another copy got there first
            }
            return dir;
        }

        private static byte[]? Unpack(string name)
        {
            using var s = typeof(Libraries).Assembly.GetManifestResourceStream(name + ".gz");
            if (s == null) return null;
            using var z = new GZipStream(s, CompressionMode.Decompress);
            using var m = new MemoryStream();
            z.CopyTo(m);
            return m.ToArray();
        }
    }
}
