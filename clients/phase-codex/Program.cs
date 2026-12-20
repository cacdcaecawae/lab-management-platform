using System;
using System.Diagnostics;
using System.IO;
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
                using (var signal = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.AutoReset, name, out first))
                {
                    if (!first) { if (!automatic) signal.Set(); return 0; }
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

        static void Run(System.Threading.EventWaitHandle signal, bool automatic)
        {
            var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Phase", "Remote");
            var store = new DeviceStore(folder, DeviceStore.Register);
            if (automatic && !store.Login) return;
            var home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
            var native = UsesDefaultHome(Environment.GetEnvironmentVariable("CODEX_HOME"), home);
            string url = "";
            // A broken local provider must not prevent a device from being disconnected.
            bool desktopLogin = false;
            try { if (native) url = Install.ConfiguredUrl(home, out desktopLogin); }
            catch (Exception) { }
            var app = new Application();
            RemoteTab remote = null;
            var dialog = Dialog(url, (site, key, login) => {
                if (!native)
                    throw new InvalidDataException("检测到自定义 CODEX_HOME。请按网页说明在该目录手动配置。");
                var system = Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.CommonApplicationData), "OpenAI", "Codex");
                Install.CheckOtherConfig(Path.Combine(system, "requirements.toml"));
                Install.CheckOtherConfig(Path.Combine(system, "config.toml"));
                Install.Apply(home, site, key,
                    () => Environment.GetEnvironmentVariable(Install.KeyName, EnvironmentVariableTarget.User),
                    value => Environment.SetEnvironmentVariable(Install.KeyName, value, EnvironmentVariableTarget.User), login);
            }, shared => remote.Restart(shared), () => remote.ConfigurationChanged(), desktopLogin);
            using (remote = new RemoteTab(dialog, store, url))
            {
                var wake = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
                wake.Tick += (sender, args) => { if (signal.WaitOne(0)) remote.Show(true); };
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
            ((FrameworkElement)form.FindName("Local")).Visibility = remote ? Visibility.Collapsed : Visibility.Visible;
            ((FrameworkElement)form.FindName("Remote")).Visibility = remote ? Visibility.Visible : Visibility.Collapsed;
        }

        internal static Window Dialog(string url, Action<string, string, bool?> apply, Func<bool, Task<bool>> restart,
            Action configured, bool desktopLogin = false)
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
            var cancel = (Button)form.FindName("Cancel");
            var fields = (FrameworkElement)form.FindName("Fields");
            var saved = (FrameworkElement)form.FindName("Saved");
            var hint = (TextBlock)form.FindName("RestartHint");
            var getKey = (Button)form.FindName("GetKey");
            var desktopFast = (CheckBox)form.FindName("DesktopFast");
            var result = (TextBlock)form.FindName("LocalResult");
            var defaultResult = result.Text;
            var pasteSite = (Button)form.FindName("PasteSite");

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
            site.TextChanged += (sender, args) => {
                ((TextBlock)form.FindName("SiteHint")).Visibility = site.Text == "" ? Visibility.Visible : Visibility.Collapsed;
                error.Visibility = Visibility.Collapsed;
            };
            reveal.Click += (sender, args) => show(plain.Visibility != Visibility.Visible);
            form.Deactivated += (sender, args) => show(false);
            form.StateChanged += (sender, args) => show(false);
            form.PreviewKeyDown += (sender, args) => {
                if (args.Key == Key.Escape && form.IsEnabled) form.Close();
            };
            // Two steps: the local provider, then the optional remote connection. The restart is offered once the
            // member finishes setup. Navigating back never restarts the desktop.
            var connect = (CheckBox)form.FindName("Connect");
            bool pending = false, share = false;
            Action offerRestart = () => {
                pending = false;
                share = connect.IsChecked == true;
                fields.Visibility = Visibility.Collapsed;
                saved.Visibility = Visibility.Visible;
                ShowRemote(form, false);
                ((TextBlock)form.FindName("Result")).Text = "设置完成";
                hint.Text = (share ? "ChatGPT 将与远程连接共用本机的 Codex 服务。\n" : "") +
                    "重启可能中断当前任务，请先保存工作。";
                cancel.Content = "稍后重启";
                confirm.Content = share ? "重启并连接" : "重启 ChatGPT";
                confirm.IsDefault = false;
                cancel.IsDefault = true;
                cancel.Focus();
            };
            ((Button)form.FindName("ShareDesktop")).Click += (sender, args) => {
                if (!pending) return;
                args.Handled = true;
                offerRestart();
            };
            form.Closing += (sender, args) => {
                if (!form.IsEnabled) args.Cancel = true;
                else if (pending && form.IsVisible) { args.Cancel = true; offerRestart(); }
            };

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
            cancel.Click += (sender, args) => form.Close();

            Action edit = () => {
                confirm.Content = "下一步";
                saved.Visibility = Visibility.Collapsed;
                fields.Visibility = confirm.Visibility = Visibility.Visible;
                confirm.IsDefault = true;
                cancel.IsDefault = false;
                cancel.Content = "取消";
                error.Visibility = Visibility.Collapsed;
                desktopFast.IsChecked = desktopLogin;
                if (site.Text == "") return;
                site.IsReadOnly = true;
                site.IsUndoEnabled = false;
                ((Border)form.FindName("SiteField")).Background = (System.Windows.Media.Brush)form.Resources["Soft"];
                pasteSite.Visibility = Visibility.Collapsed;
                ((TextBlock)form.FindName("SiteLocked")).Visibility = Visibility.Visible;
                ((TextBlock)form.FindName("TitleText")).Text = "Phase 设置";
                ((TextBlock)form.FindName("GetKeyLabel")).Text = "管理个人密钥";
                ((TextBlock)form.FindName("KeyLabel")).Text = "新个人密钥";
                ((TextBlock)form.FindName("KeyHint")).Text = "留空保留原密钥";
            };
            site.Text = url;
            edit();
            form.Loaded += (sender, args) => { if (site.IsReadOnly) key.Focus(); else site.Focus(); };
            form.IsVisibleChanged += (sender, args) => {
                if (form.IsVisible) return;
                key.Clear();
                if (saved.Visibility == Visibility.Visible) edit();
            };
            local.IsVisibleChanged += (sender, args) => { if (!local.IsVisible) show(false); };
            ((Button)form.FindName("Back")).Click += (sender, args) => {
                ShowRemote(form, false);
                if (site.IsReadOnly) key.Focus(); else site.Focus();
            };
            confirm.Click += async (sender, args) => {
                show(false);
                form.IsEnabled = false;
                if (saved.Visibility == Visibility.Visible)
                {
                    // A disconnect or a changed switch makes the previous confirmation stale.
                    if (share != (connect.IsChecked == true)) { form.IsEnabled = true; offerRestart(); return; }
                    confirm.Content = "正在重启…";
                    bool opened;
                    try { opened = await restart(share); }
                    catch { opened = false; }
                    form.IsEnabled = true;
                    if (opened) { form.Close(); return; }
                    cancel.Focus();
                    confirm.Visibility = Visibility.Collapsed;
                    cancel.Content = "关闭";
                    hint.Text = share ? "配置已保存。请在助手第二步核对站点和授权，待站点在线后点「连接桌面版」。" :
                        "配置已保存。请先完成任务，再从系统托盘完全退出 ChatGPT 并重新打开。";
                    ((TextBlock)form.FindName("Result")).Text = share ? "未能连接桌面版" : "请手动重启 ChatGPT";
                    return;
                }
                var location = site.Text.Trim();
                var value = key.Password.Trim();
                var login = desktopFast.IsChecked == true;
                bool? change = login == desktopLogin ? (bool?)null : login;
                // Changing only the remote connection needs neither a new Phase key nor a provider switch.
                if (value == "" && !change.HasValue && (site.IsReadOnly || location == ""))
                {
                    ShowRemote(form, true);
                    form.IsEnabled = true;
                    return;
                }
                confirm.Content = "正在保存…";
                try
                {
                    await Task.Run(() => apply(location, value, change));
                    desktopLogin = login;
                    configured();
                    result.Text = value.Length > 0 ? defaultResult : login
                        ? "重启后在 ChatGPT 中登录，选择 Phase 和支持 Fast 的模型。"
                        : "重启后 Phase 只需要个人密钥。";
                    key.Clear();
                    site.Text = Install.Origin(location) + "/codex/v1";
                    pending = true;
                    edit();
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
                else ((Button)form.FindName("Done")).Focus();
            };
            return form;
        }
    }
}
