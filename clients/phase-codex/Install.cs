using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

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
            if (value == null) { File.Delete(Path); return; }
            if (expected != null && expected.SequenceEqual(value)) return;
            string temp = Path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllBytes(temp, value);
                if (expected == null) File.Move(temp, Path);
                else File.Replace(temp, Path, null);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
        }
    }

    static class Install
    {
        public const string ProgramName = "PhaseCodex.exe";
        const string KeyName = "phase.key";
        const string Marker = "# Phase Codex";
        static readonly Encoding Utf8 = new UTF8Encoding(false, true);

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
            string compact = Regex.Replace(rest, "[\\t '\"\uFEFF]", "");
            if (rest.Contains(Marker) || Regex.IsMatch(compact,
                @"(?m)^(\[*(model_providers|profiles)\.phase[.\]=]|(model_providers|profiles|phase)=)"))
                throw new InvalidDataException("已有同名配置或 Phase 配置被改动。请先检查 .codex/config.toml，未激活。");
            var line = original.Contains("\r\n") ? "\r\n" : "\n";
            if (!installed)
                original += (original.Length > 0 && !original.EndsWith("\n") ? line : "") + block.Replace("\n", line);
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
                        ? "密钥已刷新，但写入失败。原配置已保留。请检查文件权限，重新下载配置。"
                        : "密钥已刷新，配置未全部恢复。请检查 .codex 下的两个配置文件并在 Phase 撤销密钥。");
                }
                return model;
            }
        }
    }
}
