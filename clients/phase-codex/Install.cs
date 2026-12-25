using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using Table = System.Collections.Generic.IDictionary<string, object>;

namespace PhaseCodex
{
    // Optional lines of the Phase provider. An older site lacks what they turn on, so ask it before adding them.
    [Flags]
    enum Extra { None = 0, Socket = 1, Tools = 2 }

    sealed class Edit
    {
        public readonly string Path;
        public readonly byte[] Before;
        public byte[] After;

        public Edit(string folder, string name)
        {
            Path = System.IO.Path.Combine(folder, name);
            FileAttributes flags;
            try { flags = File.GetAttributes(Path); }
            catch (FileNotFoundException) { return; }
            CheckAttributes(flags, name);
            if (new FileInfo(Path).Length > 4 * 1024 * 1024)
                throw new InvalidDataException(name + " 超过 4 MiB，请手动配置。");
            Before = File.ReadAllBytes(Path);
        }

        internal static void CheckAttributes(FileAttributes flags, string name)
        {
            // An adjacent temporary file need not inherit the original file's EFS encryption.
            if ((flags & FileAttributes.Encrypted) != 0)
                throw new InvalidDataException(name + " 使用 Windows 文件加密，请保留加密并手动配置。");
            if ((flags & (FileAttributes.Directory | FileAttributes.ReparsePoint | FileAttributes.ReadOnly)) != 0)
                throw new InvalidDataException("无法写入 " + name + "，请检查同名目录、链接和权限。");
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

        public void Write(byte[] expected, byte[] value, bool backup = false)
        {
            if (expected == null ? File.Exists(Path) :
                !File.Exists(Path) || !expected.SequenceEqual(File.ReadAllBytes(Path)))
                throw new InvalidDataException("配置刚被其他程序修改，已停止。请核对原配置后再试。");
            if (expected != null && value != null && expected.SequenceEqual(value)) return;
            string temp = TempPath();
            try
            {
                if (value != null)
                    using (var output = PrivateFile(temp))
                    {
                        output.Write(value, 0, value.Length);
                        output.Flush(true);
                    }
                if (expected == null) { File.Move(temp, Path); return; }
                var saved = temp + (backup ? ".phase.bak" : ".recovery");
                if (value == null) File.Move(Path, saved);
                else Replace(temp, saved);
                VerifyReplaced(saved, expected, value, backup);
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

        internal void VerifyReplaced(string saved, byte[] expected, byte[] written, bool backup = false)
        {
            try
            {
                if (expected.SequenceEqual(File.ReadAllBytes(saved))) { if (!backup) File.Delete(saved); return; }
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
            throw new InvalidDataException("保存期间另有改动。请检查同目录的备份文件。");
        }
    }

    static class Install
    {
        public const string KeyName = "PHASE_CODEX_KEY";
        // Codex offers its picture and search tools to a custom provider only with these. The marker is no secret.
        const string Search = "supports_standalone_web_search", Marker = "x-openai-actor-authorization", MarkerValue = "local-image-extension";
        static readonly Encoding Utf8 = new UTF8Encoding(false, true);
        static readonly MethodInfo Parser = EmbeddedParser();

        public static string Origin(string text)
        {
            Uri url;
            text = (text ?? "").Trim();
            if (!Regex.IsMatch(text, @"\Ahttps://(?:[A-Za-z0-9.-]+|\[[a-fA-F0-9:]+\])(?::[0-9]{1,5})?(?:/codex/v1)?/?\z") ||
                !Uri.TryCreate(text, UriKind.Absolute, out url) || url.Port == 0 || url.Host.Length > 253)
                throw new InvalidDataException("请粘贴 Phase「本地 Codex」中的 HTTPS 接口地址。");
            return url.GetLeftPart(UriPartial.Authority);
        }

        // A browser may append " (1)" to a repeated download. This is only a suggestion for a new setup.
        internal static string DownloadUrl(string filename)
        {
            var match = Regex.Match(filename, @"\APhaseCodex \(([a-zA-Z0-9._\[\]-]+)\)(?: \([0-9]+\))?\.exe\z");
            if (!match.Success) return "";
            var site = "https://" + match.Groups[1].Value.Replace('_', ':');
            try { return Origin(site) == site ? site + "/codex/v1" : ""; }
            catch (InvalidDataException) { return ""; }
        }

        public static string ConfiguredUrl(string home, out bool desktopLogin, out Extra missing)
        {
            desktopLogin = false;
            missing = Extra.None;
            if (!Directory.Exists(home)) return "";
            var provider = Section(Section(Parse(Text(new Edit(home, "config.toml"))), "model_providers"), "phase");
            desktopLogin = Matches(provider, "requires_openai_auth", true);
            object url;
            if (!Matches(provider, "env_key", KeyName) || !provider.TryGetValue("base_url", out url) || !(url is string))
                return "";
            var site = Origin((string)url) + "/codex/v1";
            if (!Managed(provider, site)) return site;
            if (!provider.ContainsKey("supports_websockets")) missing |= Extra.Socket;
            if (!provider.ContainsKey(Search) || !provider.ContainsKey("http_headers")) missing |= Extra.Tools;
            return site;
        }

        static MethodInfo EmbeddedParser()
        {
            // No static reference: the CLR would probe the download folder before AssemblyResolve.
            using (var stream = typeof(Install).Assembly.GetManifestResourceStream("Tomlyn.dll"))
            using (var reader = new BinaryReader(stream))
                return Assembly.Load(reader.ReadBytes((int)stream.Length)).GetType("Tomlyn.Toml", true)
                    .GetMethods().Single(m => m.Name == "ToModel" && !m.IsGenericMethod &&
                        m.GetParameters().Length == 3 && m.GetParameters()[0].ParameterType == typeof(string));
        }

        static string Text(Edit e)
        {
            return e.Before == null ? "" : Utf8.GetString(e.Before);
        }

        static Table Parse(string config)
        {
            try
            {
                return (Table)Parser.Invoke(null, new object[] { config.TrimStart('\uFEFF'), null, null });
            }
            catch (TargetInvocationException)
            {
                throw new InvalidDataException("无法安全合并配置。请检查系统和个人的 Codex 配置。");
            }
        }

        static Table Section(Table parent, string name)
        {
            object t;
            if (!parent.TryGetValue(name, out t)) return new Dictionary<string, object>();
            if (t is Table) return (Table)t;
            throw new InvalidDataException("已有配置格式不兼容，请先检查系统和个人的 Codex 配置。");
        }

        static bool Matches(Table table, string key, object expected)
        {
            object value;
            return table.TryGetValue(key, out value) && expected.Equals(value);
        }

        public static void CheckOtherConfig(string path)
        {
            // Codex merges provider tables across config layers, including conflicting credentials.
            try
            {
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("其他 Codex 配置使用了链接，请检查后手动配置。");
                using (var file = File.OpenRead(path))
                using (var reader = new StreamReader(file, Utf8, false))
                {
                    if (file.Length > 4 * 1024 * 1024)
                        throw new InvalidDataException("其他 Codex 配置超过 4 MiB，请手动配置。");
                    var config = Parse(reader.ReadToEnd());
                    if (Path.GetFileName(path) == "requirements.toml" &&
                        config.ContainsKey("model_provider") && !Matches(config, "model_provider", "phase"))
                        throw new InvalidDataException("系统要求使用其他模型提供商。请联系管理员核对。");
                    var providers = Section(config, "model_providers");
                    CheckVariable(providers);
                    if (providers.ContainsKey("phase"))
                        throw new InvalidDataException("其他 Codex 配置已有同名设置，请核对 " + Path.GetFileName(path) + "。");
                }
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }

        static void CheckVariable(Table providers)
        {
            foreach (var key in providers.Keys)
                if (key != "phase" && Matches(Section(providers, key), "env_key", KeyName))
                    throw new InvalidDataException("另一个提供商已引用 PHASE_CODEX_KEY，请先核对原有配置。");
        }

        static bool Managed(Table provider, string url)
        {
            var options = new[] { "requires_openai_auth", "supports_websockets", Search }.Where(provider.ContainsKey).ToArray();
            object headers;
            var marked = provider.TryGetValue("http_headers", out headers);
            var table = headers as Table;
            if (marked && (table == null || table.Count != 1 || !Matches(table, Marker, MarkerValue))) return false;
            return provider.Count == 4 + options.Length + (marked ? 1 : 0) && options.All(k => provider[k] is bool) &&
                Matches(provider, "name", "Phase") && Matches(provider, "base_url", url) &&
                Matches(provider, "wire_api", "responses") && Matches(provider, "env_key", KeyName);
        }

        // Change only a conventional Phase table. Reparse so a match in a comment or multiline string cannot pass.
        static Match Header(string text, string field)
        {
            var header = Regex.Matches(text, @"(?m)^[\uFEFF \t]*\[model_providers\.phase\][ \t]*(?:#[^\r\n]*)?\r?\n");
            if (header.Count != 1) throw new InvalidDataException("请手动修改 Phase 提供商下的 " + field + "。");
            return header[0];
        }

        static string AddLine(string text, string field, string value)
        {
            var header = Header(text, field);
            return text.Insert(header.Index + header.Length, field + " = " + value + (header.Value.EndsWith("\r\n") ? "\r\n" : "\n"));
        }

        static string SetFlag(string text, string field, bool present, bool enabled)
        {
            var header = Header(text, field);
            var start = header.Index + header.Length;
            var flag = enabled ? "true" : "false";
            if (present)
            {
                var next = new Regex(@"(?m)^[ \t]*\[").Match(text, start);
                var table = text.Substring(start, (next.Success ? next.Index : text.Length) - start);
                var found = Regex.Matches(table, @"(?m)^[ \t]*" + field + @"[ \t]*=[ \t]*(true|false)(?=[ \t]*(?:#.*)?\r?$)");
                if (found.Count != 1) throw new InvalidDataException("请手动修改 Phase 提供商下的 " + field + "。");
                var value = found[0].Groups[1];
                text = text.Remove(start + value.Index, value.Length).Insert(start + value.Index, flag);
            }
            else text = AddLine(text, field, flag);
            var provider = Section(Section(Parse(text), "model_providers"), "phase");
            if (!Matches(provider, field, enabled)) throw new InvalidDataException("未能核对 Phase 的 " + field + " 设置。");
            return text;
        }

        static void SetProvider(Edit config, string url, bool? desktopLogin, bool keepKey, Extra add)
        {
            var original = Text(config);
            foreach (var path in Directory.EnumerateFiles(Path.GetDirectoryName(config.Path), "*.config.toml"))
                CheckOtherConfig(path);
            var providers = Section(Parse(original), "model_providers");
            CheckVariable(providers);
            if (!providers.ContainsKey("phase"))
            {
                if (keepKey) throw new InvalidDataException("请先配置 Phase 个人密钥。");
                string block = "[model_providers.phase]\nname = \"Phase\"\nbase_url = \"" + url + "\"\n" +
                    "wire_api = \"responses\"\nenv_key = \"" + KeyName + "\"\n";
                var line = original.Contains("\r\n") ? "\r\n" : "\n";
                original += (original.Length > 0 && !original.EndsWith("\n") ? line : "") + block.Replace("\n", line);
                providers = Section(Parse(original), "model_providers");
            }
            var provider = Section(providers, "phase");
            if (!Managed(provider, url))
                throw new InvalidDataException("已有同名提供商的设置不同，请核对 .codex/config.toml 中的 Phase。");
            if (desktopLogin.HasValue && desktopLogin.Value != Matches(provider, "requires_openai_auth", true))
                original = SetFlag(original, "requires_openai_auth", provider.ContainsKey("requires_openai_auth"), desktopLogin.Value);
            if ((add & Extra.Socket) != 0 && !provider.ContainsKey("supports_websockets"))
                original = SetFlag(original, "supports_websockets", false, true);
            if ((add & Extra.Tools) != 0 && !provider.ContainsKey(Search))
                original = SetFlag(original, Search, false, true);
            if ((add & Extra.Tools) != 0 && !provider.ContainsKey("http_headers"))
                original = AddLine(original, "http_headers", "{ \"" + Marker + "\" = \"" + MarkerValue + "\" }");
            if (!Managed(Section(Section(Parse(original), "model_providers"), "phase"), url))
                throw new InvalidDataException("未能核对 Phase 的设置，没有保存。");
            config.After = Utf8.GetBytes(keepKey ? original : SetDefault(original));
        }

        // New conversations start on Phase. ChatGPT keeps each existing conversation on the provider it began with.
        static string SetDefault(string text)
        {
            var root = Parse(text);
            if (Matches(root, "model_provider", "phase")) return text;
            // Root keys come before the first table header; skip a byte order mark.
            var tables = Regex.Match(text, @"^[ \t]*\[", RegexOptions.Multiline);
            var end = tables.Success ? tables.Index : text.Length;
            var key = new Regex(@"^([ \t]*)model_provider[ \t]*=[^\r\n]*", RegexOptions.Multiline);
            var lines = key.Matches(text.Substring(0, end));
            var start = text.Length > 0 && text[0] == '﻿' ? 1 : 0;
            var line = text.Contains("\r\n") ? "\r\n" : "\n";
            var result = lines.Count == 1
                ? key.Replace(text, "$1model_provider = \"phase\"", 1, lines[0].Index)
                : text.Insert(start, "model_provider = \"phase\"" + line);
            var after = Parse(result);
            if (!Matches(after, "model_provider", "phase") || after.Count != root.Count + (lines.Count == 1 ? 0 : 1))
                throw new InvalidDataException("无法把 Phase 设为默认提供商，请核对 .codex/config.toml 开头的 model_provider。");
            return result;
        }

        internal static bool KeyFormat(string value)
        {
            return Regex.IsMatch(value ?? "", @"\A[a-zA-Z0-9_-]{43}\z");
        }

        public static void Apply(string home, string site, string key, Func<string> read, Action<string> write,
            bool? desktopLogin = null, Extra add = Extra.None)
        {
            var url = Origin(site) + "/codex/v1";
            var keepKey = (desktopLogin.HasValue || add != Extra.None) && key == "";
            if (!KeyFormat(keepKey ? read() : key))
                throw new InvalidDataException("请粘贴「本地 Codex」中完整的个人密钥。");
            Directory.CreateDirectory(home);
            if ((File.GetAttributes(home) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("配置目录使用了链接，请手动配置。");
            using (new FileStream(Path.Combine(home, "phase-setup.lock"), FileMode.CreateNew,
                FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose))
            {
                var config = new Edit(home, "config.toml");
                SetProvider(config, url, desktopLogin, keepKey, add);
                var previous = read();
                config.Write(config.Before, config.After, true);
                if (keepKey || previous == key) return;
                try
                {
                    write(key);
                    if (read() != key) throw new IOException();
                }
                catch
                {
                    bool restored = true;
                    try
                    {
                        if (read() == key) write(previous);
                        restored = read() == previous;
                    }
                    catch { restored = false; }
                    try { config.Write(config.After, config.Before); }
                    catch { restored = false; }
                    throw new InvalidDataException(restored
                        ? "无法写入用户环境变量，已恢复原配置。请核对 Windows 当前用户权限。"
                        : "未能完整恢复，请检查 PHASE_CODEX_KEY、config.toml 和同目录备份。");
                }
            }
        }
    }
}
