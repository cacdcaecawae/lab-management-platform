using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Threading;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

namespace PhaseCodex
{
    static class Program
    {
        [STAThread]
        public static int Main(string[] args)
        {
            bool automatic = args.Length == 1 && args[0] == "--remote";
            if (!automatic && args.Length != 0) return 1;
            System.Windows.Forms.Application.EnableVisualStyles();
            try
            {
                bool first;
                string name;
                using (var user = System.Security.Principal.WindowsIdentity.GetCurrent())
                    name = @"Local\PhaseCodex-" + user.User.Value;
                var build = name + "-" + typeof(Program).Module.ModuleVersionId;
                using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset, name, out first))
                {
                    if (!first)
                    {
                        if (!automatic && !WakeSameBuild(build, signal))
                            MessageBox.Show("另一个版本的助手正在运行。请先保存工作并退出旧助手，再打开这个文件。" +
                                "\n\n已开启远程时，右键任务栏右下角的 Phase 图标，选「退出助手」。",
                                "Phase 配置助手", MessageBoxButton.OK, MessageBoxImage.Information);
                        return 0;
                    }
                    using (new EventWaitHandle(false, EventResetMode.ManualReset, build))
                        Run(signal, automatic);
                }
                return 0;
            }
            catch (Exception error)
            {
                MessageBox.Show(error is InvalidDataException ? error.Message :
                    "请检查 Windows 账户权限和 .codex/config.toml。", "Phase · Codex",
                    MessageBoxButton.OK, MessageBoxImage.Information);
                return 1;
            }
        }

        // Keep the original single-instance gate so older assistants cannot start a second bridge.
        internal static bool WakeSameBuild(string build, EventWaitHandle signal)
        {
            EventWaitHandle marker;
            if (!EventWaitHandle.TryOpenExisting(build, out marker)) return false;
            using (marker) return signal.Set();
        }

        static void Run(EventWaitHandle signal, bool automatic)
        {
            var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Phase", "Remote");
            var store = new DeviceStore(folder, DeviceStore.Register);
            if (automatic && !store.Login) return;
            if (!automatic && store.Login)
            {
                // Downloads carry the site in their name, so login autostart follows the copy the member opened.
                try { DeviceStore.Register(true); }
                catch (Exception) { }
            }
            var home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
            var native = UsesDefaultHome(Environment.GetEnvironmentVariable("CODEX_HOME"), home);
            string url = "";
            // A broken local provider must not prevent a device from being disconnected.
            bool desktopLogin = false, hasKey = false;
            Extra missing = Extra.None, offered = Extra.None;
            Func<string> readKey = () => Environment.GetEnvironmentVariable(Install.KeyName, EnvironmentVariableTarget.User);
            try
            {
                if (native) url = Install.ConfiguredUrl(home, out desktopLogin, out missing);
                hasKey = url != "" && Install.KeyFormat(readKey());
            }
            catch (Exception) { }
            var app = new Application();
            RemoteTab remote = null;
            var suggestion = store.Bound != null ? store.Bound.site + "/codex/v1" :
                Install.DownloadUrl(Path.GetFileName(typeof(Program).Assembly.Location));
            var dialog = Dialog(url, (site, key, login, update) => {
                if (!native)
                    throw new InvalidDataException("检测到自定义 CODEX_HOME。请按网页说明在该目录手动配置。");
                var system = Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.CommonApplicationData), "OpenAI", "Codex");
                Install.CheckOtherConfig(Path.Combine(system, "requirements.toml"));
                Install.CheckOtherConfig(Path.Combine(system, "config.toml"));
                var add = update ? offered : !hasKey && Install.KeyFormat(key) ? Supported(site, Extra.Socket | Extra.Tools) : Extra.None;
                Install.Apply(home, site, key, readKey,
                    value => Environment.SetEnvironmentVariable(Install.KeyName, value, EnvironmentVariableTarget.User), login, add);
                hasKey = true;
            }, () => remote.ConfigurationChanged(), desktopLogin, hasKey, suggestion);
            if (hasKey && missing != Extra.None)
            {
                // Don't interrupt editing or probe during a hidden Windows login.
                bool touched = false;
                dialog.PreviewMouseDown += (sender, args) => touched = true;
                dialog.PreviewKeyDown += (sender, args) => touched = true;
                dialog.IsVisibleChanged += async (sender, args) => {
                    if (!dialog.IsVisible || automatic || missing == Extra.None) return;
                    var wanted = missing;
                    missing = Extra.None;
                    offered = await Task.Run(() => Supported(url, wanted));
                    if (offered != Extra.None && !touched && dialog.IsVisible) OfferUpdate(dialog, offered);
                };
            }
            using (remote = new RemoteTab(dialog, store, url))
            {
                var wake = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
                wake.Tick += (sender, args) => { if (signal.WaitOne(0)) remote.Show(); };
                wake.Start();
                if (automatic)
                {
                    dialog.Opacity = 0;
                    dialog.Loaded += async (sender, args) => {
                        if (!automatic) return;
                        automatic = false;
                        dialog.Hide();
                        dialog.Opacity = 1;
                        await remote.Connect(true);
                    };
                }
                app.Run(dialog);
                wake.Stop();
            }
        }

        internal static Extra Supported(string site, Extra wanted)
        {
            var found = Extra.None;
            if ((wanted & Extra.Socket) != 0 && SupportsSocket(site)) found |= Extra.Socket;
            if ((wanted & Extra.Tools) != 0 && SupportsTools(site)) found |= Extra.Tools;
            return found;
        }

        // Asked without a key: a site that has the address refuses with 401, an older one answers 404.
        internal static bool SupportsTools(string site)
        {
            var request = WebRequest.CreateHttp(Install.Origin(site) + "/codex/v1/alpha/search");
            request.Method = "POST";
            request.ContentLength = 0;
            request.AllowAutoRedirect = false;
            request.Timeout = 3500;
            try
            {
                using (request.GetResponse()) return false;
            }
            catch (WebException ex)
            {
                using (var response = ex.Response as HttpWebResponse)
                    return response != null && response.StatusCode == HttpStatusCode.Unauthorized;
            }
        }

        internal static bool SupportsSocket(string site)
        {
            var request = WebRequest.CreateHttp(Install.Origin(site) + "/codex/v1/responses");
            request.AllowAutoRedirect = false;
            request.Timeout = 3500;
            request.Headers["X-Phase-Probe"] = "responses-v1";
            try
            {
                using (var response = (HttpWebResponse)request.GetResponse())
                    return response.StatusCode == HttpStatusCode.NoContent &&
                        response.Headers["X-Phase-Transport"] == "responses-v1";
            }
            catch (WebException ex)
            {
                if (ex.Response != null) ex.Response.Close();
                return false;
            }
        }

        internal static bool UsesDefaultHome(string other, string home)
        {
            return string.IsNullOrEmpty(other) ||
                String.Equals(other.Replace('/', '\\').TrimEnd('\\'), home, StringComparison.OrdinalIgnoreCase);
        }

        internal static void OpenSite(Window dialog, string site, bool history = false)
        {
            try
            {
                string url = Install.Origin(site) + (history ? "/codex#history" : "/codex");
                using (Process.Start(new ProcessStartInfo(url) { UseShellExecute = true })) { }
            }
            catch (InvalidDataException)
            {
                MessageBox.Show(dialog, "请先从 Phase 的「本地 Codex」粘贴完整的 HTTPS 接口地址。", "Phase");
            }
            catch (Exception) { MessageBox.Show(dialog, "未能打开浏览器，请从网站进入「本地 Codex」。", "Phase"); }
        }

        internal static void ShowRemote(Window form, bool remote)
        {
            ((TextBlock)form.FindName("TitleText")).Text = remote ? "Phase 设置" : "本地 Codex";
            ((FrameworkElement)form.FindName("Local")).Visibility = remote ? Visibility.Collapsed : Visibility.Visible;
            ((FrameworkElement)form.FindName("Remote")).Visibility = remote ? Visibility.Visible : Visibility.Collapsed;
        }

        internal static void OfferUpdate(Window form, Extra lines)
        {
            ShowRemote(form, false);
            ((TextBlock)form.FindName("TitleText")).Text = "有可用的配置更新";
            ((TextBlock)form.FindName("UpdateText")).Text = lines == Extra.Socket ? "启用增量传输，减少长对话重复上传" :
                lines == Extra.Tools ? "让 Codex 能画图和联网搜索" : "让 Codex 能画图和联网搜索，并减少长对话重复上传";
            ((FrameworkElement)form.FindName("Fields")).Visibility = Visibility.Collapsed;
            ((FrameworkElement)form.FindName("Update")).Visibility = Visibility.Visible;
            ((Button)form.FindName("Skip")).Content = "暂不更新";
        }

        internal static Window Dialog(string url, Action<string, string, bool?, bool> apply,
            Action configured, bool desktopLogin = false, bool hasKey = false, string suggestion = "")
        {
            Window form;
            using (var input = typeof(Program).Assembly.GetManifestResourceStream("Assistant.xaml"))
                form = (Window)XamlReader.Load(input);
            form.MaxHeight = SystemParameters.WorkArea.Height;
            var local = (FrameworkElement)form.FindName("Local");
            var site = (TextBox)form.FindName("Site");
            var key = (PasswordBox)form.FindName("Key");
            var plain = (TextBox)form.FindName("Plain");
            var reveal = (Button)form.FindName("Reveal");
            var error = (TextBlock)form.FindName("Error");
            var confirm = (Button)form.FindName("Save");
            var skip = (Button)form.FindName("Skip");
            var getKey = (Button)form.FindName("GetKey");
            var desktopFast = (CheckBox)form.FindName("DesktopFast");
            var summary = (TextBlock)form.FindName("LocalStatus");
            var pasteSite = (Button)form.FindName("PasteSite");
            var update = (FrameworkElement)form.FindName("Update");

            Action<bool> show = visible => {
                plain.Text = visible ? key.Password : "";
                plain.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
                key.Visibility = visible ? Visibility.Hidden : Visibility.Visible;
                reveal.Content = visible ? "\uED1A" : "\uE7B3";
                reveal.ToolTip = visible ? "隐藏密钥" : "显示密钥";
                AutomationProperties.SetName(reveal, (string)reveal.ToolTip);
            };
            key.PasswordChanged += (sender, args) => {
                show(false);
                bool empty;
                using (var password = key.SecurePassword) empty = password.Length == 0;
                reveal.Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
                ((TextBlock)form.FindName("KeyHint")).Visibility = empty ? Visibility.Visible : Visibility.Collapsed;
                error.Visibility = Visibility.Collapsed;
            };
            getKey.IsEnabled = false;
            site.TextChanged += (sender, args) => {
                ((TextBlock)form.FindName("SiteHint")).Visibility = site.Text == "" ? Visibility.Visible : Visibility.Collapsed;
                getKey.IsEnabled = !String.IsNullOrWhiteSpace(site.Text);
                error.Visibility = Visibility.Collapsed;
            };
            reveal.Click += (sender, args) => show(plain.Visibility != Visibility.Visible);
            form.Deactivated += (sender, args) => show(false);
            form.StateChanged += (sender, args) => show(false);
            form.PreviewKeyDown += (sender, args) => {
                if (args.Key == Key.Escape && form.IsEnabled) form.Close();
            };
            form.Closing += (sender, args) => { if (!form.IsEnabled) args.Cancel = true; };

            pasteSite.Click += (sender, args) => { site.Focus(); site.SelectAll(); site.Paste(); };
            ((Button)form.FindName("PasteKey")).Click += (sender, args) => {
                show(false);
                key.Focus();
                key.SelectAll();
                key.Paste();
            };
            getKey.Click += (sender, args) => OpenSite(form, site.Text);
            ((Button)form.FindName("About")).Click += (sender, args) => {
                using (var reader = new StreamReader(typeof(Program).Assembly.GetManifestResourceStream("Tomlyn.License")))
                    MessageBox.Show(form, reader.ReadToEnd(), "Phase 配置助手 · Tomlyn 开源许可");
            };
            Action edit = () => {
                update.Visibility = Visibility.Collapsed;
                ((FrameworkElement)form.FindName("Fields")).Visibility = Visibility.Visible;
                confirm.Content = "下一步";
                error.Visibility = Visibility.Collapsed;
                desktopFast.IsChecked = desktopLogin;
                if (url == "") return;
                site.IsReadOnly = true;
                site.IsUndoEnabled = false;
                ((Border)form.FindName("SiteField")).Background = (System.Windows.Media.Brush)form.Resources["Soft"];
                pasteSite.Visibility = Visibility.Collapsed;
                ((TextBlock)form.FindName("SiteLocked")).Visibility = Visibility.Visible;
                ((TextBlock)form.FindName("GetKeyLabel")).Text = "管理密钥 ↗";
                if (!hasKey) { summary.Text = "需要填写个人密钥"; return; }
                ((TextBlock)form.FindName("KeyLabel")).Text = "新个人密钥";
                ((TextBlock)form.FindName("KeyHint")).Text = "留空保留原密钥";
                summary.Text = "已配置 Phase" + (desktopLogin ? " · 需登录 ChatGPT" : "");
                skip.Content = "取消";
            };
            site.Text = url == "" ? suggestion : url;
            edit();
            ShowRemote(form, hasKey);
            form.Loaded += (sender, args) => {
                if (local.IsVisible) { if (site.Text != "") key.Focus(); else site.Focus(); }
            };
            form.IsVisibleChanged += (sender, args) => { if (!form.IsVisible) key.Clear(); };
            local.IsVisibleChanged += (sender, args) => { if (!local.IsVisible) show(false); };
            ((Button)form.FindName("EditLocal")).Click += (sender, args) => {
                edit();
                ShowRemote(form, false);
                if (site.IsReadOnly) key.Focus(); else site.Focus();
            };
            skip.Click += (sender, args) => {
                key.Clear();
                ShowRemote(form, true);
            };
            confirm.Click += async (sender, args) => {
                show(false);
                var location = site.Text.Trim();
                var value = key.Password.Trim();
                var login = desktopFast.IsChecked == true;
                bool? change = login == desktopLogin ? (bool?)null : login;
                var updating = update.IsVisible;
                if (value == "" && !change.HasValue && hasKey && !updating)
                {
                    ShowRemote(form, true);
                    return;
                }
                form.IsEnabled = false;
                confirm.Content = "正在保存…";
                try
                {
                    await Task.Run(() => apply(location, value, change, updating));
                    desktopLogin = login;
                    key.Clear();
                    site.Text = url = Install.Origin(location) + "/codex/v1";
                    hasKey = true;
                    edit();
                    if (updating) summary.Text = "配置已更新，密钥已保留。";
                    if (value.Length > 0) summary.Text = "新对话默认用 Phase，可在「设置 → 模型提供商」切换。";
                    configured();
                    ShowRemote(form, true);
                }
                catch (Exception ex)
                {
                    error.Text = ex is InvalidDataException ? ex.Message :
                        "保存失败，请检查磁盘空间、文件占用和 .codex 的读写权限。";
                    error.Visibility = Visibility.Visible;
                    confirm.Content = "下一步";
                }
                form.IsEnabled = true;
                if (local.IsVisible) key.Focus();
                else ((Button)form.FindName("Later")).Focus();
            };
            return form;
        }
    }
}
