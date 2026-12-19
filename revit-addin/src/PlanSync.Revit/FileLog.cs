using System;
using System.Globalization;
using System.IO;

namespace PlanSync.Revit
{
    /// <summary>Appends to %AppData%\PlanSync\bridge.log, keeping one older file when it passes 1 MB.</summary>
    internal sealed class FileLog
    {
        private const long MaxBytes = 1024 * 1024;
        private readonly object _gate = new object();

        public string Path { get; }

        public FileLog(string path)
        {
            Path = path;
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(path)!);
        }

        public void Write(string message)
        {
            try
            {
                lock (_gate)
                {
                    var info = new FileInfo(Path);
                    if (info.Exists && info.Length > MaxBytes)
                    {
                        var old = Path + ".1";
                        if (File.Exists(old)) File.Delete(old);
                        File.Move(Path, old);
                    }
                    File.AppendAllText(Path, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) + "  " + message + Environment.NewLine);
                }
            }
            catch (IOException)
            {
                // Logging must never break Revit.
            }
            catch (UnauthorizedAccessException)
            {
            }
        }
    }
}
