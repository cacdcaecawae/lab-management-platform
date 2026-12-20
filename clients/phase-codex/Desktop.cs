using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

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

        [DllImport("advapi32.dll", SetLastError = true)]
        static extern bool OpenProcessToken(IntPtr process, uint rights, out SafeAccessTokenHandle token);

        // "Run as another user" can put a different user's ChatGPT in the same Windows session.
        internal static bool SameUser(Process process)
        {
            SafeAccessTokenHandle token;
            const uint TokenQuery = 8;
            if (!OpenProcessToken(process.Handle, TokenQuery, out token)) return false;
            using (token)
            using (var owner = new WindowsIdentity(token.DangerousGetHandle()))
            using (var self = WindowsIdentity.GetCurrent())
                return owner.User == self.User;
        }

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

        internal const string ServerVariable = "CODEX_APP_SERVER_WS_URL";

        internal static bool LocalEndpoint(string address)
        {
            var match = Regex.Match(address ?? "", @"\Aws://127\.0\.0\.1:([1-9][0-9]{3,4})/[A-Za-z0-9_-]{43}\z");
            int port;
            return match.Success && Int32.TryParse(match.Groups[1].Value, out port) && port >= 1024 && port <= 65535;
        }

        internal static ProcessStartInfo StartInfo(string app, string address, string key)
        {
            if (address != null && !LocalEndpoint(address)) throw new InvalidDataException();
            var start = new ProcessStartInfo(Path.Combine(app, "ChatGPT.exe")) {
                UseShellExecute = false, WorkingDirectory = app
            };
            // Never inherit another launcher's endpoint, even on a regular restart.
            start.EnvironmentVariables.Remove(ServerVariable);
            if (address != null) start.EnvironmentVariables[ServerVariable] = address;
            start.EnvironmentVariables.Remove(Install.KeyName);
            if (key != null) start.EnvironmentVariables[Install.KeyName] = key;
            return start;
        }

        public static bool Restart(string address, Func<bool> ready)
        {
            var app = AppFolder();
            if (app == null) return false;
            var start = StartInfo(app, address, Environment.GetEnvironmentVariable(Install.KeyName,
                EnvironmentVariableTarget.User));
            var exe = start.FileName;
            var processes = Process.GetProcessesByName("ChatGPT");
            try
            {
                int session;
                using (var self = Process.GetCurrentProcess()) session = self.SessionId;
                var running = processes.Where(p => p.SessionId == session && !p.HasExited &&
                    String.Equals(p.MainModule.FileName, exe, StringComparison.OrdinalIgnoreCase) && SameUser(p)).ToArray();
                if (!ready() || !Stop(running, 15000, ready)) return false;
            }
            finally { foreach (var process in processes) process.Dispose(); }
            // The bridge can disappear while the previous desktop is quitting.
            if (!ready()) return false;
            using (var client = Process.Start(start)) return client != null;
        }

        // The user has confirmed the restart. Ask the window to close first. ChatGPT usually only hides in the tray,
        // so once no window is left and it still runs after a short grace, end it instead of waiting out the patience.
        internal static bool Stop(Process[] running, int patience, Func<bool> ready = null, int grace = 2000)
        {
            bool asked = false;
            foreach (var process in running.Where(p => p.MainWindowHandle != IntPtr.Zero))
                asked |= process.CloseMainWindow();
            if (asked && Closed(running, patience, grace)) return true;
            if (ready != null && !ready()) return false;
            foreach (var process in running)
            {
                try { process.Kill(); }
                catch (InvalidOperationException) { } // already gone
                catch (System.ComponentModel.Win32Exception) { } // already exiting
            }
            return Exited(running, 10000);
        }

        // False at the deadline, or once every remaining process has shown no window for the whole grace.
        static bool Closed(Process[] processes, int patience, int grace)
        {
            var deadline = DateTime.UtcNow.AddMilliseconds(patience);
            var shown = DateTime.UtcNow;
            while (!processes.All(p => p.HasExited))
            {
                var now = DateTime.UtcNow;
                if (processes.Any(Visible)) shown = now;
                else if ((now - shown).TotalMilliseconds >= grace) return false;
                if (now >= deadline) return false;
                System.Threading.Thread.Sleep(100);
            }
            return true;
        }

        // .NET only reports a main window while it is visible: a window hidden in the tray reads as none.
        static bool Visible(Process process)
        {
            try
            {
                process.Refresh();
                return !process.HasExited && process.MainWindowHandle != IntPtr.Zero;
            }
            catch (InvalidOperationException) { return false; }
        }

        static bool Exited(Process[] processes, int milliseconds)
        {
            var deadline = DateTime.UtcNow.AddMilliseconds(milliseconds);
            return processes.All(p => p.WaitForExit(Math.Max(0, (int)(deadline - DateTime.UtcNow).TotalMilliseconds)));
        }
    }
}
