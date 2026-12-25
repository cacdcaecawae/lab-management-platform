using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Principal;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;

namespace PhaseCodex
{
    static class Tests
    {
        static void Check(bool condition, string message)
        {
            if (!condition) throw new Exception(message);
        }

        static void Refused(Action action)
        {
            try { action(); }
            catch (InvalidDataException) { return; }
            throw new Exception("unsafe operation was accepted");
        }

        const string Site = "https://phase.invalid";
        static string SampleKey() { return Guid.NewGuid().ToString("N") + "test_sample"; }

        static void Run(string root, string binary)
        {
            var app = System.Reflection.Assembly.ReflectionOnlyLoadFrom(binary);
            using (var icon = System.Drawing.Icon.ExtractAssociatedIcon(binary))
                Check(icon != null && icon.Width >= 16, "missing Windows icon");
            Check(app.GetManifestResourceNames().Contains("Assistant.xaml"), "missing embedded assistant layout");
            Check(!app.GetReferencedAssemblies().Any(a => a.Name == "Tomlyn"), "external parser binding");
            Check(app.GetCustomAttributesData().Any(a => a.AttributeType == typeof(System.Runtime.Versioning.TargetFrameworkAttribute) &&
                (string)a.ConstructorArguments[0].Value == ".NETFramework,Version=v4.8"), "missing target framework");
            var home = Directory.CreateDirectory(Path.Combine(root, "测试 用户")).FullName;
            Check(Program.UsesDefaultHome(null, home) && Program.UsesDefaultHome(home + "\\", home), "default home");
            Check(!Program.UsesDefaultHome("home", home) && !Program.UsesDefaultHome(".", home), "relative home");
            var config = Path.Combine(home, "config.toml");
            var personal = Path.Combine(home, "auth.json");
            var before = "# 用户配置\r\nmodel_provider = \"personal\"\r\n[model_providers.personal]\r\nname = \"other\"";
            File.WriteAllText(config, before, new UTF8Encoding(true));
            var original = File.ReadAllBytes(config);
            File.WriteAllText(personal, "untouched");
            var key = SampleKey();
            string value = null;
            var site = Site;
            Action install = () => Install.Apply(home, site, key, () => value, next => value = next);
            foreach (var url in new[] { "http://phase.invalid/", Site + "@other.invalid", Site + "/path/",
                Site + "/codex/v1?test=1", Site + "/codex/v1#test", Site + ":0", Site + "\n[options]",
                "https://" + new string('w', 254) + "/" })
            {
                site = url;
                Refused(install);
            }
            Check(Install.Origin(Site + ":8443/codex/v1/") == Site + ":8443", "port and path");
            Check(Install.DownloadUrl("PhaseCodex (phase.invalid_8443) (1).exe") == Site + ":8443/codex/v1" &&
                Install.DownloadUrl("PhaseCodex ([__1]).exe") == "https://[::1]/codex/v1", "download hint");
            foreach (var download in new[] { "PhaseCodex.exe", "PhaseCodex (name@phase.invalid).exe",
                "PhaseCodex (phase.invalid_99999).exe", "PhaseCodex (phase.invalid/other).exe" })
                Check(Install.DownloadUrl(download) == "", "invalid filename");
            site = Site + "/codex/v1";
            foreach (var bad in new[] { null, "", "PHASE_CODEX_KEY", SampleKey() + "x", new string('a',42) + "\"" })
            {
                key = bad;
                Refused(install);
            }
            key = SampleKey();
            var system = Path.Combine(root, "system.toml");
            Install.CheckOtherConfig(system);
            File.WriteAllText(system, "[model_providers.phase]\nenv_key='OTHER'");
            Refused(() => Install.CheckOtherConfig(system));
            File.WriteAllText(system, "[model_providers.personal]");
            Install.CheckOtherConfig(system);
            var requirements = Path.Combine(root, "requirements.toml");
            File.WriteAllText(requirements, "model_provider = 'openai'");
            Refused(() => Install.CheckOtherConfig(requirements));
            File.WriteAllText(requirements, "model_provider = 'phase'");
            Install.CheckOtherConfig(requirements);
            var work = Path.Combine(home, "work.config.toml");
            File.WriteAllText(work, "[model_providers.phase]\nenv_key='WORK'");
            Refused(install);
            Check(File.ReadAllText(work).Contains("'WORK'"), "changed named profile");
            File.WriteAllText(work, "model_provider='personal'");
            Refused(() => Edit.CheckAttributes(FileAttributes.Encrypted | FileAttributes.Archive, "config.toml"));
            File.SetAttributes(config, FileAttributes.ReadOnly);
            try { Refused(install); }
            finally { File.SetAttributes(config, FileAttributes.Normal); }
            foreach (var conflict in new[] {
                "[model_providers.\"phase\"]\n",
                "[model_providers]\nphase.name = \"existing\"",
                "model_providers = { phase = { name = \"existing\" } }",
                "[model_providers]\n\"ph\\u0061se\".name = \"existing\"",
                "model_providers = { other = { name = \"my model\" } }",
                "[model_providers.unrelated]\nenv_key = 'PHASE_CODEX_KEY'",
                "\"model_provider\" = \"openai\"",
                "this is not valid TOML"
            })
            {
                File.WriteAllText(config, conflict);
                Refused(install);
                Check(File.ReadAllText(config) == conflict, "touched existing settings");
            }
            Check(value == null, "stored key before validation");
            File.WriteAllBytes(config, original);
            bool loginRequired;
            Extra missing;
            Check(Install.ConfiguredUrl(home, out loginRequired, out missing) == "" && !loginRequired && missing == Extra.None, "unconfigured site");
            install();
            var after = File.ReadAllText(config);
            Check(File.ReadAllBytes(config).Take(3).SequenceEqual(original.Take(3)) &&
                after.StartsWith(before.Replace("\"personal\"\r\n[", "\"phase\"\r\n[") + "\r\n[model_providers.phase]\r\n"),
                "altered original settings other than the default provider");
            Check(File.ReadAllBytes(Directory.GetFiles(home, "*.phase.bak").Single()).SequenceEqual(original), "backup");
            Check(after.Contains("[model_providers.phase]") && after.Contains(site) &&
                after.Contains("env_key = \"PHASE_CODEX_KEY\"") && after.Contains("wire_api = \"responses\"") &&
                !after.Contains("auth]") && !after.Contains(key) && value == key, "wrong provider");
            Check(!File.Exists(Path.Combine(home, "phase.config.toml")) &&
                File.ReadAllText(personal) == "untouched" && Install.ConfiguredUrl(home, out loginRequired, out missing) == site && !loginRequired && missing == (Extra.Socket | Extra.Tools), "extra settings");
            after += "\r\n[mcp_servers.example]\r\ncommand = \"example\"\r\n";
            File.WriteAllText(config, after);
            var previous = value;
            key = SampleKey();
            site = "https://other.invalid";
            Refused(install);
            Check(value == previous && File.ReadAllText(config) == after, "overwrote a different endpoint");
            site = Site;
            using (new FileStream(config, FileMode.Open, FileAccess.Read, FileShare.Read))
                install();
            Check(value == key && File.ReadAllText(config) == after && Directory.GetFiles(home, "*.phase.bak").Length == 1,
                "rotation not idempotent");
            // The desktop login option never issues a new key or silently changes the user's active provider.
            var switched = after.Replace("model_provider = \"phase\"", "model_provider = \"personal\"")
                .Replace("[model_providers.personal]", "[model_providers.personal]\r\nrequires_openai_auth = false");
            File.WriteAllText(config, switched);
            Action<bool> toggle = login => Install.Apply(home, site, "", () => value,
                next => { throw new Exception("wrote a key during login change"); }, login);
            toggle(true);
            var optedIn = switched.Replace("[model_providers.phase]\r\n", "[model_providers.phase]\r\nrequires_openai_auth = true\r\n");
            Check(File.ReadAllText(config) == optedIn && Install.ConfiguredUrl(home, out loginRequired, out missing) == Site + "/codex/v1" &&
                loginRequired && File.ReadAllText(personal) == "untouched", "wrong desktop login scope");
            Action upgrade = () => Install.Apply(home, site, "", () => value,
                next => { throw new Exception("replaced key during upgrade"); }, null, Extra.Socket);
            Check(missing == (Extra.Socket | Extra.Tools), "update not detected");
            upgrade();
            var upgraded = optedIn.Replace("[model_providers.phase]\r\n", "[model_providers.phase]\r\nsupports_websockets = true\r\n");
            upgrade();
            Check(File.ReadAllText(config) == upgraded && Install.ConfiguredUrl(home, out loginRequired, out missing) != "" &&
                missing == Extra.Tools && loginRequired && File.ReadAllText(personal) == "untouched", "upgrade changed existing settings");
            Action tools = () => Install.Apply(home, site, "", () => value,
                next => { throw new Exception("replaced key for the tools"); }, null, Extra.Tools);
            tools();
            var equipped = upgraded.Replace("[model_providers.phase]\r\n", "[model_providers.phase]\r\n" +
                "http_headers = { \"x-openai-actor-authorization\" = \"local-image-extension\" }\r\nsupports_standalone_web_search = true\r\n");
            tools();
            Check(File.ReadAllText(config) == equipped && Install.ConfiguredUrl(home, out loginRequired, out missing) != "" &&
                missing == Extra.None && loginRequired, "tools changed existing settings");
            toggle(false);
            toggle(true);
            Check(File.ReadAllText(config) == equipped, "Fast option broke the tools");
            var own = equipped.Replace("local-image-extension", "their own");
            File.WriteAllText(config, own);
            Refused(tools);
            Refused(install);
            Check(File.ReadAllText(config) == own && Install.ConfiguredUrl(home, out loginRequired, out missing) != "" &&
                missing == Extra.None, "overwrote the member's own headers");
            File.WriteAllText(config, equipped.Replace("web_search = true", "web_search = false"));
            Check(Install.ConfiguredUrl(home, out loginRequired, out missing) != "" && missing == Extra.None, "ignored a search opt-out");
            File.WriteAllText(config, equipped);
            key = SampleKey();
            install();
            Check(value == key && File.ReadAllText(config) == equipped.Replace("model_provider = \"personal\"", "model_provider = \"phase\""),
                "rotation forgot the tools");
            var disabled = upgraded.Replace("supports_websockets = true", "supports_websockets = false");
            File.WriteAllText(config, disabled);
            upgrade();
            Check(File.ReadAllText(config) == disabled && Install.ConfiguredUrl(home, out loginRequired, out missing) != "" &&
                missing == Extra.Tools, "overwrote explicit opt-out");
            File.WriteAllText(config, optedIn);
            key = SampleKey();
            install();
            Check(value == key && File.ReadAllText(config).Contains("[model_providers.phase]\r\nrequires_openai_auth = true\r\n"),
                "rotation forgot desktop login");
            File.WriteAllText(config, optedIn.Replace("= true", "= true  # keep this"));
            toggle(false);
            Check(File.ReadAllText(config) == optedIn.Replace("= true", "= false  # keep this") &&
                Install.ConfiguredUrl(home, out loginRequired, out missing) != "" && !loginRequired, "cannot disable desktop login");
            var invalid = optedIn.Replace("= true", "= \"true\"");
            File.WriteAllText(config, invalid);
            Refused(install);
            Refused(() => toggle(false));
            Check(File.ReadAllText(config) == invalid, "overwrote a non-boolean setting");

            var fresh = Path.Combine(root, "new");
            var newConfig = Path.Combine(fresh, "config.toml");
            var failed = SampleKey();
            Refused(() => Install.Apply(fresh, site, failed, () => value, next => {
                value = next;
                if (next == failed) throw new IOException();
            }));
            Check(!File.Exists(newConfig) && value == key, "failed first install");
            File.WriteAllText(newConfig, before);
            Refused(() => Install.Apply(fresh, site, failed, () => value, next => { throw new IOException(); }));
            Check(File.ReadAllText(newConfig) == before && value == key, "restore failed");
            Refused(() => Install.Apply(fresh, site, failed, () => value, next => {
                File.WriteAllText(newConfig, "# concurrent edit");
                throw new IOException();
            }));
            Check(File.ReadAllText(newConfig) == "# concurrent edit" && value == key, "overwrote concurrent edit");
            Check(!Directory.GetFiles(root, "*.tmp", SearchOption.AllDirectories).Any(), "staging files leaked");
            Install.Apply(fresh, site, failed, () => value, next => value = next);
            Check(File.ReadAllText(newConfig).StartsWith("model_provider = \"phase\"\n# concurrent edit\n[model_providers.phase]\n"),
                "Phase is not the default provider");
            var first = Path.Combine(root, "first");
            Install.Apply(first, site, key, () => value, next => value = next, null, Extra.Socket | Extra.Tools);
            Check(File.ReadAllText(Path.Combine(first, "config.toml")).StartsWith("model_provider = \"phase\"\n[model_providers.phase]"),
                "new configuration has no default provider");
            Check(Install.ConfiguredUrl(first, out loginRequired, out missing) != "" && missing == Extra.None, "first setup is incomplete");
            var acl = File.GetAccessControl(Path.Combine(first, "config.toml"));
            var rules = acl.GetAccessRules(true, true, typeof(SecurityIdentifier));
            using (var user = WindowsIdentity.GetCurrent())
                Check(acl.AreAccessRulesProtected && rules.Count == 1 && rules[0].IdentityReference.Equals(user.User),
                    "new configuration is readable by another account");

            var file = new Edit(home, "config.toml");
            var saved = config + ".recovery";
            File.WriteAllText(saved, "writer still open");
            using (new FileStream(saved, FileMode.Open, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete))
                Refused(() => file.VerifyReplaced(saved, file.Before, file.Before));
            Check(File.ReadAllText(config) == "writer still open", "lost unreadable displaced file");
            File.WriteAllBytes(config, file.Before);
            File.WriteAllText(saved, "edit between read and replace");
            Refused(() => file.VerifyReplaced(saved, file.Before, file.Before));
            Check(File.ReadAllText(config) == "edit between read and replace", "lost displaced edit");
            File.WriteAllText(saved, "first edit");
            File.WriteAllText(config, "second edit");
            Refused(() => file.VerifyReplaced(saved, file.Before, file.Before));
            Check(File.ReadAllText(config) == "second edit" && File.ReadAllText(saved) == "first edit",
                "did not preserve both concurrent edits");
            file.RestoreMissing(saved);
            Check(File.ReadAllText(config) == "second edit", "restored over a newer file");
            File.Delete(config);
            file.RestoreMissing(saved);
            Check(File.ReadAllText(config) == "first edit", "lost the original on partial replace failure");
        }

        static async Task WaitFor(Func<bool> condition)
        {
            var start = Stopwatch.StartNew();
            while (!condition())
            {
                await Task.Delay(10);
                Check(start.ElapsedMilliseconds < 5000, "dialog timed out");
            }
        }

        static void Click(Button button)
        {
            Check(button.IsVisible && button.IsEnabled, "button unavailable: " + button.Name);
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }

        static void CheckDialog(string root)
        {
            var marker = @"Local\PhaseTest-" + Guid.NewGuid();
            using (var signal = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.AutoReset))
            {
                Check(!Program.WakeSameBuild(marker, signal) && !signal.WaitOne(0), "silently woke an older build");
                using (new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.ManualReset, marker))
                    Check(Program.WakeSameBuild(marker, signal) && signal.WaitOne(0), "did not wake this build");
            }
            foreach (var mode in new[] { "first", "fast", "key", "missing", "upgrade" })
            {
                bool first = mode == "first", upgrade = mode == "upgrade", existing = mode == "fast" || mode == "key" || upgrade;
                int saved = 0, restarted = 0;
                var sample = SampleKey();
                var initial = first ? "" : Site + "/codex/v1";
                RemoteTab remote = null;
                var dialog = Program.Dialog(initial, (site, key, login, update) => {
                    if (mode != "fast" && !update && key == "") throw new InvalidDataException("请填写个人密钥");
                    Check(Install.Origin(site) == Site && update == upgrade && key == (mode == "fast" || update ? "" : sample) &&
                        login == (mode == "fast" ? true : (bool?)null), "wrong inputs");
                    saved++;
                }, () => remote.ConfigurationChanged(), mode == "key", existing, first ? Site : "https://other.invalid");
                using (remote = new RemoteTab(dialog,
                    new DeviceStore(Path.Combine(root, "tray"), on => { throw new Exception("registered on startup"); }), initial,
                    (site, cwd, device) => { throw new Exception("unexpected new bridge"); },
                    (url, ready) => { Check(url == null && ready(), "unexpected sharing"); restarted++; return false; }))
                {
                    dialog.ShowInTaskbar = false;
                    dialog.Opacity = 0;
                    Exception failure = null;
                    dialog.ContentRendered += async (sender, args) => {
                        try
                        {
                            var fast = (CheckBox)dialog.FindName("DesktopFast");
                            var local = (FrameworkElement)dialog.FindName("Local");
                            var other = (FrameworkElement)dialog.FindName("Remote");
                            var address = (TextBox)dialog.FindName("Site");
                            var masked = (PasswordBox)dialog.FindName("Key");
                            var plain = (TextBox)dialog.FindName("Plain");
                            var reveal = (Button)dialog.FindName("Reveal");
                            var save = (Button)dialog.FindName("Save");
                            var later = (Button)dialog.FindName("Later");
                            var restart = (Button)dialog.FindName("Restart");
                            var edit = (Button)dialog.FindName("EditLocal");
                            var done = (Button)dialog.FindName("Done");
                            Check(local.IsVisible != existing && other.IsVisible == existing, "wrong first screen");
                            if (upgrade)
                            {
                                Program.OfferUpdate(dialog, Extra.Tools);
                                Check(((TextBlock)dialog.FindName("UpdateText")).Text.Contains("画图"), "update does not say what it adds");
                                Check(local.IsVisible && !masked.IsVisible && !address.IsVisible && save.IsVisible, "upgrade asks for credentials");
                                Click((Button)dialog.FindName("Skip"));
                                Check(other.IsVisible && saved == 0 && done.IsVisible && !restart.IsVisible, "skip wrote config");
                                Program.OfferUpdate(dialog, Extra.Socket | Extra.Tools);
                                Click(save);
                                await WaitFor(() => save.IsEnabled);
                                Check(saved == 1 && other.IsVisible && restart.IsVisible && restarted == 0, "upgrade did not request restart");
                                Click(restart);
                                await WaitFor(() => later.IsEnabled);
                                Click(later);
                                return;
                            }
                            if (existing)
                            {
                                Check(done.IsVisible && !restart.IsVisible && saved == 0, "opening old settings wrote a key");
                                Click(edit);
                            }
                            Check(fast.IsVisible && fast.IsChecked == (mode == "key"), "desktop login was not preserved");
                            Check(address.IsReadOnly == !first && address.Text == (first ? Site : initial) && masked.Password == "" &&
                                !reveal.IsVisible && plain.Text == "", "initial state");
                            if (!existing)
                            {
                                Click((Button)dialog.FindName("Skip"));
                                Check(other.IsVisible && saved == 0 && done.IsVisible && !restart.IsVisible,
                                    "personal remote needs no Phase key");
                                Click(edit);
                                Check(((Button)dialog.FindName("GetKey")).IsEnabled, "receive key link disabled");
                                Click(save);
                                await WaitFor(() => save.IsEnabled);
                                Check(saved == 0 && restarted == 0 && ((TextBlock)dialog.FindName("Error")).IsVisible &&
                                    address.IsReadOnly == !first, "failed save changed the form");
                            }
                            masked.Password = sample;
                            Click(reveal);
                            Check(plain.Text == sample && plain.IsReadOnly && !plain.IsUndoEnabled && !masked.IsVisible,
                                "explicit reveal");
                            Click(reveal);
                            Check(plain.Text == "" && masked.IsVisible, "concealed text retained");
                            Click(reveal);
                            if (mode == "fast") { masked.Clear(); fast.IsChecked = true; }
                            Click(save);
                            await WaitFor(() => save.IsEnabled);
                            Check(other.IsVisible && !save.IsVisible && plain.Text == "" && masked.Password == "" &&
                                ((TextBox)dialog.FindName("Origin")).Text == Site, "wrong site or retained key");
                            Check(((TextBlock)dialog.FindName("LocalStatus")).Text.Contains("模型提供商") == (mode != "fast"),
                                "changing only Fast should not announce a new default provider");
                            var connect = (CheckBox)dialog.FindName("Connect");
                            Check(connect.IsChecked == false && ((CheckBox)dialog.FindName("Login")).IsChecked == false &&
                                !((Button)dialog.FindName("OpenSite")).IsVisible, "remote enabled by default");
                            var scope = (TextBlock)dialog.FindName("Scope");
                            Check(scope.IsVisible && scope.Text.Contains("全部 Codex 对话") && scope.Text.Contains("个人订阅") &&
                                dialog.FindName("Folder") == null, "missing whole-device consent scope");
                            Check(saved == 1 && restarted == 0 && !done.IsVisible && later.IsVisible && later.IsDefault &&
                                restart.IsVisible && !restart.IsDefault, "restart must be explicit and last");
                            Click(edit);
                            Check(local.IsVisible && masked.IsVisible && masked.Password == "" && !plain.IsVisible &&
                                address.IsReadOnly && (string)save.Content == "下一步" && fast.IsChecked == existing, "back to settings");
                            Click(save);
                            Check(saved == 1 && other.IsVisible && restarted == 0, "saved the same key twice");
                            if (first) { Click(later); return; }
                            if (mode == "missing") { dialog.Close(); return; }
                            connect.IsChecked = true;
                            Click(restart);
                            Check(restarted == 0 && !await remote.Restart(true), "stale or unbound restart");
                            connect.IsChecked = false;
                            Click(restart);
                            await WaitFor(() => later.IsEnabled);
                            Check(restarted == 1 && ((TextBlock)dialog.FindName("RestartHint")).Text.Contains("完全退出"),
                                "wrong restart or fallback");
                            Click(later);
                        }
                        catch (Exception e) { failure = e; dialog.Close(); }
                    };
                    dialog.ShowDialog();
                    if (failure != null) throw failure;
                    Check(restarted == (existing ? 1 : 0), "closing or deferring restarted client");
                }
            }
            var app = Desktop.AppFolder();
            Console.WriteLine(app == null ? "Desktop package not present." : "ChatGPT package found. No restart attempted.");
            // A windowless stand-in for ChatGPT left in the tray: the restart ends it after asking.
            Check(Desktop.Stop(new Process[0], 100), "nothing to stop");
            using (var tray = Process.Start(new ProcessStartInfo("ping.exe", "-n 60 127.0.0.1") {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true }))
            {
                Check(Desktop.SameUser(tray), "cannot identify the current user's client");
                Check(!Desktop.Stop(new[] { tray }, 100, () => false) && !tray.HasExited,
                    "forced a quit after the shared service became unavailable");
                Check(Desktop.Stop(new[] { tray }, 100) && tray.HasExited, "left a running client");
            }
            // ChatGPT's close button hides it in the tray: end it shortly after, not after the full patience.
            var hide = "Add-Type -AssemblyName System.Windows.Forms; $f = New-Object Windows.Forms.Form; $f.Opacity = 0; " +
                "$f.add_FormClosing({ param($s, $e) $e.Cancel = $true; $s.Hide() }); [Windows.Forms.Application]::Run($f)";
            using (var tray = Process.Start(new ProcessStartInfo("powershell.exe", "-NoProfile -NonInteractive -EncodedCommand " +
                Convert.ToBase64String(Encoding.Unicode.GetBytes(hide))) {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true }))
            {
                var shown = Stopwatch.StartNew();
                while (tray.MainWindowHandle == IntPtr.Zero && !tray.HasExited && shown.ElapsedMilliseconds < 20000)
                {
                    System.Threading.Thread.Sleep(100);
                    tray.Refresh();
                }
                Check(tray.MainWindowHandle != IntPtr.Zero, "test window did not open");
                var wait = Stopwatch.StartNew();
                Check(Desktop.Stop(new[] { tray }, 15000) && tray.HasExited, "left a client hidden in the tray");
                Check(wait.ElapsedMilliseconds >= 1500 && wait.ElapsedMilliseconds < 8000,
                    "waited " + wait.ElapsedMilliseconds + " ms for a client hidden in the tray");
            }
        }

        sealed class TestBridge : IBridge
        {
            readonly System.Collections.Concurrent.BlockingCollection<string> lines =
                new System.Collections.Concurrent.BlockingCollection<string>();
            public DesktopLink DesktopLink { get; private set; }
            public bool HasExited { get; private set; }
            public TestBridge() { DesktopLink = new DesktopLink(); }
            public void Emit(string type, string state, string url = null)
            {
                lines.Add(BridgeMessage.Json.Serialize(new { type, state, url }));
            }
            public Task<string> ReadLineAsync() { return Task.Run(() => lines.GetConsumingEnumerable().FirstOrDefault()); }
            public void Send(object message) { throw new Exception("unexpected new authorization"); }
            public void Stop() { if (!HasExited) lines.CompleteAdding(); HasExited = true; }
            public void Dispose() { Stop(); lines.Dispose(); }
        }

        static void CheckSharing(string root)
        {
            var store = new DeviceStore(Path.Combine(root, "shared"), enabled => { });
            var device = new Device { history = true, site = Site, cwd = root, label = "测试电脑", member = "本人" };
            store.Save(device, true);
            var dialog = Program.Dialog("", (site, key, login, update) => { throw new Exception("changed local provider"); }, () => { });
            dialog.ShowInTaskbar = false;
            dialog.Opacity = 0;
            Exception failure = null;
            int launches = 0, starts = 0;
            TestBridge bridge = null;
            string launched = null;
            using (var remote = new RemoteTab(dialog, store, "", (site, cwd, bound) => {
                Check(site == Site && cwd == root && bound == device, "renewed a different device");
                bridge = new TestBridge();
                bridge.Emit("desktop", "ready", "ws://127.0.0.1:53219/" + new string((char)('a' + starts++), 43));
                bridge.Emit("status", "online");
                return bridge;
            }, (url, ready) => {
                if (!ready()) return false;
                launches++;
                launched = url;
                bridge.Emit("desktop", "connected");
                return true;
            }))
            {
                var loop = new System.Windows.Threading.DispatcherFrame();
                dialog.ContentRendered += async (sender, args) => {
                    if (starts != 0) return;
                    try
                    {
                        var share = (Button)dialog.FindName("Restart");
                        var done = (Button)dialog.FindName("Done");
                        Check(done.IsVisible && !share.IsVisible, "a saved device should open without changing local settings");
                        var open = (Button)dialog.FindName("OpenSite");
                        var desktop = (TextBlock)dialog.FindName("DesktopStatus");
                        var first = remote.Connect(true);
                        await WaitFor(() => open.IsVisible && share.IsVisible && share.IsEnabled);
                        Check(launches == 0 && starts == 1 && desktop.Text == "ChatGPT 未连接", "login restarted the desktop");
                        Check(!store.Bound.permissionChanges && !store.Bound.threadFiles, "login upgraded an old remote grant");
                        Check(!await remote.Restart(false) && launches == 0, "regular restart bypassed remote sharing");
                        var connect = (CheckBox)dialog.FindName("Connect");
                        connect.IsChecked = false;
                        Click(share);
                        Check(launches == 0 && starts == 1, "stale shared restart");
                        connect.IsChecked = true;
                        bridge.Emit("desktop", "connected");
                        await WaitFor(() => desktop.Text == "ChatGPT 已连接");
                        bridge.Emit("status", "offline");
                        await WaitFor(() => !open.IsVisible);
                        Check(!share.IsVisible && desktop.Text == "ChatGPT 已连接", "offline site lost local sharing");
                        bridge.Emit("desktop", "disconnected");
                        await WaitFor(() => share.IsVisible);
                        Check(!share.IsEnabled && !await remote.Restart(true) && launches == 0, "offline site allowed sharing");
                        bridge.Emit("status", "online");
                        await WaitFor(() => share.IsEnabled);
                        Check(launches == 0 && starts == 1, "reconnect restarted the desktop");
                        var old = bridge;
                        remote.ConfigurationChanged();
                        Check(!old.HasExited && launches == 0, "saving a key interrupted the current session");
                        Check(share.IsVisible && !share.IsDefault && !done.IsVisible, "wrong restart action");
                        Click(share);
                        await WaitFor(() => !dialog.IsVisible);
                        Check(!bridge.HasExited && launches == 1, "restart did not leave remote running");
                        remote.Show();
                        Check(done.IsVisible && done.IsEnabled, "reopening needs another confirmation");
                        Check(!share.IsVisible && !((Button)dialog.FindName("Later")).IsVisible, "second restart offered");
                        Check(((CheckBox)dialog.FindName("Login")).IsVisible, "lost login switch after renewal");
                        await first;
                        Check(starts == 2 && old.HasExited && store.Login && launches == 1 &&
                            launched == bridge.DesktopLink.Address && launched != old.DesktopLink.Address &&
                            desktop.Text == "ChatGPT 已连接", "key refresh reused a stale bridge");
                        remote.Disconnect(keepLogin: true);
                        Check(bridge.HasExited && store.Login && store.Bound == device, "tray exit lost login or kept the bridge");
                        var again = remote.Connect(true);
                        await WaitFor(() => open.IsVisible);
                        remote.Disconnect();
                        await again;
                        Check(bridge.HasExited && !store.Login && store.Bound == device, "remote off kept automatic login");
                        store.Save(device, true);
                        var last = remote.Connect(true);
                        await WaitFor(() => open.IsVisible);
                        bridge.Emit("desktop", "error");
                        await WaitFor(() => bridge.DesktopLink.Failed);
                        Check(!share.IsEnabled && !await remote.Restart(true) && launches == 1, "failed bridge restarted desktop");
                        bridge.Emit("status", "revoked");
                        await WaitFor(() => store.Bound == null);
                        await last;
                        Check(!store.Login && !share.IsVisible && !open.IsVisible, "revocation left a launch option");
                    }
                    catch (Exception error) { failure = error; }
                    finally { dialog.Close(); loop.Continue = false; }
                };
                dialog.Show();
                System.Windows.Threading.Dispatcher.PushFrame(loop);
                if (failure != null) throw failure;
            }
        }

        static void CheckDesktop(string root)
        {
            const string prefix = "ws://127.0.0.1:53219/";
            var token = new string('a', 41) + "_-";
            var url = prefix + token;
            var key = SampleKey();
            var regular = Desktop.StartInfo(root, null, null);
            Check(!regular.EnvironmentVariables.ContainsKey(Desktop.ServerVariable) &&
                !regular.EnvironmentVariables.ContainsKey(Install.KeyName), "inherited another client's endpoint or key");
            var start = Desktop.StartInfo(root, url, key);
            Check(!start.UseShellExecute && start.Arguments == "" && start.FileName == Path.Combine(root, "ChatGPT.exe") &&
                start.EnvironmentVariables[Desktop.ServerVariable] == url && start.EnvironmentVariables[Install.KeyName] == key,
                "desktop launch must use a private child environment");
            Check(Environment.GetEnvironmentVariable(Desktop.ServerVariable) != url, "changed the assistant environment");
            foreach (var bad in new[] {
                "", prefix, url + "0", url.TrimEnd('-'), url + "\n", url + "#a", url + "?x", url + "/",
                url.Replace("ws:", "wss:"), url.Replace("127.0.0.1", "localhost"), url.Replace("127.0.0.1", "127.0.0.1@other"),
                url.Replace("53219", "05321"), url.Replace("53219", "1023"), url.Replace("53219", "65536"),
                url.Replace("_", "%"), url.Replace("_", "/")
            }) Refused(() => Desktop.StartInfo(root, bad, key));

            var ready = new BridgeMessage { type = "desktop", state = "ready", url = url };
            var connected = new BridgeMessage { type = "desktop", state = "connected" };
            var link = new DesktopLink();
            link.Update(ready);
            Check(!link.Connected && link.Address == url, "listener alone reported a shared desktop");
            link.Update(connected);
            link.Update(connected);
            Check(link.Connected && link.Connections == 1, "duplicate desktop handshake");
            link.Update(new BridgeMessage { type = "desktop", state = "disconnected" });
            Check(!link.Connected && link.Address == url, "desktop exit lost the listener");
            link.Update(connected);
            Check(link.Connections == 2, "new desktop handshake missing");
            link.Update(new BridgeMessage { type = "desktop", state = "error" });
            Check(link.Failed && !link.Connected && link.Address == null, "failed listener retained an endpoint");
            link = new DesktopLink();
            link.Update(connected);
            Check(link.Failed && !link.Connected, "desktop connected without a listener");
            link = new DesktopLink();
            link.Update(ready);
            link.Update(new BridgeMessage { type = "desktop", state = "connected", url = url });
            Check(link.Failed && link.Address == null, "unexpected address was trusted");
        }

        static void CheckRemote(string root)
        {
            CheckDesktop(root);
            var folder = Path.Combine(root, "remote");
            bool registered = false;
            Action<bool> startup = enabled => registered = enabled;
            var store = new DeviceStore(folder, startup);
            Check(store.Bound == null && !store.Login, "remote must be opt-in");
            var message = new BridgeMessage { type = "authorize", url = Site + "/codex#authorize=" + new string('a', 64) };
            Check(message.Authorization(Site) == message.url, "authorization URL");
            Refused(() => message.Authorization("https://other.invalid"));
            message.url += "&next=other";
            Refused(() => message.Authorization(Site));
            var device = new Device { site = Site, cwd = root, id = Guid.NewGuid().ToString(),
                key = SampleKey(), token = SampleKey(), member = "本人", label = "电脑" };
            var receipt = new BridgeMessage { type = "confirm", cwd = root, member = "本人", label = "电脑" };
            Check(!receipt.Matches(device, Site), "directory consent is not history consent");
            Refused(() => store.Save(device, true));
            Directory.CreateDirectory(folder);
            var legacy = BridgeMessage.Json.Serialize(new { device = device, login = true });
            File.WriteAllBytes(Path.Combine(folder, "device.dat"), System.Security.Cryptography.ProtectedData.Protect(
                Encoding.UTF8.GetBytes(legacy), null, System.Security.Cryptography.DataProtectionScope.CurrentUser));
            registered = true;
            var upgraded = new DeviceStore(folder, startup);
            Check(!registered && upgraded.Unreadable && upgraded.Bound == null && !upgraded.Login,
                "old authorization enabled history");
            device.history = true;
            Check(receipt.Matches(device, Site) && receipt.Confirmation(Site).Contains(root), "confirmation");
            Check(receipt.Confirmation(Site).Contains("个人订阅"), "scope must include personal history");
            Check(receipt.Confirmation(Site).Contains("预览和下载"), "scope must explain file reads");
            Check(receipt.Confirmation(Site).Contains("完全访问"), "scope must explain permission changes");
            Check(receipt.Confirmation(Site).Contains("沿用本机权限"), "authority on existing threads");
            receipt.cwd = folder;
            Check(!receipt.Matches(device, Site), "directory changed after consent");
            string longest = String.Concat(Enumerable.Repeat(Char.ConvertFromUtf32(0x10400), 150));
            receipt.member = longest + " (" + longest + ")";
            Check(receipt.Confirmation(Site).Contains(receipt.member), "valid account was shortened");
            receipt.member = "甲\n乙";
            Refused(() => receipt.Confirmation(Site));
            store.Save(device, false);
            Check(!registered, "registered without consent");
            var data = Path.Combine(folder, "device.dat");
            var content = Encoding.UTF8.GetString(File.ReadAllBytes(data));
            Check(!content.Contains(device.token) && !content.Contains(device.key), "unprotected device");
            device.permissionChanges = true;
            device.threadFiles = true;
            store.Save(device, true);
            var loaded = new DeviceStore(folder, startup);
            Check(loaded.Bound.threadFiles, "lost local file consent");
            Check(loaded.Bound.permissionChanges, "lost local consent for permission changes");
            Check(registered && loaded.Login && loaded.Bound.token == device.token && loaded.Bound.label == device.label,
                "saved login state");
            loaded.Save(device, false);
            Check(!registered && !new DeviceStore(folder, startup).Login, "autostart still enabled");
            loaded.Save(null, false);
            Check(!registered && !File.Exists(data) && new DeviceStore(folder, startup).Bound == null, "revocation");

            File.WriteAllText(data, "unreadable");
            var damaged = new DeviceStore(folder, startup);
            Check(damaged.Unreadable && !damaged.Login && damaged.Bound == null, "used an unreadable device");
            damaged.Save(device, false);
            Check(!registered && !new DeviceStore(folder, startup).Unreadable, "explicit re-authorization failed");

            var app = Desktop.AppFolder();
            if (app == null || !File.Exists(Path.Combine(app, @"resources\cua_node\bin\node.exe"))) return;
            using (var bridge = new Bridge(app, "invalid", root, null, null))
            {
                var inherited = bridge.Child.StartInfo.EnvironmentVariables;
                Check(!inherited.ContainsKey(Desktop.ServerVariable) && !inherited.ContainsKey(Install.KeyName) &&
                    !inherited.ContainsKey("NODE_OPTIONS") && !inherited.ContainsKey("NODE_USE_ENV_PROXY"),
                    "the bridge inherited a launcher endpoint, key or proxy settings");
                var line = bridge.ReadLineAsync();
                Check(line.Wait(6000) && line.Result != null, "embedded script did not start");
                var result = BridgeMessage.Json.Deserialize<BridgeMessage>(line.Result);
                Check(result.type == "status" && result.state == "error", "invalid origin was accepted");
                bridge.Stop();
                Check(bridge.Child.WaitForExit(5000), "bridge hung after stdin closed");
            }
            using (var bridge = new Bridge(app, Site, root, null, null))
            {
                var line = bridge.Child.StandardOutput.ReadLineAsync();
                Check(line.Wait(6000) && line.Result != null, "missing authorization request");
                bridge.Stop();
                BridgeMessage.Json.Deserialize<BridgeMessage>(line.Result).Authorization(Site);
                Check(bridge.Child.WaitForExit(5000), "bridge did not stop at authorization");
            }
            Console.WriteLine("Bundled Node passed embedded script validation and cancellation checks.");
        }

        [STAThread]
        public static void Main()
        {
            var dir = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
            var root = Directory.CreateDirectory(Path.Combine(dir, "test-" + Guid.NewGuid().ToString("N"))).FullName;
            try
            {
                Run(root, Path.Combine(dir, "PhaseCodex.exe"));
                CheckDialog(root);
                CheckSharing(root);
                CheckRemote(root);
            }
            catch (Exception error)
            {
                for (var e = error; e != null; e = e.InnerException)
                    Console.Error.WriteLine(e.GetType().Name + " " + e.Message);
                Environment.ExitCode = 1;
                return;
            }
            finally
            {
                if (!root.StartsWith(dir, StringComparison.OrdinalIgnoreCase)) throw new IOException();
                Directory.Delete(root, true);
            }
            Console.WriteLine("Isolated configuration and credential checks passed.");
        }
    }
}
