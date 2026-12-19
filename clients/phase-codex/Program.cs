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
            try { if (native) url = Install.ConfiguredUrl(home); }
            catch (Exception) { }
            var app = new Application();
            RemoteTab remote = null;
            var dialog = Dialog(url, (site, key) => {
                if (!native)
                    throw new InvalidDataException("检测到自定义 CODEX_HOME。请按网页说明在该目录手动配置。");
                var system = Path.Combine(Environment.GetFolderPath(
                    Environment.SpecialFolder.CommonApplicationData), "OpenAI", "Codex");
                Install.CheckOtherConfig(Path.Combine(system, "requirements.toml"));
                Install.CheckOtherConfig(Path.Combine(system, "config.toml"));
                Install.Apply(home, site, key,
                    () => Environment.GetEnvironmentVariable(Install.KeyName, EnvironmentVariableTarget.User),
                    value => Environment.SetEnvironmentVariable(Install.KeyName, value, EnvironmentVariableTarget.User));
            }, shared => remote.Restart(shared), () => remote.ConfigurationChanged());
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

        internal static Window Dialog(string url, Action<string, string> apply, Func<bool, Task<bool>> restart, Action configured)
        {
            Window form;
            using (var input = typeof(Program).Assembly.GetManifestResourceStream("Assistant.xaml"))
                form = (Window)XamlReader.Load(input);
            form.MaxHeight = SystemParameters.WorkArea.Height;
            var local = (RadioButton)form.FindName("Local");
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
            // member leaves the second step (Done, the tray button, closing the window) or finishes without it.
            var connect = (CheckBox)form.FindName("Connect");
            bool pending = false, share = false;
            Action offerRestart = () => {
                pending = false;
                share = connect.IsChecked == true;
                local.IsChecked = true;
                ((TextBlock)form.FindName("Result")).Text = "设置完成";
                hint.Text = (share ? "ChatGPT 将与远程连接共用本机的 Codex 服务。\n" : "重启后新密钥生效。") +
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
                pending = false;
                saved.Visibility = Visibility.Collapsed;
                fields.Visibility = confirm.Visibility = Visibility.Visible;
                confirm.IsDefault = true;
                cancel.IsDefault = false;
                cancel.Content = "取消";
                error.Visibility = Visibility.Collapsed;
                if (site.Text == "") return;
                site.IsReadOnly = true;
                site.IsUndoEnabled = false;
                ((Border)form.FindName("SiteField")).Background = (System.Windows.Media.Brush)form.Resources["Soft"];
                pasteSite.Visibility = Visibility.Collapsed;
                ((TextBlock)form.FindName("SiteLocked")).Visibility = Visibility.Visible;
                ((TextBlock)form.FindName("TitleText")).Text = "更新密钥";
                ((TextBlock)form.FindName("GetKeyLabel")).Text = "管理个人密钥";
                ((TextBlock)form.FindName("KeyLabel")).Text = "新个人密钥";
                ((TextBlock)form.FindName("KeyHint")).Text = "粘贴新的个人密钥";
                confirm.Content = "更新密钥";
            };
            site.Text = url;
            edit();
            form.Loaded += (sender, args) => { if (site.IsReadOnly) key.Focus(); else site.Focus(); };
            form.IsVisibleChanged += (sender, args) => {
                if (form.IsVisible) return;
                key.Clear();
                if (saved.Visibility == Visibility.Visible) edit();
            };
            local.Unchecked += (sender, args) => show(false);
            confirm.Click += async (sender, args) => {
                show(false);
                if (pending)
                {
                    ((RadioButton)form.FindName("Remote")).IsChecked = true;
                    return;
                }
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
                    hint.Text = share ? "配置已保存。请到「远程连接」核对站点和授权，待站点在线后点「连接桌面版」。" :
                        "配置已保存。请先完成任务，再从系统托盘完全退出 ChatGPT 并重新打开，新对话会使用 Phase。";
                    ((TextBlock)form.FindName("Result")).Text = share ? "未能连接桌面版" : "请手动重启 ChatGPT";
                    return;
                }
                var location = site.Text.Trim();
                var value = key.Password.Trim();
                confirm.Content = "正在保存…";
                try
                {
                    await Task.Run(() => apply(location, value));
                    configured();
                    key.Clear();
                    site.Text = Install.Origin(location) + "/codex/v1";
                    fields.Visibility = Visibility.Collapsed;
                    saved.Visibility = Visibility.Visible;
                    ((TextBlock)form.FindName("Result")).Text = "配置已保存";
                    hint.Text = "远程连接用于在手机或网页上接续本机的 Codex 任务，不需要可以直接完成。";
                    cancel.Content = "完成";
                    confirm.Content = "设置远程连接";
                    pending = true;
                }
                catch (Exception ex)
                {
                    error.Text = ex is InvalidDataException ? ex.Message :
                        "保存失败，请检查磁盘空间、文件占用和 .codex 的读写权限。";
                    error.Visibility = Visibility.Visible;
                    confirm.Content = site.IsReadOnly ? "更新密钥" : "保存配置";
                }
                form.IsEnabled = true;
                if (saved.Visibility == Visibility.Visible) confirm.Focus();
                else key.Focus();
            };
            return form;
        }
    }
}
