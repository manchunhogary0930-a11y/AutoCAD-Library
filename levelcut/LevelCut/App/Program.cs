using System;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace LevelCut.App
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            Libraries.Install(); // before anything that touches a packed library is compiled
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            return Start(args);
        }

        /// <summary>
        /// LevelCut.exe [drawing.dwg]. For the build's own check: LevelCut.exe --check drawing outFolder opens the
        /// drawing, cuts it, exports every format, saves a picture of the window, and exits with 0 if all went well.
        /// </summary>
        private static int Start(string[] args)
        {
            string? check = null;
            if (args.Length == 3 && args[0] == "--check") { check = Path.GetFullPath(args[2]); args = new[] { args[1] }; }
            var file = args.FirstOrDefault(a => !a.StartsWith("-", StringComparison.Ordinal));
            using var form = new MainForm(file == null ? null : Path.GetFullPath(file), check);
            Application.Run(form);
            return form.ExitCode;
        }
    }
}
