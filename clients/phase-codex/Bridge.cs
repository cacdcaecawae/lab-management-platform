using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace PhaseCodex
{
    sealed class Device
    {
        public bool history { get; set; }
        public bool permissionChanges { get; set; }
        public bool threadFiles { get; set; }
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
        public const string FileScope = "允许此账号预览和下载对话工作目录内，Codex 修改或在回答中链接的文档、图片和文本文件。";
        public const string PermissionScope = "允许此账号从网页更改每条对话的权限，包括选择完全访问。完全访问可执行命令、读写本机文件和访问网络，无需逐次批准。";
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
            return "站点　" + site + "\n账号　" + member + "\n设备　" + label + "\n新对话默认位置　" + cwd +
                "\n\n该账号可以查看和继续本机当前用户的全部 Codex 对话，包括个人订阅的历史，还能新建对话和审批操作。" +
                "已有任务沿用本机权限，可能执行命令、修改文件。单次批准的命令可能在沙箱外运行。" +
                "\n" + PermissionScope + "\n" + FileScope +
                "\n\n请核对账号。允许远程连接吗？";
        }

        public bool Matches(Device bound, string site)
        {
            return type == "confirm" && bound != null && bound.history && bound.site == site && bound.cwd == cwd &&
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
                // A directory-only authorization cannot grant access to history, even at login.
                if (settings.device != null && !settings.device.history)
                {
                    Unreadable = true;
                    if (settings.login) startup(false);
                    return;
                }
                Bound = settings.device;
                Login = settings.login && Bound != null;
            }
            catch (Exception) { Unreadable = true; }
        }

        public void Save(Device device, bool login)
        {
            if ((login && device == null) || (device != null && !device.history)) throw new InvalidDataException();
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

    // A ready local listener, a connected desktop and an online site are three independent states.
    sealed class DesktopLink
    {
        public string Address { get; private set; }
        public bool Connected { get; private set; }
        public int Connections { get; private set; }
        public bool Failed { get; private set; }
        public bool RefreshRequired { get; set; }

        public void Update(BridgeMessage message)
        {
            if (Failed) return;
            if (message.state == "ready" && Address == null && Desktop.LocalEndpoint(message.url))
            {
                Address = message.url;
                return;
            }
            if (Address != null && message.url == null &&
                (message.state == "connected" || message.state == "disconnected"))
            {
                if (!Connected && message.state == "connected") Connections++;
                Connected = message.state == "connected";
                return;
            }
            // Never reuse a stale endpoint after an error or unexpected message.
            Address = null;
            Connected = false;
            Failed = true;
        }
    }

    interface IBridge : IDisposable
    {
        DesktopLink DesktopLink { get; }
        bool HasExited { get; }
        Task<string> ReadLineAsync();
        void Send(object message);
        void Stop();
    }

    sealed class Bridge : IBridge
    {
        readonly FileStream script;
        public readonly Process Child;
        public DesktopLink DesktopLink { get; private set; }
        public bool HasExited { get { return Child.HasExited; } }
        public Task<string> ReadLineAsync() { return Child.StandardOutput.ReadLineAsync(); }

        bool stopped;

        public Bridge(string app, string site, string cwd, Device saved, string key)
        {
            DesktopLink = new DesktopLink();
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
                foreach (var name in new[] { "NODE_OPTIONS", "NODE_PATH", "NODE_TLS_REJECT_UNAUTHORIZED",
                    "NODE_USE_ENV_PROXY", Desktop.ServerVariable })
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
