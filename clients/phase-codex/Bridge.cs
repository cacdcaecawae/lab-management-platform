using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace PhaseCodex
{
    sealed class Device
    {
        public string site { get; set; }
        public string cwd { get; set; }
        public string id { get; set; }
        public string token { get; set; }
        public string key { get; set; }
        public string member { get; set; }
        public string label { get; set; }
    }

    sealed class BridgeMessage
    {
        public string type { get; set; }
        public string state { get; set; }
        public string url { get; set; }
        public string member { get; set; }
        public string label { get; set; }
        public string cwd { get; set; }
        public Device device { get; set; }

        internal static readonly JavaScriptSerializer Json = new JavaScriptSerializer {
            MaxJsonLength = 32768, RecursionLimit = 6
        };

        public string Authorization(string site)
        {
            if (type != "authorize" || !Regex.IsMatch(url ?? "",
                @"\A" + Regex.Escape(site) + @"/codex#authorize=[0-9a-f]{64}\z"))
                throw new InvalidDataException();
            return url;
        }

        public string Confirmation(string site)
        {
            foreach (var text in new[] { member, label, cwd })
                if (String.IsNullOrWhiteSpace(text) || Regex.IsMatch(text, @"[\p{Cc}\p{Cf}]"))
                    throw new InvalidDataException();
            // Display names can fall back to a 150-character username, followed by that login again.
            if (member.Length > (150 + 3 + 150) * 2 || label.Length > 32 * 2 || !Path.IsPathRooted(cwd))
                throw new InvalidDataException();
            return "站点　" + site + "\n账号　" + member + "\n设备　" + label + "\n目录　" + cwd +
                "\n\n该账号可以接续此目录的任务、发起新任务和审批操作。已有任务沿用本机权限，可能直接运行命令、修改文件或访问其他目录。单次批准的命令可能在沙箱外运行。" +
                "\n\n请确认这是你的账号和工作目录。允许远程连接吗？";
        }

        public bool Matches(Device bound, string site)
        {
            return type == "confirm" && bound != null && bound.site == site && bound.cwd == cwd &&
                bound.member == member && bound.label == label && !String.IsNullOrEmpty(bound.id) &&
                !String.IsNullOrEmpty(bound.token) && !String.IsNullOrEmpty(bound.key);
        }
    }

    sealed class DeviceStore
    {
        sealed class Settings
        {
            public Device device { get; set; }
            public bool login { get; set; }
        }

        readonly string folder;
        readonly Action<bool> startup;
        public Device Bound { get; private set; }
        public bool Login { get; private set; }
        public bool Unreadable { get; private set; }

        public DeviceStore(string folder, Action<bool> startup)
        {
            this.folder = folder;
            this.startup = startup;
            if (!Directory.Exists(folder)) return;
            try
            {
                var bytes = new Edit(folder, "device.dat").Before;
                if (bytes == null) return;
                var data = ProtectedData.Unprotect(bytes, null, DataProtectionScope.CurrentUser);
                var settings = BridgeMessage.Json.Deserialize<Settings>(Encoding.UTF8.GetString(data));
                Bound = settings.device;
                Login = settings.login && Bound != null;
            }
            catch (Exception) { Unreadable = true; }
        }

        public void Save(Device device, bool login)
        {
            if (login && device == null) throw new InvalidDataException();
            Directory.CreateDirectory(folder);
            var record = new Edit(folder, "device.dat");
            byte[] next = null;
            if (device != null)
            {
                var settings = BridgeMessage.Json.Serialize(new Settings { device = device, login = login });
                next = ProtectedData.Protect(Encoding.UTF8.GetBytes(settings), null, DataProtectionScope.CurrentUser);
            }
            // An orphaned startup entry must never initiate a new authorization.
            if (login && !Login) startup(true);
            try
            {
                if (next != null || record.Before != null) record.Write(record.Before, next);
            }
            catch
            {
                if (login && !Login) startup(false);
                throw;
            }
            bool unregister = !login && (Login || Unreadable);
            Unreadable = false;
            Bound = device;
            Login = login;
            if (unregister) startup(false);
        }

        public static void Register(bool enable)
        {
            const string value = "PhaseCodexRemote";
            using (var run = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run"))
            {
                if (!enable) { run.DeleteValue(value, false); return; }
                var command = "\"" + System.Windows.Forms.Application.ExecutablePath + "\" --remote";
                if (command.Length > 260) throw new PathTooLongException();
                run.SetValue(value, command);
            }
        }
    }

    sealed class Bridge : IDisposable
    {
        readonly FileStream script;
        public readonly Process Child;

        bool stopped;

        public Bridge(string app, string site, string cwd, Device saved, string key)
        {
            if (app == null) throw new FileNotFoundException();
            var resources = Path.Combine(app, "resources");
            var codex = Path.Combine(resources, "codex.exe");
            if (!File.Exists(codex)) throw new FileNotFoundException();
            var file = Path.Combine(Path.GetTempPath(), "phase-" + Guid.NewGuid().ToString("N") + ".mjs");
            script = new FileStream(file, FileMode.CreateNew, FileAccess.Write, FileShare.Read, 4096, FileOptions.DeleteOnClose);
            try
            {
                using (var input = typeof(Bridge).Assembly.GetManifestResourceStream("phase-handoff.mjs"))
                    input.CopyTo(script);
                script.Flush(true);
                var start = new ProcessStartInfo(Path.Combine(resources, @"cua_node\bin\node.exe"), "\"" + file + "\"") {
                    UseShellExecute = false, WorkingDirectory = resources, CreateNoWindow = true,
                    RedirectStandardInput = true, RedirectStandardOutput = true,
                    StandardOutputEncoding = new UTF8Encoding(false)
                };
                foreach (var name in new[] { "NODE_OPTIONS", "NODE_PATH", "NODE_TLS_REJECT_UNAUTHORIZED" })
                    start.EnvironmentVariables.Remove(name);
                if (key == null) start.EnvironmentVariables.Remove(Install.KeyName);
                else start.EnvironmentVariables[Install.KeyName] = key;
                Child = Process.Start(start);
                Send(new { site = site, cwd = cwd, codex = codex, device = saved });
            }
            catch { Dispose(); throw; }
        }

        public void Send(object message)
        {
            var bytes = Encoding.UTF8.GetBytes(BridgeMessage.Json.Serialize(message) + "\n");
            var input = Child.StandardInput.BaseStream;
            input.Write(bytes, 0, bytes.Length);
            input.Flush();
        }

        public void Stop()
        {
            if (stopped) return;
            stopped = true;
            if (Child != null) Child.StandardInput.BaseStream.Close();
        }

        public void Dispose()
        {
            try { Stop(); }
            finally
            {
                if (Child != null) Child.Dispose();
                script.Dispose();
            }
        }
    }
}
