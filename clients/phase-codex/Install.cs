using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Tomlyn;
using Tomlyn.Model;

namespace PhaseCodex
{
    // A config may change while the activation request is in flight. Never overwrite a newer edit.
    sealed class Edit
    {
        public readonly string Path;
        public readonly byte[] Before;
        public byte[] After;

        public Edit(string folder, string name)
        {
            Path = System.IO.Path.Combine(folder, name);
            if (!File.Exists(Path)) return;
            var info = new FileInfo(Path);
            if ((info.Attributes & (FileAttributes.ReparsePoint | FileAttributes.ReadOnly)) != 0 ||
                info.Length > 4 * 1024 * 1024)
                throw new IOException();
            Before = File.ReadAllBytes(Path);
        }

        public void Write(byte[] expected, byte[] value)
        {
            if (expected == null ? File.Exists(Path) :
                !File.Exists(Path) || !expected.SequenceEqual(File.ReadAllBytes(Path)))
                throw new InvalidDataException("配置刚被其他程序修改，已停止。请在 Phase 核对密钥状态。");
            if (expected != null && value != null && expected.SequenceEqual(value)) return;
            string temp = Path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                if (value != null) File.WriteAllBytes(temp, value);
                if (expected == null) { File.Move(temp, Path); return; }
                var saved = temp + ".recovery";
                if (value == null) File.Move(Path, saved);
                else File.Replace(temp, Path, saved);
                VerifyReplaced(saved, expected, value);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }

        internal void VerifyReplaced(string saved, byte[] expected, byte[] written)
        {
            if (expected.SequenceEqual(File.ReadAllBytes(saved))) { File.Delete(saved); return; }
            // Restore the file actually displaced. If another edit wins again, keep both versions.
            if (!File.Exists(Path)) File.Move(saved, Path);
            else if (written != null && written.SequenceEqual(File.ReadAllBytes(Path)))
            {
                var second = saved + ".second";
                File.Replace(saved, Path, second);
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

        static Install()
        {
            AppDomain.CurrentDomain.AssemblyResolve += (sender, args) => {
                if (new AssemblyName(args.Name).Name != "Tomlyn") return null;
                using (var stream = typeof(Install).Assembly.GetManifestResourceStream("Tomlyn.dll"))
                using (var reader = new BinaryReader(stream))
                    return Assembly.Load(reader.ReadBytes((int)stream.Length));
            };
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

        static void ValidateProvider(string rest, string merged)
        {
            try
            {
                var existing = Toml.ToModel(rest.TrimStart('\uFEFF'));
                foreach (var name in new[] { "model_providers", "profiles" })
                {
                    object table;
                    if (existing.TryGetValue(name, out table) &&
                        (!(table is TomlTable) || ((TomlTable)table).ContainsKey("phase")))
                        throw new InvalidDataException("已有同名提供商或配置。请先检查 .codex/config.toml，未激活。");
                }
                var parsed = Toml.ToModel(merged.TrimStart('\uFEFF'));
                if (!((TomlTable)parsed["model_providers"]).ContainsKey("phase"))
                    throw new InvalidDataException("无法添加 Phase 提供商。");
            }
            catch (TomlException)
            {
                throw new InvalidDataException("无法安全合并配置。请检查 .codex/config.toml，未激活。");
            }
        }

        static void SetProvider(Edit config, string site, string executable)
        {
            var original = Text(config);
            string command = executable.Replace('\\', '/');
            if (command.Any(char.IsControl) || command.Contains("\""))
                throw new InvalidDataException("无法使用当前的配置助手路径。");
            string block = Marker + " begin\n" +
                "[model_providers.phase]\nname = \"Phase\"\nbase_url = \"" + site + "codex/v1\"\n" +
                "wire_api = \"responses\"\n[model_providers.phase.auth]\n" +
                "command = \"" + command + "\"\nargs = [\"token\"]\n" + Marker + " end\n";
            string normalized = original.Replace("\r\n", "\n");
            int start = normalized.IndexOf(block, StringComparison.Ordinal);
            bool installed = start >= 0 && (start == 0 || normalized[start - 1] == '\n');
            string rest = installed ? normalized.Remove(start, block.Length) : normalized;
            if (rest.Contains(Marker))
                throw new InvalidDataException("已有同名配置或 Phase 配置被改动。请先检查 .codex/config.toml，未激活。");
            var line = original.Contains("\r\n") ? "\r\n" : "\n";
            if (!installed)
                original += (original.Length > 0 && !original.EndsWith("\n") ? line : "") + block.Replace("\n", line);
            ValidateProvider(rest, original);
            config.After = Utf8.GetBytes(original);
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
                SetProvider(config, package.site, app.Path);
                if (!Text(config).Contains(Marker) && (app.Before != null || key.Before != null))
                    throw new InvalidDataException("本机已存在未关联的助手文件。请核对原配置，未激活。");
                const string prefix = Marker + "\nmodel_provider = \"phase\"\nmodel = \"";
                if (profile.Before != null && !Regex.IsMatch(Text(profile).Replace("\r\n", "\n"),
                        @"\A" + Regex.Escape(prefix) + "[\\w.-]+\"\\n\\z"))
                    throw new InvalidDataException("已有自己的 phase.config.toml，未激活。请先保留或改名。");
                app.After = File.ReadAllBytes(binary);
                var access = redeem();
                var model = access.ClientModel();
                profile.After = Utf8.GetBytes(prefix + model + "\"\n");
                key.After = ProtectedData.Protect(Utf8.GetBytes(access.key), null, DataProtectionScope.CurrentUser);

                var applied = new Stack<Edit>();
                try
                {
                    foreach (var edit in new[] { app, config, profile, key })
                    {
                        edit.Write(edit.Before, edit.After);
                        applied.Push(edit);
                    }
                }
                catch
                {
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
                return model;
            }
        }
    }
}
