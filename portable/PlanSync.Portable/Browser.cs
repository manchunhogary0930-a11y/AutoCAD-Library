using System;
using System.ComponentModel;
using System.Diagnostics;

namespace PlanSync.Portable
{
    /// <summary>Opens the app in its own window where it can (Edge or Chrome app mode), else in the default browser.</summary>
    internal static class Browser
    {
        public static string Open(string url)
        {
            if (OperatingSystem.IsWindows())
            {
                // Edge ships with Windows 10 and 11; --app gives a plain window without tabs or address bar.
                foreach (var exe in new[] { "msedge", "chrome" })
                    if (TryStart(exe, "--app=" + url)) return exe == "msedge" ? "Microsoft Edge (app window)" : "Google Chrome (app window)";
                if (TryStart(url, null)) return "default browser";
            }
            else if (OperatingSystem.IsMacOS())
            {
                if (TryStart("open", url, shell: false)) return "default browser";
            }
            else if (TryStart("xdg-open", url, shell: false)) return "default browser";
            return "";
        }

        private static bool TryStart(string file, string? args, bool shell = true)
        {
            try
            {
                var psi = new ProcessStartInfo(file) { UseShellExecute = shell };
                if (args != null) psi.Arguments = args;
                using var p = Process.Start(psi);
                return true;
            }
            catch (Win32Exception) { return false; }
            catch (InvalidOperationException) { return false; }
        }
    }
}
