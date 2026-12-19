using System;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using Forms = System.Windows.Forms;

namespace PhaseCodex
{
    sealed class RemoteTab : IDisposable
    {
        readonly Window form;
        readonly DeviceStore store;
        readonly Forms.NotifyIcon tray;
        readonly RadioButton page;
        readonly TextBox site;
        readonly TextBox folder;
        readonly Button choose;
        readonly Button done;
        readonly Button open;
        readonly CheckBox connect;
        readonly CheckBox login;
        readonly TextBlock status;
        Bridge current;
        bool quitting;

        public RemoteTab(Window form, DeviceStore store, string initialUrl)
        {
            this.form = form;
            this.store = store;
            page = (RadioButton)form.FindName("Remote");
            connect = (CheckBox)form.FindName("Connect");
            login = (CheckBox)form.FindName("Login");
            site = (TextBox)form.FindName("Origin");
            folder = (TextBox)form.FindName("Folder");
            choose = (Button)form.FindName("Choose");
            status = (TextBlock)form.FindName("Status");
            done = (Button)form.FindName("Done");
            open = (Button)form.FindName("OpenSite");

            var device = store.Bound;
            site.TextChanged += (sender, args) => ((TextBlock)form.FindName("OriginHint")).Visibility =
                site.Text == "" ? Visibility.Visible : Visibility.Collapsed;
            folder.TextChanged += (sender, args) => ((TextBlock)form.FindName("FolderHint")).Visibility =
                folder.Text == "" ? Visibility.Visible : Visibility.Collapsed;
            if (device != null)
            {
                site.Text = device.site;
                folder.Text = device.cwd;
            }
            else if (initialUrl != "") site.Text = Install.Origin(initialUrl);
            done.Click += (sender, args) => form.Close();
            open.Click += (sender, args) => Program.OpenSite(form, site.Text);
            choose.Click += (sender, args) => ChooseFolder();
            connect.Click += async (sender, args) => {
                if (connect.IsChecked == true) await Connect(false);
                else if (ConfirmStop()) Stop();
                else connect.IsChecked = true;
            };
            login.Click += (sender, args) => UpdateLogin(login.IsChecked == true);

            var menu = new Forms.ContextMenuStrip();
            menu.Items.Add("打开助手", null, (sender, args) => Show());
            menu.Items.Add("关闭远程", null, (sender, args) => { if (ConfirmStop()) Stop(); Show(); });
            menu.Items.Add("退出助手", null, (sender, args) => {
                if (form.IsEnabled && ConfirmStop(true)) { quitting = true; form.Close(); }
            });
            tray = new Forms.NotifyIcon {
                Icon = System.Drawing.Icon.ExtractAssociatedIcon(Forms.Application.ExecutablePath), ContextMenuStrip = menu
            };
            tray.DoubleClick += (sender, args) => Show();
            form.Closing += (sender, args) => {
                if (args.Cancel || quitting || current == null) return;
                args.Cancel = true;
                form.Hide();
            };
            page.Checked += (sender, args) => {
                if (site.Text != "") return;
                var address = ((TextBox)form.FindName("Site")).Text;
                try { site.Text = Install.Origin(address); }
                catch (InvalidDataException) { }
            };
            Status(store.Unreadable ? "未能读取本机授权。请核对 Windows 用户后重新授权。" : device == null
                ? "打开开关后，在浏览器中登录并授权这台电脑。"
                : "打开开关即可重新连接。");
        }

        void ChooseFolder()
        {
            using (var picker = new Forms.FolderBrowserDialog { Description = "选择允许本人远程操作的工作目录",
                ShowNewFolderButton = false, SelectedPath = folder.Text })
                if (picker.ShowDialog() == Forms.DialogResult.OK) folder.Text = picker.SelectedPath;
        }

        public void Show(bool local = false)
        {
            if (quitting) return;
            ((RadioButton)form.FindName(local ? "Local" : "Remote")).IsChecked = true;
            form.Show();
            form.WindowState = WindowState.Normal;
            form.Activate();
        }

        void Status(string text, bool online = false)
        {
            bool running = current != null;
            tray.Text = online ? "Phase · 远程已连接" : "Phase · 远程连接";
            tray.Visible = running;
            connect.IsChecked = running;
            site.IsReadOnly = running;
            choose.IsEnabled = !running;
            ((Border)form.FindName("RemoteField")).Background = running ?
                (System.Windows.Media.Brush)form.Resources["Soft"] : System.Windows.Media.Brushes.White;
            ((TextBlock)form.FindName("RemoteLocked")).Visibility = running ? Visibility.Visible : Visibility.Collapsed;
            ((TextBlock)form.FindName("Connected")).Visibility = online ? Visibility.Visible : Visibility.Collapsed;
            open.Visibility = online ? Visibility.Visible : Visibility.Collapsed;

            RefreshLogin();
            var device = store.Bound;
            status.Text = MatchesBinding() ? device.member + " · " + device.label + (text == "" ? "" : "\n" + text) : text;
            done.Content = running ? "收起到托盘" : "关闭";
        }

        bool MatchesBinding()
        {
            var device = store.Bound;
            return device != null && device.cwd == folder.Text && device.site == site.Text;
        }

        void RefreshLogin()
        {
            login.IsChecked = store.Login;
            login.IsEnabled = store.Login || current != null && MatchesBinding();
            ((FrameworkElement)form.FindName("LoginRow")).Visibility = login.IsEnabled ? Visibility.Visible : Visibility.Collapsed;
        }

        void UpdateLogin(bool enabled)
        {
            try { store.Save(store.Bound, enabled); }
            catch { MessageBox.Show(form, "未能更新自动连接，请检查 Windows 启动应用和本机权限。", "Phase"); }
            RefreshLogin();
        }

        bool ConfirmStop(bool exit = false)
        {
            var action = exit ? "退出助手会断开本次连接，保留自动连接设置。" : "关闭远程会取消自动连接，保留这台电脑的授权。";
            return current == null || MessageBox.Show(form, action +
                "\n\n助手独立启动的任务可能中断。已接续的桌面任务会留在电脑上。",
                exit ? "退出助手？" : "关闭远程连接？", MessageBoxButton.YesNo, MessageBoxImage.Question,
                MessageBoxResult.No) == MessageBoxResult.Yes;
        }

        void Stop()
        {
            var active = current;
            current = null;
            if (active != null) active.Stop();
            if (store.Login) UpdateLogin(false);
            Status("远程连接已关闭。");
        }

        public async Task Connect(bool automatic)
        {
            page.IsChecked = true;
            var error = "连接已停止。请检查站点、工作目录和 ChatGPT 桌面版。";
            Bridge bridge = null;
            try
            {
                string origin = Install.Origin(site.Text);
                site.Text = origin;
                if (folder.Text == "" && !automatic) ChooseFolder();
                if (!Directory.Exists(folder.Text)) { error = "请选择本机工作目录。"; return; }
                var device = store.Bound;
                if (device != null && !MatchesBinding())
                {
                    if (automatic) return;
                    if (MessageBox.Show(form, "站点或目录已更改。继续授权将替换此电脑上的绑定，原设备可在网页移除。",
                        "重新授权", MessageBoxButton.OKCancel, MessageBoxImage.Information,
                        MessageBoxResult.Cancel) != MessageBoxResult.OK) { error = "已取消授权。"; return; }
                    if (store.Login) UpdateLogin(false);
                    if (store.Login) return;
                    device = null;
                }
                if (automatic && (device == null || !store.Login)) return;
                bridge = new Bridge(Desktop.AppFolder(), origin, folder.Text, device,
                    Environment.GetEnvironmentVariable(Install.KeyName, EnvironmentVariableTarget.User));
                current = bridge;
                Status("正在连接…");
                BridgeMessage approved = null;
                string line;
                while ((line = await bridge.Child.StandardOutput.ReadLineAsync()) != null && current == bridge)
                {
                    var message = BridgeMessage.Json.Deserialize<BridgeMessage>(line);
                    if (device == null && message.type == "authorize")
                    {
                        var url = message.Authorization(origin);
                        using (Process.Start(new ProcessStartInfo(url) { UseShellExecute = true })) { }
                        Status("请在浏览器登录并授权，再回到这里核对账号和目录。");
                    }
                    else if (device == null && message.type == "confirm")
                    {
                        Show();
                        if (MessageBox.Show(form, message.Confirmation(origin), "授权这台电脑", MessageBoxButton.YesNo,
                            MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes)
                        {
                            error = "已取消授权。";
                            return;
                        }
                        if (current != bridge) return;
                        approved = message;
                        bridge.Send(new { confirm = true });
                    }
                    else if (device == null && message.type == "bound" && approved != null && approved.Matches(message.device, origin))
                    {
                        device = message.device;
                        store.Save(device, false);
                        folder.Text = device.cwd;
                        bridge.Send(new { saved = true });
                    }
                    else if (message.type == "status")
                    {
                        if (device != null && message.state == "revoked")
                        {
                            store.Save(null, false);
                            login.IsChecked = false;
                            error = "设备授权已撤销。需要再次连接时，请重新授权。";
                            return;
                        }
                        if (message.state == "online" && device != null) Status("", true);
                        else if (message.state == "offline") Status("网络已断开，正在重连…");
                        else if (message.state == "connecting") Status("正在连接…");
                        else return;
                    }
                    else return;
                }
            }
            catch (InvalidDataException) { error = "请核对 Phase 的 HTTPS 站点、授权账号和工作目录。"; }
            catch (Exception) { error = "无法连接，请检查工作目录、Windows 账户权限和 ChatGPT 桌面版。"; }
            finally
            {
                if (bridge != null) bridge.Dispose();
                if (current == bridge && !quitting)
                {
                    current = null;
                    Status(error);
                    if (!form.IsVisible) Show();
                }
            }
        }

        public void Dispose()
        {
            quitting = true;
            var bridge = current;
            current = null;
            if (bridge != null) bridge.Dispose();
            tray.Visible = false;
            tray.ContextMenuStrip.Dispose();
            tray.Icon.Dispose();
            tray.Dispose();
        }
    }
}
