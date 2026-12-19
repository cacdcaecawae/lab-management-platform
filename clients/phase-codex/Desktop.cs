using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

namespace PhaseCodex
{
    static class Desktop
    {
        const string Family = "OpenAI.Codex_2p2nqsd0c76g0";

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        static extern int GetPackagesByPackageFamily(string family, ref int count, [Out] IntPtr[] names,
            ref int size, IntPtr buffer);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        static extern int GetPackagePathByFullName(string name, ref int length, StringBuilder path);

        // Only trust the registered package for this user, never an executable found via PATH.
        internal static string AppFolder()
        {
            int count = 0, size = 0;
            const int InsufficientBuffer = 122;
            if (GetPackagesByPackageFamily(Family, ref count, null, ref size, IntPtr.Zero) != InsufficientBuffer)
                return null;
            var names = new IntPtr[count];
            var buffer = Marshal.AllocHGlobal(checked(size * 2));
            try
            {
                if (GetPackagesByPackageFamily(Family, ref count, names, ref size, buffer) != 0) return null;
                foreach (var item in names.Take(count))
                {
                    var name = Marshal.PtrToStringUni(item);
                    int length = 0;
                    if (GetPackagePathByFullName(name, ref length, null) != InsufficientBuffer) continue;
                    var path = new StringBuilder(length);
                    if (GetPackagePathByFullName(name, ref length, path) != 0) continue;
                    var folder = Path.Combine(path.ToString(), "app");
                    if (File.Exists(Path.Combine(folder, "ChatGPT.exe"))) return folder;
                }
                return null;
            }
            finally { Marshal.FreeHGlobal(buffer); }
        }

        public static bool Restart()
        {
            var app = AppFolder();
            if (app == null) return false;
            var exe = Path.Combine(app, "ChatGPT.exe");
            var processes = Process.GetProcessesByName("ChatGPT");
            try
            {
                int session;
                using (var self = Process.GetCurrentProcess()) session = self.SessionId;
                var running = processes.Where(p => p.SessionId == session && !p.HasExited &&
                    String.Equals(p.MainModule.FileName, exe, StringComparison.OrdinalIgnoreCase)).ToArray();
                if (!Stop(running, 15000)) return false;
            }
            finally { foreach (var process in processes) process.Dispose(); }
            var start = new ProcessStartInfo(exe) { UseShellExecute = false, WorkingDirectory = app };
            start.EnvironmentVariables[Install.KeyName] = Environment.GetEnvironmentVariable(Install.KeyName,
                EnvironmentVariableTarget.User);
            using (var client = Process.Start(start)) return client != null;
        }

        // The user has confirmed the restart. Closing the window may only hide ChatGPT in the tray, and quitting can
        // take a while, so ask first and then end whatever is still running.
        internal static bool Stop(Process[] running, int patience)
        {
            bool asked = false;
            foreach (var process in running.Where(p => p.MainWindowHandle != IntPtr.Zero))
                asked |= process.CloseMainWindow();
            if (asked && Exited(running, patience)) return true;
            foreach (var process in running)
            {
                try { process.Kill(); }
                catch (InvalidOperationException) { } // already gone
                catch (System.ComponentModel.Win32Exception) { } // already exiting
            }
            return Exited(running, 10000);
        }

        static bool Exited(Process[] processes, int milliseconds)
        {
            var deadline = DateTime.UtcNow.AddMilliseconds(milliseconds);
            return processes.All(p => p.WaitForExit(Math.Max(0, (int)(deadline - DateTime.UtcNow).TotalMilliseconds)));
        }
    }
}
