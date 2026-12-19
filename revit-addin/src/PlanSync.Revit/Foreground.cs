using System;
using System.Runtime.InteropServices;

namespace PlanSync.Revit
{
    /// <summary>
    /// Brings Revit's window to the front. Windows only lets the program the user is working in change
    /// the foreground window, so when the browser has focus this may fail; Revit then flashes in the
    /// taskbar instead and the browser is told so.
    /// </summary>
    internal static class Foreground
    {
        private const int SwRestore = 9;
        private const uint FlashAll = 3, FlashTimerNoForeground = 12;

        [StructLayout(LayoutKind.Sequential)]
        private struct FlashInfo
        {
            public uint Size;
            public IntPtr Window;
            public uint Flags;
            public uint Count;
            public uint Timeout;
        }

        [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hWnd);
        [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr hWnd, int cmd);
        [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hWnd);
        [DllImport("user32.dll")] private static extern bool FlashWindowEx(ref FlashInfo info);

        public static bool Bring(IntPtr window)
        {
            if (window == IntPtr.Zero) return false;
            try
            {
                if (IsIconic(window)) ShowWindow(window, SwRestore);
                SetForegroundWindow(window);
                if (GetForegroundWindow() == window) return true;
                var info = new FlashInfo
                {
                    Size = (uint)Marshal.SizeOf(typeof(FlashInfo)),
                    Window = window,
                    Flags = FlashAll | FlashTimerNoForeground,
                    Count = 0,
                    Timeout = 0,
                };
                FlashWindowEx(ref info);
            }
            catch (Exception)
            {
                // Not fatal: the view is open either way.
            }
            return false;
        }
    }
}
