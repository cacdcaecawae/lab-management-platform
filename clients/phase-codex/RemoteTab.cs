using System;
using System.Diagnostics;
using System.IO;
using System.Security.Principal;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media.Imaging;
using Forms = System.Windows.Forms;

namespace PhaseCodex
{
    sealed class RemoteTab : IDisposable
    {
        readonly Window form;
        readonly DeviceStore store;
        readonly Forms.NotifyIcon tray;
        readonly TextBox site;
        readonly Button done;
        readonly Button open;
        readonly Button restart;
        readonly Button later;
        readonly TextBlock hint;
        readonly TextBlock desktopStatus;
        readonly CheckBox connect;
        readonly CheckBox login;
        readonly TextBlock status;
        readonly Func<string, string, Device, IBridge> startBridge;
        readonly Func<string, Func<bool>, bool> restartDesktop;
        IBridge current;
        bool siteOnline, quitting, pending, restarting;

        public RemoteTab(Window form, DeviceStore store, string initialUrl,
            Func<string, string, Device, IBridge> startBridge = null, Func<string, Func<bool>, bool> restartDesktop = null)
        {
            this.startBridge = startBridge ?? StartBridge;
            this.restartDesktop = restartDesktop ?? Desktop.Restart;
            this.form = form;
            this.store = store;
            var page = (FrameworkElement)form.FindName("Remote");
            connect = (CheckBox)form.FindName("Connect");
            login = (CheckBox)form.FindName("Login");
            site = (TextBox)form.FindName("Origin");
            status = (TextBlock)form.FindName("Status");
            done = (Button)form.FindName("Done");
            open = (Button)form.FindName("OpenSite");
            restart = (Button)form.FindName("Restart");
            later = (Button)form.FindName("Later");
            hint = (TextBlock)form.FindName("RestartHint");
            desktopStatus = (TextBlock)form.FindName("DesktopStatus");

            var device = store.Bound;
            site.TextChanged += (sender, args) => ((TextBlock)form.FindName("OriginHint")).Visibility =
                site.Text == "" ? Visibility.Visible : Visibility.Collapsed;
            if (device != null)
            {
                site.Text = device.site;
                Program.ShowRemote(form, true);
            }
            else if (initialUrl != "") site.Text = Install.Origin(initialUrl);
            done.Click += (sender, args) => form.Close();
            later.Click += (sender, args) => form.Close();
            open.Click += (sender, args) => Program.OpenSite(form, site.Text, history: true);
            connect.Click += async (sender, args) => {
                if (connect.IsChecked == true) await Connect(false);
                else if (ConfirmStop()) Disconnect();
                else connect.IsChecked = true;
            };
            login.Click += (sender, args) => UpdateLogin(login.IsChecked == true);
            restart.Click += async (sender, args) => {
                var shared = current != null;
                if (!restart.IsVisible || !restart.IsEnabled || shared != (connect.IsChecked == true)) return;
                form.IsEnabled = false;
                restarting = true;
                restart.Content = "正在重启…";
                bool opened;
                try { opened = await Restart(shared); }
                catch { opened = false; }
                restarting = false;
                restart.Content = "重启 ChatGPT";
                form.IsEnabled = true;
                pending = pending && !opened;
                RefreshDesktop();
                if (opened) { form.Close(); return; }
                hint.Text = shared ? "未能接续桌面对话，请核对站点和授权后重试。" :
                    "设置已保存。请先保存工作，再完全退出并打开 ChatGPT。";
                hint.Visibility = Visibility.Visible;
                later.Focus();
            };

            var menu = new Forms.ContextMenuStrip();
            menu.Items.Add("打开助手", null, (sender, args) => Show());
            menu.Items.Add("关闭远程", null, (sender, args) => { if (form.IsEnabled && ConfirmStop()) Disconnect(); Show(); });
            menu.Items.Add("退出助手", null, (sender, args) => {
                if (!form.IsEnabled || !ConfirmStop(true)) return;
                Disconnect(keepLogin: true);
                quitting = true;
                form.Close();
            });
            tray = new Forms.NotifyIcon {
                Icon = System.Drawing.Icon.ExtractAssociatedIcon(Forms.Application.ExecutablePath), ContextMenuStrip = menu
            };
            ((Image)form.FindName("DeviceIcon")).Source = Imaging.CreateBitmapSourceFromHIcon(
                tray.Icon.Handle, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
            site.TextChanged += (sender, args) => {
                if (store.Bound != null && current == null)
                    Status(MatchesBinding() ? "" : "更换站点需要重新授权。");
            };
            tray.DoubleClick += (sender, args) => Show();
            form.Closing += (sender, args) => {
                if (args.Cancel) return;
                if (quitting || current == null) return;
                args.Cancel = true;
                form.Hide();
            };
            page.IsVisibleChanged += (sender, args) => {
                if (!page.IsVisible || site.Text != "") return;
                var address = ((TextBox)form.FindName("Site")).Text;
                try { site.Text = Install.Origin(address); }
                catch (InvalidDataException) { }
            };
            Status(store.Unreadable ? "本机需要重新授权。旧版的目录授权不能用于全部对话。" : "");
        }

        public void Show()
        {
            if (quitting) return;
            if (!form.IsVisible) Program.ShowRemote(form, true);
            form.Show();
            form.WindowState = WindowState.Normal;
            form.Activate();
        }

        void Status(string text, bool online = false)
        {
            bool running = current != null;
            siteOnline = online;
            tray.Visible = running;
            connect.IsChecked = running;
            site.IsReadOnly = running;
            ((TextBlock)form.FindName("RemoteLocked")).Visibility = running ? Visibility.Visible : Visibility.Collapsed;
            ((TextBlock)form.FindName("Connected")).Visibility = online ? Visibility.Visible : Visibility.Collapsed;
            open.Visibility = online ? Visibility.Visible : Visibility.Collapsed;

            RefreshLogin();
            RefreshDesktop();
            var device = MatchesBinding() ? store.Bound : null;
            ((FrameworkElement)form.FindName("DeviceRow")).Visibility = device == null ? Visibility.Collapsed : Visibility.Visible;
            ((TextBlock)form.FindName("DeviceName")).Text = device == null ? "" : device.label + " · " + device.member;
            status.Text = text;
            status.Visibility = text == "" ? Visibility.Collapsed : Visibility.Visible;
        }

        void RefreshDesktop()
        {
            var link = current != null && MatchesBinding() ? current.DesktopLink : null;
            tray.Text = !siteOnline ? "Phase · 远程连接" :
                link != null && link.Connected ? "Phase · ChatGPT 已连接" : "Phase · 站点在线";
            if (link == null) desktopStatus.Text = "已授权";
            else if (link.Failed) desktopStatus.Text = "请关闭远程连接后重新打开。";
            else if (link.Address == null) desktopStatus.Text = "正在准备连接…";
            else if (link.RefreshRequired) desktopStatus.Text = "重启后应用新设置";
            else desktopStatus.Text = link.Connected ? "ChatGPT 已连接" : "ChatGPT 未连接";
            if (restarting) return;
            var needed = pending || (link != null && !link.Failed && !link.Connected);
            done.Visibility = needed ? Visibility.Collapsed : Visibility.Visible;
            restart.Visibility = later.Visibility = hint.Visibility = needed ? Visibility.Visible : Visibility.Collapsed;
            later.IsDefault = needed;
            restart.IsEnabled = current == null ? pending : siteOnline && link != null && link.Address != null;
            hint.Text = (current == null ? "重启后本地设置生效。" : "重启后可接续桌面对话。") + "当前任务可能中断，请先保存。";
        }

        public void ConfigurationChanged()
        {
            pending = true;
            if (current != null) current.DesktopLink.RefreshRequired = true;
            RefreshDesktop();
        }

        async Task<bool> WaitForDesktop(IBridge bridge, int? after = null)
        {
            var timer = Stopwatch.StartNew();
            var link = bridge.DesktopLink;
            while (!quitting && current == bridge && MatchesBinding() && !link.Failed &&
                !bridge.HasExited && timer.ElapsedMilliseconds < 20000)
            {
                if (after == null ? siteOnline && link.Address != null : link.Connected && link.Connections > after.Value)
                    return true;
                await Task.Delay(100);
            }
            return false;
        }

        // Called only after an explicit launch/restart confirmation, never at login or on reconnect.
        public async Task<bool> Restart(bool shared)
        {
            if (quitting || shared != (connect.IsChecked == true)) return false;
            if (!shared) return current == null && await Task.Run(() => restartDesktop(null, () => true));
            var bridge = current;
            if (bridge == null || !MatchesBinding() || (!siteOnline && bridge.DesktopLink.Address != null))
                return false;
            if (!await WaitForDesktop(bridge)) return false;
            if (bridge.DesktopLink.RefreshRequired)
            {
                // The old bridge has the previous key in its environment. End its remote session,
                // keeping the desktop alive until a new listener is ready under the same authorization.
                current = null;
                bridge.Stop();
                var connection = Connect(false, true);
                bridge = current;
                if (bridge == null) { await connection; return false; }
                if (!await WaitForDesktop(bridge)) return false;
            }
            var link = bridge.DesktopLink;
            var address = link.Address;
            int previous = link.Connections;
            Func<bool> ready = () => form.Dispatcher.Invoke(() =>
                !quitting && current == bridge && MatchesBinding() && siteOnline &&
                !bridge.HasExited && link.Address == address);
            return await Task.Run(() => restartDesktop(address, ready)) && await WaitForDesktop(bridge, previous);
        }

        bool MatchesBinding()
        {
            var device = store.Bound;
            return device != null && device.site == site.Text;
        }

        void RefreshLogin()
        {
            login.IsChecked = store.Login;
            var available = store.Login || current != null && MatchesBinding();
            login.IsEnabled = available;
            ((FrameworkElement)form.FindName("LoginRow")).Visibility = available ? Visibility.Visible : Visibility.Collapsed;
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

        internal void Disconnect(bool keepLogin = false)
        {
            var active = current;
            current = null;
            if (active != null) active.Stop();
            if (!keepLogin && store.Login) UpdateLogin(false);
            Status("");
        }

        static IBridge StartBridge(string origin, string cwd, Device device)
        {
            using (var user = WindowsIdentity.GetCurrent())
                if (new WindowsPrincipal(user).IsInRole(WindowsBuiltInRole.Administrator))
                    throw new InvalidDataException("请用普通权限打开助手和 ChatGPT。");
            var home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
            if (!Program.UsesDefaultHome(Environment.GetEnvironmentVariable("CODEX_HOME"), home))
                throw new InvalidDataException("检测到自定义 CODEX_HOME，请在默认的 Codex 环境打开助手。");
            return new Bridge(Desktop.AppFolder(), origin, cwd, device,
                Environment.GetEnvironmentVariable(Install.KeyName, EnvironmentVariableTarget.User));
        }

        public async Task Connect(bool automatic, bool renewing = false)
        {
            if (!renewing) Program.ShowRemote(form, true);
            var error = "连接已停止。请检查站点和 ChatGPT 桌面版。";
            IBridge bridge = null;
            try
            {
                string origin = Install.Origin(site.Text);
                site.Text = origin;
                var device = store.Bound;
                if (renewing && device == null) return;
                if (device != null && (!MatchesBinding() || !Directory.Exists(device.cwd)))
                {
                    if (automatic || renewing) return;
                    var reason = MatchesBinding() ? "原默认目录已不可用。" : "站点已更改。";
                    if (MessageBox.Show(form, reason + "继续授权将替换此电脑上的绑定，原设备可在网页移除。",
                        "重新授权", MessageBoxButton.OKCancel, MessageBoxImage.Information,
                        MessageBoxResult.Cancel) != MessageBoxResult.OK) { error = "已取消授权。"; return; }
                    if (store.Login) UpdateLogin(false);
                    if (store.Login) return;
                    device = null;
                }
                if (automatic && (device == null || !store.Login)) return;
                // Existing grants keep their original scope on login, reconnect and key refresh.
                if (!automatic && !renewing && device != null && !device.permissionChanges &&
                    MessageBox.Show(form, device.member + " · " + device.label + "\n" + origin + "\n\n" +
                        BridgeMessage.PermissionScope + "\n\n选择“否”仍按原授权连接。", "允许网页调整对话权限？",
                        MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) == MessageBoxResult.Yes)
                {
                    device.permissionChanges = true;
                    try { store.Save(device, store.Login); }
                    catch { device.permissionChanges = false; throw; }
                }
                if (!automatic && !renewing && device != null && !device.threadFiles &&
                    MessageBox.Show(form, device.member + " · " + device.label + "\n" + origin + "\n\n" +
                        BridgeMessage.FileScope + "\n\n选择“否”仍按原授权连接。", "允许远程查看对话文件？",
                        MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes)
                {
                    device.threadFiles = true;
                    try { store.Save(device, store.Login); }
                    catch { device.threadFiles = false; throw; }
                }
                // Only new chats without a previous project need a default directory.
                var cwd = device == null ? Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory) : device.cwd;
                if (device == null && !Directory.Exists(cwd)) cwd = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                if (!Directory.Exists(cwd)) { error = "未能找到本机用户目录，请核对 Windows 账号。"; return; }
                try { bridge = startBridge(origin, cwd, device); }
                catch (InvalidDataException e) { error = e.Message; return; }
                current = bridge;
                Status("正在连接…");
                BridgeMessage approved = null;
                string line;
                while ((line = await bridge.ReadLineAsync()) != null && current == bridge)
                {
                    var message = BridgeMessage.Json.Deserialize<BridgeMessage>(line);
                    if (device == null && message.type == "authorize")
                    {
                        var url = message.Authorization(origin);
                        using (Process.Start(new ProcessStartInfo(url) { UseShellExecute = true })) { }
                        Status("请在浏览器登录并授权，再回到这里核对账号和设备。");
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
                        bridge.Send(new { saved = true });
                    }
                    else if (device != null && message.type == "desktop")
                    {
                        bridge.DesktopLink.Update(message);
                        if (bridge.DesktopLink.Failed) error = "桌面连接已停止，请重新打开远程连接。";
                        RefreshDesktop();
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
            catch (InvalidDataException) { error = "请核对 Phase 的 HTTPS 站点和授权账号。"; }
            catch (Exception) { error = "无法连接，请检查 Windows 账户权限和 ChatGPT 桌面版。"; }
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
