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
            Check(Install.ConfiguredUrl(home) == "", "unconfigured site");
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
                File.ReadAllText(personal) == "untouched" && Install.ConfiguredUrl(home) == site, "extra settings");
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
            Install.Apply(first, site, key, () => value, next => value = next);
            Check(File.ReadAllText(Path.Combine(first, "config.toml")).StartsWith("model_provider = \"phase\"\n[model_providers.phase]"),
                "new configuration has no default provider");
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
            foreach (var accept in new[] { false, true })
            {
                int saved = 0, restarted = 0;
                var sample = SampleKey();
                var initial = accept ? Site + "/codex/v1" : "";
                var dialog = Program.Dialog(initial, (site, key) => {
                    if (key == "") throw new InvalidDataException("请填写个人密钥");
                    Check(Install.Origin(site) == Site && key == sample, "wrong inputs");
                    saved++;
                }, () => { restarted++; return false; });
                using (var remote = new RemoteTab(dialog,
                    new DeviceStore(Path.Combine(root, "tray"), on => { throw new Exception("registered on startup"); }), initial))
                {
                    dialog.ShowInTaskbar = false;
                    dialog.Opacity = 0;
                    Exception failure = null;
                    dialog.ContentRendered += async (sender, args) => {
                        try
                        {
                            var local = (RadioButton)dialog.FindName("Local");
                            var other = (RadioButton)dialog.FindName("Remote");
                            var address = (TextBox)dialog.FindName("Site");
                            var masked = (PasswordBox)dialog.FindName("Key");
                            var plain = (TextBox)dialog.FindName("Plain");
                            var reveal = (Button)dialog.FindName("Reveal");
                            var save = (Button)dialog.FindName("Save");
                            var cancel = (Button)dialog.FindName("Cancel");
                            Check(local.IsChecked == true && other.IsChecked == false, "wrong initial tab");
                            Check(address.IsReadOnly == accept && address.Text == initial && masked.Password == "" &&
                                !reveal.IsVisible && plain.Text == "", "initial state");
                            if (!accept)
                            {
                                address.Text = Site;
                                Click(save);
                                await WaitFor(() => save.IsEnabled);
                                Check(saved == 0 && restarted == 0 && ((TextBlock)dialog.FindName("Error")).IsVisible &&
                                    !address.IsReadOnly, "failed save locked the form");
                            }
                            masked.Password = sample;
                            Click(reveal);
                            Check(plain.Text == sample && plain.IsReadOnly && !plain.IsUndoEnabled && !masked.IsVisible,
                                "explicit reveal");
                            Click(reveal);
                            Check(plain.Text == "" && masked.IsVisible, "concealed text retained");
                            Click(reveal);
                            other.IsChecked = true;
                            Check(!save.IsVisible && plain.Text == "" && ((TextBox)dialog.FindName("Origin")).Text == Site,
                                "switched tabs with cleartext or wrong site");
                            Check(((CheckBox)dialog.FindName("Connect")).IsChecked == false &&
                                ((CheckBox)dialog.FindName("Login")).IsChecked == false &&
                                !((Button)dialog.FindName("OpenSite")).IsVisible, "remote enabled by default");
                            var scope = (TextBlock)dialog.FindName("Scope");
                            Check(scope.IsVisible && scope.Text.Contains("全部 Codex 对话") && scope.Text.Contains("个人订阅") &&
                                dialog.FindName("Folder") == null, "missing whole-device consent scope");
                            local.IsChecked = true;
                            Check(masked.IsVisible && masked.Password == sample && !plain.IsVisible, "lost masking");
                            Click(save);
                            await WaitFor(() => save.IsEnabled);
                            Check(saved == 1 && restarted == 0 && masked.Password == "" && save.IsDefault &&
                                (string)save.Content == "设置远程连接" && (string)cancel.Content == "完成", "remote is the next step");
                            if (accept)
                            {
                                Click(save);
                                Check(other.IsChecked == true && dialog.IsVisible && restarted == 0, "next step is remote");
                                Click((Button)dialog.FindName("Done"));
                            }
                            else Click(cancel);
                            // Leaving the second step, or finishing without it, offers the restart instead of closing.
                            Check(dialog.IsVisible && local.IsChecked == true && restarted == 0 && cancel.IsDefault &&
                                (string)save.Content == "重启 ChatGPT" && !save.IsDefault, "restart must be explicit and last");
                            if (accept)
                            {
                                Click(save);
                                await WaitFor(() => cancel.IsEnabled && !save.IsVisible);
                                Check(restarted == 1 && (string)cancel.Content == "关闭", "manual exit prompt missing");
                            }
                            Click(cancel);
                            Check(restarted == (accept ? 1 : 0), "cancel restarted client");
                        }
                        catch (Exception e) { failure = e; dialog.Close(); }
                    };
                    dialog.ShowDialog();
                    if (failure != null) throw failure;
                }
            }
            var app = Desktop.AppFolder();
            Console.WriteLine(app == null ? "Desktop package not present." : "ChatGPT package found. No restart attempted.");
            // A windowless stand-in for ChatGPT left in the tray: the restart ends it after asking.
            Check(Desktop.Stop(new Process[0], 100), "nothing to stop");
            using (var tray = Process.Start(new ProcessStartInfo("ping.exe", "-n 60 127.0.0.1") {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true }))
                Check(Desktop.Stop(new[] { tray }, 100) && tray.HasExited, "left a running client");
        }

        static void CheckRemote(string root)
        {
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
            store.Save(device, true);
            var loaded = new DeviceStore(folder, startup);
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
                var line = bridge.Child.StandardOutput.ReadLineAsync();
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
