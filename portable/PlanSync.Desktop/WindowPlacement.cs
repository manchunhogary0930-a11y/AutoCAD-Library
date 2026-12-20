using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace PlanSync.Desktop
{
    /// <summary>Remembers where the window was, in %LocalAppData%\PlanSync\window.txt.</summary>
    internal static class WindowPlacement
    {
        private static string FilePath => MainForm.AppData("window.txt");

        public static void Restore(Form form)
        {
            try
            {
                if (!File.Exists(FilePath)) return;
                var n = File.ReadAllText(FilePath).Split(' ').Select(p => int.Parse(p, CultureInfo.InvariantCulture)).ToArray();
                if (n.Length != 5) return;
                var r = new Rectangle(n[0], n[1], n[2], n[3]);
                if (r.Width < 400 || r.Height < 300) return;
                // Only if a good part of it is on a screen that is still there.
                if (!Screen.AllScreens.Any(s => { var i = Rectangle.Intersect(s.WorkingArea, r); return i.Width >= 200 && i.Height >= 120; })) return;
                form.StartPosition = FormStartPosition.Manual;
                form.Bounds = r;
                if (n[4] == 1) form.WindowState = FormWindowState.Maximized;
            }
            catch (Exception e) when (e is IOException || e is FormatException || e is OverflowException || e is UnauthorizedAccessException)
            {
                // Start with the default size.
            }
        }

        public static void Save(Form form, bool fullScreen)
        {
            try
            {
                var normal = form.WindowState == FormWindowState.Normal && !fullScreen;
                var r = normal ? form.Bounds : form.RestoreBounds;
                var max = form.WindowState == FormWindowState.Maximized && !fullScreen ? 1 : 0;
                Directory.CreateDirectory(Path.GetDirectoryName(FilePath)!);
                File.WriteAllText(FilePath, string.Join(" ", new[] { r.X, r.Y, r.Width, r.Height, max }.Select(v => v.ToString(CultureInfo.InvariantCulture))));
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException)
            {
                // Not worth bothering anyone about.
            }
        }
    }
}
