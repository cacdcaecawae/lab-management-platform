using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using Table = System.Collections.Generic.IDictionary<string, object>;

namespace PhaseCodex
{
    // A config may change while the activation request is in flight. Never overwrite a newer edit.
    sealed class Edit
    {
        public readonly string Path;
        public readonly byte[] Before;
        public byte[] After;
        FileStream staged;

        public Edit(string folder, string name)
        {
            Path = System.IO.Path.Combine(folder, name);
            FileAttributes flags;
            try { flags = File.GetAttributes(Path); }
            catch (FileNotFoundException) { return; }
            CheckAttributes(flags, name);
            if (new FileInfo(Path).Length > 4 * 1024 * 1024)
                throw new InvalidDataException(name + " 超过 4 MiB，请手动配置。未激活。");
            Before = File.ReadAllBytes(Path);
        }

        internal static void CheckAttributes(FileAttributes flags, string name)
        {
            // An adjacent temporary file need not inherit the original file's EFS encryption.
            if ((flags & FileAttributes.Encrypted) != 0)
                throw new InvalidDataException(name + " 使用 Windows 文件加密，请保留加密并手动配置。未激活。");
            if ((flags & (FileAttributes.Directory | FileAttributes.ReparsePoint | FileAttributes.ReadOnly)) != 0)
                throw new InvalidDataException("无法写入 " + name + "，请检查同名目录、链接和权限。未激活。");
        }

        string TempPath()
        {
            return Path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        }

        static FileStream PrivateFile(string path)
        {
            // The original config can be more restricted than its directory.
            var acl = new FileSecurity();
            acl.SetAccessRuleProtection(true, false);
            using (var user = WindowsIdentity.GetCurrent())
                acl.AddAccessRule(new FileSystemAccessRule(user.User, FileSystemRights.FullControl, AccessControlType.Allow));
            return new FileStream(path, FileMode.CreateNew, FileSystemRights.Write, FileShare.Read, 4096, FileOptions.None, acl);
        }

        public void CheckReplace()
        {
            if (Before != null && After != null && Before.SequenceEqual(After)) return;
            try
            {
                if (Before != null)
                    using (new FileStream(Path, FileMode.Open, FileSystemRights.Read | FileSystemRights.Delete,
                        FileShare.ReadWrite | FileShare.Delete, 1, FileOptions.None)) { }
                // Check the longest rollback path before activation invalidates the old key.
                using (new FileStream(TempPath() + ".recovery.second", FileMode.CreateNew,
                    FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose)) { }
                if (After != null)
                {
                    staged = PrivateFile(TempPath());
                    staged.Write(After, 0, After.Length);
                    staged.Flush(true);
                }
            }
            catch (PathTooLongException)
            {
                throw new InvalidDataException("配置文件的备份路径过长。请使用手动配置。未激活。");
            }
            catch (Exception e)
            {
                if (!(e is IOException || e is UnauthorizedAccessException)) throw;
                throw new InvalidDataException("请检查磁盘空间、文件占用和替换权限：" + System.IO.Path.GetFileName(Path) + "。未激活。");
            }
        }

        public void DiscardStage()
        {
            if (staged == null) return;
            // An external reader may deny deletion. Preserve the activation error and clean the other files.
            try
            {
                var temp = staged.Name;
                staged.Dispose();
                File.Delete(temp);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        public void Write(byte[] expected, byte[] value)
        {
            if (expected == null ? File.Exists(Path) :
                !File.Exists(Path) || !expected.SequenceEqual(File.ReadAllBytes(Path)))
                throw new InvalidDataException("配置刚被其他程序修改，已停止。请在 Phase 核对密钥状态。");
            if (expected != null && value != null && expected.SequenceEqual(value)) return;
            string temp = staged == null ? TempPath() : staged.Name;
            try
            {
                if (staged != null)
                {
                    staged.Dispose();
                    staged = null;
                }
                else if (value != null)
                    using (var output = PrivateFile(temp))
                    {
                        output.Write(value, 0, value.Length);
                        output.Flush(true);
                    }
                if (expected == null) { File.Move(temp, Path); return; }
                var saved = temp + ".recovery";
                if (value == null) File.Move(Path, saved);
                else Replace(temp, saved);
                VerifyReplaced(saved, expected, value);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        void Replace(string source, string saved)
        {
            try { File.Replace(source, Path, saved); }
            catch
            {
                RestoreMissing(saved);
                throw;
            }
        }

        internal void RestoreMissing(string saved)
        {
            // ReplaceFile can move the original to the backup before reporting a failure.
            if (!File.Exists(Path) && File.Exists(saved)) File.Move(saved, Path);
        }

        internal void VerifyReplaced(string saved, byte[] expected, byte[] written)
        {
            try
            {
                if (expected.SequenceEqual(File.ReadAllBytes(saved))) { File.Delete(saved); return; }
            }
            catch (Exception error)
            {
                // A writer can share delete access (replacement succeeds) but still prevent verification.
                if (!(error is IOException || error is UnauthorizedAccessException)) throw;
            }
            // Restore the file actually displaced. If another edit wins again, keep both versions.
            if (!File.Exists(Path)) File.Move(saved, Path);
            else if (written != null && written.SequenceEqual(File.ReadAllBytes(Path)))
            {
                var second = saved + ".second";
                // ReplaceFile requires exclusive access to its source. A rename permits an open writer.
                File.Move(Path, second);
                try { File.Move(saved, Path); }
                catch { RestoreMissing(second); throw; }
                if (written.SequenceEqual(File.ReadAllBytes(second))) File.Delete(second);
            }
            throw new InvalidDataException("保存期间另有改动。请检查旁边的 .recovery 文件。");
        }
    }

    static class Install
    {
        public const string ProgramName = "PhaseCodex.exe";
        const string KeyName = "phase.key";
        const string Marker = "# Phase Codex";
        static readonly Encoding Utf8 = new UTF8Encoding(false, true);

        static MethodInfo EmbeddedParser()
        {
            // No static reference: the CLR would probe the download folder before AssemblyResolve.
            using (var stream = typeof(Install).Assembly.GetManifestResourceStream("Tomlyn.dll"))
            using (var reader = new BinaryReader(stream))
                return Assembly.Load(reader.ReadBytes((int)stream.Length)).GetType("Tomlyn.Toml", true)
                    .GetMethods().Single(m => m.Name == "ToModel" && !m.IsGenericMethod &&
                        m.GetParameters().Length == 3 && m.GetParameters()[0].ParameterType == typeof(string));
        }

        public static int PrintToken(string folder)
        {
            try
            {
                var data = File.ReadAllBytes(Path.Combine(folder, KeyName));
                var key = ProtectedData.Unprotect(data, null, DataProtectionScope.CurrentUser);
                Console.WriteLine(Utf8.GetString(key));
                return 0;
            }
            catch { return 1; }
        }

        static string Text(Edit e)
        {
            return e.Before == null ? "" : Utf8.GetString(e.Before);
        }

        static Table Parse(MethodInfo parser, string config)
        {
            try
            {
                return (Table)parser.Invoke(null, new object[] { config.TrimStart('\uFEFF'), null, null });
            }
            catch (TargetInvocationException)
            {
                throw new InvalidDataException("无法安全合并配置。请检查系统和个人的 Codex 配置，未激活。");
            }
        }

        static Table Section(Table parent, string name)
        {
            object t;
            if (!parent.TryGetValue(name, out t)) return new Dictionary<string, object>();
            if (t is Table) return (Table)t;
            throw new InvalidDataException("已有配置格式不兼容，请先检查系统和个人的 Codex 配置，未激活。");
        }

        static bool Matches(Table table, string key, string expected)
        {
            object value;
            return table.TryGetValue(key, out value) && expected.Equals(value);
        }

        public static void CheckOtherConfig(string path, MethodInfo parser = null)
        {
            // Codex merges provider tables across config layers, including conflicting credentials.
            try
            {
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("其他 Codex 配置使用了链接，请检查后手动配置。未激活。");
                using (var file = File.OpenRead(path))
                using (var reader = new StreamReader(file, Utf8, false))
                {
                    if (file.Length > 4 * 1024 * 1024)
                        throw new InvalidDataException("其他 Codex 配置超过 4 MiB，请手动配置。未激活。");
                    var config = Parse(parser ?? EmbeddedParser(), reader.ReadToEnd());
                    if (Path.GetFileName(path) == "requirements.toml" &&
                        config.ContainsKey("model_provider") && !Matches(config, "model_provider", "phase"))
                        throw new InvalidDataException("系统要求使用其他模型提供商。请联系管理员核对，未激活。");
                    if (Section(config, "model_providers").ContainsKey("phase") ||
                        Section(config, "profiles").ContainsKey("phase"))
                        throw new InvalidDataException("其他 Codex 配置已有同名设置，请核对 " + Path.GetFileName(path) + "。未激活。");
                }
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }

        static bool SetProvider(Edit config, string site, string executable)
        {
            var original = Text(config);
            string command = executable.Replace('\\', '/');
            if (command.Any(char.IsControl) || command.Contains("\""))
                throw new InvalidDataException("无法使用当前的配置助手路径。");
            var parser = EmbeddedParser();
            foreach (var path in Directory.EnumerateFiles(Path.GetDirectoryName(config.Path), "*.config.toml"))
                if (!Path.GetFileName(path).Equals("phase.config.toml", StringComparison.OrdinalIgnoreCase))
                    CheckOtherConfig(path, parser);
            var parsed = Parse(parser, original);
            if (Matches(parsed, "profile", "phase") || Section(parsed, "profiles").ContainsKey("phase"))
                throw new InvalidDataException("请先迁移 config.toml 中旧版 Phase 的 profile 或 profiles 设置。未激活。");
            var installed = Section(parsed, "model_providers").ContainsKey("phase");
            if (installed && !original.Contains(Marker + " begin"))
                throw new InvalidDataException("已有同名配置或 Phase 配置被改动。请先检查 .codex/config.toml，未激活。");
            if (!installed)
            {
                string block = Marker + " begin\n" +
                    "[model_providers.phase]\nname = \"Phase\"\nbase_url = \"" + site + "codex/v1\"\n" +
                    "wire_api = \"responses\"\n[model_providers.phase.auth]\n" +
                    "command = \"" + command + "\"\nargs = [\"token\"]\n";
                var line = original.Contains("\r\n") ? "\r\n" : "\n";
                original += (original.Length > 0 && !original.EndsWith("\n") ? line : "") + block.Replace("\n", line);
                parsed = Parse(parser, original);
            }
            var provider = Section(Section(parsed, "model_providers"), "phase");
            var auth = Section(provider, "auth");
            object args;
            if (provider.Count != 4 || !Matches(provider, "name", "Phase") ||
                !Matches(provider, "base_url", site + "codex/v1") || !Matches(provider, "wire_api", "responses") ||
                auth.Count != 2 || !Matches(auth, "command", command) ||
                !auth.TryGetValue("args", out args) || !(args is IList<object>) ||
                !((IList<object>)args).SequenceEqual(new object[] { "token" }))
                throw new InvalidDataException("Phase 配置与本次下载不一致，请检查 .codex/config.toml，未激活。");
            config.After = Utf8.GetBytes(original);
            return installed;
        }

        public static string Apply(string home, string folder, string binary, Activation package, Func<Access> redeem)
        {
            package.Validate();
            Directory.CreateDirectory(home);
            Directory.CreateDirectory(folder);
            using (new FileStream(Path.Combine(folder, "setup.lock"), FileMode.CreateNew,
                FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose))
            {
                var app = new Edit(folder, ProgramName);
                var key = new Edit(folder, KeyName);
                var config = new Edit(home, "config.toml");
                var profile = new Edit(home, "phase.config.toml");
                if (!SetProvider(config, package.site, app.Path) && (app.Before != null || key.Before != null))
                    throw new InvalidDataException("本机已存在未关联的助手文件。请核对原配置，未激活。");
                const string prefix = Marker + "\nmodel_provider = \"phase\"\nmodel = \"";
                if (profile.Before != null && !Regex.IsMatch(Text(profile).Replace("\r\n", "\n"),
                        @"\A" + Regex.Escape(prefix) + "[\\w.-]+\"\\n\\z"))
                    throw new InvalidDataException("已有自己的 phase.config.toml，未激活。请先保留或改名。");
                app.After = File.ReadAllBytes(binary);
                var edits = new[] { app, config, profile, key };
                var applied = new Stack<Edit>();
                Access access = null;
                try
                {
                    foreach (var edit in edits) edit.CheckReplace();
                    try
                    {
                        var probe = ProtectedData.Protect(new byte[1], null, DataProtectionScope.CurrentUser);
                        ProtectedData.Unprotect(probe, null, DataProtectionScope.CurrentUser);
                    }
                    catch (CryptographicException)
                    {
                        throw new InvalidDataException("当前 Windows 用户无法加密或读取密钥。请检查登录状态，未激活。");
                    }
                    access = redeem();
                    var model = access.ClientModel();
                    profile.After = Utf8.GetBytes(prefix + model + "\"\n");
                    key.After = ProtectedData.Protect(Utf8.GetBytes(access.key), null, DataProtectionScope.CurrentUser);
                    foreach (var edit in edits)
                    {
                        edit.Write(edit.Before, edit.After);
                        applied.Push(edit);
                    }
                    return model;
                }
                catch
                {
                    if (access == null) throw;
                    bool restored = true;
                    foreach (var edit in applied)
                    {
                        try { edit.Write(edit.After, edit.Before); }
                        catch { restored = false; }
                    }
                    throw new InvalidDataException(restored
                        ? "密钥已刷新，但写入失败。请检查权限和配置旁的 .recovery 文件，重新下载配置。"
                        : "密钥已刷新，配置未全部恢复。请在 Phase 撤销密钥，检查原文件和 .recovery 备份。");
                }
                finally
                {
                    foreach (var edit in edits) edit.DiscardStage();
                }
            }
        }
    }
}
