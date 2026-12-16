using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Principal;
using System.Text;
using System.Windows.Forms;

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

        static string ReadToken(string folder)
        {
            var start = new ProcessStartInfo(Path.Combine(folder, Install.ProgramName), "token") {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true
            };
            using (var child = Process.Start(start))
            {
                var token = child.StandardOutput.ReadToEnd().Trim();
                Check(child.WaitForExit(5000) && child.ExitCode == 0, "credential helper failed");
                return token;
            }
        }

        static void Run(string root, string binary)
        {
            var app = System.Reflection.Assembly.ReflectionOnlyLoadFrom(binary);
            Check(!app.GetReferencedAssemblies().Any(a => a.Name == "Tomlyn"), "external parser binding");
            Check(app.GetCustomAttributesData().Any(a => a.AttributeType == typeof(System.Runtime.Versioning.TargetFrameworkAttribute) &&
                (string)a.ConstructorArguments[0].Value == ".NETFramework,Version=v4.8"), "missing TLS defaults");
            var folder = Path.Combine(root, "测试 用户", "App");
            var home = Directory.CreateDirectory(Path.Combine(root, "home")).FullName;
            Check(Program.UsesDefaultHome(null, home) && Program.UsesDefaultHome(home + "\\", home), "default home");
            Check(!Program.UsesDefaultHome("home", home) && !Program.UsesDefaultHome(".", home), "relative home");
            var config = Path.Combine(home, "config.toml");
            var profile = Path.Combine(home, "phase.config.toml");
            var personal = Path.Combine(home, "auth.json");
            var before = "# 用户配置\r\nmodel_provider = \"personal\"\r\n[model_providers.personal]\r\nname = \"other\"";
            File.WriteAllText(config, before);
            File.WriteAllText(personal, "untouched");
            var data = new Activation { site = "https://phase.invalid/", ticket = new string('a', 43),
                expires = DateTimeOffset.UtcNow.AddMinutes(5).ToString("o") };
            int calls = 0;
            var access = new Access { model = "test/gpt-5.4", key = Guid.NewGuid().ToString("N") };
            Action install = () => Install.Apply(home, folder, binary, data, () => { calls++; return access; });

            foreach (var url in new[] { "http://phase.invalid/", "https://a@phase.invalid/", "https://phase.invalid/path/",
                "https://" + new string('w', 254) + "/" })
            {
                data.site = url;
                Refused(install);
            }
            data.site = "https://phase.invalid/";
            var system = Path.Combine(root, "system.toml");
            Install.CheckOtherConfig(system);
            foreach (var setting in new[] { "[model_providers.phase]\nenv_key = 'OTHER'", "profiles.phase = {}" })
            {
                File.WriteAllText(system, setting);
                Refused(() => Install.CheckOtherConfig(system));
                Check(File.ReadAllText(system) == setting, "changed system config");
            }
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
            var longName = new string('x', Math.Max(1, 214 - home.Length));
            var longFile = Path.Combine(home, longName);
            if (longFile.Length == 215)
            {
                File.WriteAllText(longFile, "old");
                var edit = new Edit(home, longName);
                try { Path.GetFullPath(longFile + "." + new string('0', 32) + ".tmp.recovery"); }
                catch (PathTooLongException) { Refused(edit.CheckReplace); }
                Check(File.ReadAllText(longFile) == "old", "changed long path during preflight");
            }
            var expires = data.expires;
            data.expires = DateTimeOffset.UtcNow.AddSeconds(-1).ToString("o");
            Refused(install);
            data.expires = expires;
            File.WriteAllText(profile, "my own profile");
            Refused(install);
            File.Delete(profile);
            Directory.CreateDirectory(folder);
            foreach (string path in new[] { profile, Path.Combine(folder, Install.ProgramName), Path.Combine(folder, "phase.key") })
            {
                Directory.CreateDirectory(path);
                Refused(install);
                Directory.Delete(path);
            }
            Refused(() => Edit.CheckAttributes(FileAttributes.Encrypted | FileAttributes.Archive, "config.toml"));
            File.SetAttributes(config, FileAttributes.ReadOnly);
            try { Refused(install); }
            finally { File.SetAttributes(config, FileAttributes.Normal); }
            foreach (var conflict in new[] {
                "[model_providers.\"phase\"]\n",
                "[model_providers]\nphase.name = \"existing\"",
                "model_providers = { phase = { name = \"existing\" } }",
                "[profiles]\n'phase'.model = \"other\"",
                "profile = \"phase\"",
                "[model_providers]\n\"ph\\u0061se\".name = \"existing\"",
                "model_providers = { other = { name = \"my model\" } }",
                "this is not valid TOML"
            })
            {
                File.WriteAllText(config, conflict);
                Refused(install);
                Check(File.ReadAllText(config) == conflict, "touched existing settings");
            }
            Check(calls == 0, "redeemed before validation");
            before += "\r\n# Phase Codex begin\r\n";
            File.WriteAllText(config, before);
            bool staged = false;
            Refused(() => Install.Apply(home, folder, binary, data, () => {
                var appStage = Directory.GetFiles(folder, Install.ProgramName + ".*.tmp").Single();
                var configStage = Directory.GetFiles(home, "config.toml.*.tmp").Single();
                var acl = File.GetAccessControl(configStage);
                var rules = acl.GetAccessRules(true, true, typeof(SecurityIdentifier));
                using (var user = WindowsIdentity.GetCurrent())
                    Check(acl.AreAccessRulesProtected && rules.Count == 1 && rules[0].IdentityReference.Equals(user.User),
                        "staged configuration is readable by another account");
                using (var appData = new BinaryReader(File.Open(appStage, FileMode.Open, FileAccess.Read, FileShare.ReadWrite)))
                using (var text = new StreamReader(File.Open(configStage, FileMode.Open, FileAccess.Read, FileShare.ReadWrite)))
                    staged = appData.ReadBytes((int)appData.BaseStream.Length).SequenceEqual(File.ReadAllBytes(binary)) &&
                        text.ReadToEnd().Contains("phase.invalid/codex/v1");
                throw new InvalidDataException();
            }));
            Check(staged && !Directory.GetFiles(root, "*.tmp", SearchOption.AllDirectories).Any(),
                "missing preflight data or leaked staging files");
            Check(File.ReadAllText(config) == before && !File.Exists(profile), "changed files on failure");
            FileStream held = null;
            try
            {
                Refused(() => Install.Apply(home, folder, binary, data, () => {
                    var temp = Directory.GetFiles(folder, Install.ProgramName + ".*.tmp").Single();
                    held = File.Open(temp, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                    throw new InvalidDataException("activation failed");
                }));
                Check(held != null && !Directory.GetFiles(home, "*.tmp").Any(), "locked stage blocked cleanup");
            }
            finally { if (held != null) held.Dispose(); }
            install();
            var after = File.ReadAllText(config);
            Check(after.StartsWith(before) && after.Contains("phase.invalid/codex/v1"), "changed original provider");
            Check(File.ReadAllText(profile).Contains("\"gpt-5.4\""), "wrong model");
            Check(!after.Contains(access.key) && !File.ReadAllText(profile).Contains(access.key) &&
                !Encoding.ASCII.GetString(File.ReadAllBytes(Path.Combine(folder, "phase.key"))).Contains(access.key),
                "stored unprotected secret");
            Check(ReadToken(folder) == access.key, "wrong token");
            var firstCalls = calls;
            foreach (var name in new[] { Path.Combine(folder, "phase.key"), profile })
            {
                using (new FileStream(name, FileMode.Open, FileAccess.Read, FileShare.Read))
                    Refused(install);
            }
            Check(calls == firstCalls && ReadToken(folder) == access.key, "redeemed with locked destination");
            access.key = Guid.NewGuid().ToString("N");
            using (new FileStream(config, FileMode.Open, FileAccess.Read, FileShare.Read))
                install();
            Check(ReadToken(folder) == access.key && File.ReadAllText(config) == after, "rotation not idempotent");
            after += "\r\n[mcp_servers.example]\r\ncommand = \"example\"\r\n# Phase Codex end\r\n";
            File.WriteAllText(config, after);
            install();
            Check(File.ReadAllText(config) == after, "changed a new MCP server during rotation");
            var redeemed = calls;
            foreach (var setting in new[] { "phase.invalid", "token", "responses", "PhaseCodex.exe" })
            {
                File.WriteAllText(config, after.Replace(setting, "different"));
                Refused(install);
            }
            Check(calls == redeemed, "accepted a different provider");
            File.WriteAllText(config, after);

            var oldProfile = File.ReadAllText(profile);
            var previous = ReadToken(folder);
            access.key = Guid.NewGuid().ToString("N");
            Refused(() => Install.Apply(home, folder, binary, data, () => {
                File.WriteAllText(config, after + "# concurrent edit");
                return access;
            }));
            Check(File.ReadAllText(config) == after + "# concurrent edit" && File.ReadAllText(profile) == oldProfile &&
                ReadToken(folder) == previous, "rollback overwrote a concurrent edit");
            var fresh = Path.Combine(root, "new");
            Refused(() => Install.Apply(fresh, Path.Combine(fresh, "apps"), binary, data, () => {
                File.WriteAllText(Path.Combine(fresh, "phase.config.toml"), "concurrent");
                return access;
            }));
            Check(!File.Exists(Path.Combine(fresh, "config.toml")) &&
                !File.Exists(Path.Combine(fresh, "apps", Install.ProgramName)), "rollback left partial installation");
            Check(File.ReadAllText(personal) == "untouched", "personal sign-in modified");
            Check(oldProfile.StartsWith("# Phase Codex"), "profile marker missing");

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

        static void CheckOrigin()
        {
            var site = "https://" + string.Concat(Enumerable.Repeat(new string('w', 60) + ".", 4)) + "invalid:65535/";
            using (var dialog = Program.Dialog(new Activation { site = site }, () => "test"))
            {
                dialog.ShowInTaskbar = false;
                dialog.Opacity = 0;
                dialog.Show();
                var box = dialog.Controls.OfType<TextBox>().Single();
                var end = box.GetPositionFromCharIndex(box.TextLength - 1);
                Check(box.ReadOnly && box.TabStop && box.Text == site && box.GetPositionFromCharIndex(0).Y >= 0 &&
                    end.X >= 0 && end.X < box.ClientSize.Width && end.Y > 0 && end.Y + box.Font.Height <= box.ClientSize.Height &&
                    box.Bottom <= dialog.Controls.OfType<Label>().First(l => l.Text.StartsWith("请核对")).Top,
                    "site not fully visible");
            }
        }

        [STAThread]
        public static void Main()
        {
            var dir = Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory);
            var root = Directory.CreateDirectory(Path.Combine(dir, "test-" + Guid.NewGuid().ToString("N"))).FullName;
            try
            {
                Run(root, Path.Combine(dir, Install.ProgramName));
                CheckOrigin();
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
