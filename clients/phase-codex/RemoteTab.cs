using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PhaseCodex
{
    sealed class RemoteTab : IDisposable
    {
        readonly Form form;
        readonly DeviceStore store;
        readonly NotifyIcon tray;
        readonly TabPage page;
        readonly TextBox site;
        readonly TextBox folder;
        readonly Button choose;
        readonly Button done;
        readonly CheckBox connect;
        readonly CheckBox login;
        readonly Label status;
        Bridge current;
        bool quitting;

        public RemoteTab(Form form, DeviceStore store, string initialUrl)
        {
            this.form = form;
            this.store = store;
            page = new TabPage("远程连接") { BackColor = Color.White };
            var tabs = (TabControl)form.Controls["pages"];
            tabs.TabPages.Add(page);
            var device = store.Bound;
            connect = new CheckBox {
                Text = "允许远程连接", Left = 28, Top = 18, Width = 220, Height = 34,
                Font = new Font(form.Font.FontFamily, 12, FontStyle.Bold)
            };
            login = new CheckBox {
                Text = "登录 Windows 时自动连接", Left = 263, Top = 18, Width = 218, Height = 34,
                Checked = store.Login, Enabled = false
            };
            site = new TextBox {
                Left = 124, Top = 76, Width = 352, AccessibleName = "Phase 站点",
                Text = device == null ? initialUrl : device.site
            };
            folder = new TextBox {
                Left = 124, Top = 124, Width = 267, AccessibleName = "工作目录",
                Text = device == null ? "" : device.cwd, ReadOnly = true
            };
            choose = new Button { Text = "选择…", Left = 398, Top = 120, Width = 78, Height = 34 };
            status = new Label { Left = 28, Top = 175, Width = 448, Height = 98, UseMnemonic = false, AutoEllipsis = true };
            done = new Button { Text = "关闭", Left = 322, Top = 284, Width = 154, Height = 40 };
            page.Controls.AddRange(new Control[] {
                connect, login, new Label { Text = "Phase 站点", Left = 28, Top = 79, AutoSize = true }, site,
                new Label { Text = "工作目录", Left = 28, Top = 127, AutoSize = true }, folder, choose, status, done
            });
            done.Click += (sender, args) => form.Close();
            choose.Click += (sender, args) => ChooseFolder();
            connect.Click += async (sender, args) => {
                if (connect.Checked) await Connect(false);
                else if (ConfirmStop()) Stop();
                else connect.Checked = true;
            };
            login.Click += (sender, args) => UpdateLogin(login.Checked);

            var menu = new ContextMenuStrip();
            menu.Items.Add("打开助手", null, (sender, args) => Show());
            menu.Items.Add("关闭远程", null, (sender, args) => { if (ConfirmStop()) Stop(); Show(); });
            menu.Items.Add("退出助手", null, (sender, args) => { if (ConfirmStop()) { quitting = true; form.Close(); } });
            tray = new NotifyIcon { Text = "Phase · 远程连接", Icon = form.Icon, ContextMenuStrip = menu };
            tray.DoubleClick += (sender, args) => Show();
            form.FormClosing += (sender, args) => {
                if (args.Cancel || quitting || current == null || args.CloseReason != CloseReason.UserClosing) return;
                args.Cancel = true;
                form.Hide();
            };
            tabs.SelectedIndexChanged += (sender, args) => {
                if (tabs.SelectedTab != page) return;
                var local = (TextBox)tabs.TabPages[0].Controls["site"];
                if (site.Text == "" && local.Text != "") site.Text = local.Text;
            };
            Status(store.Unreadable ? "未能读取本机设备授权。请核对 Windows 用户后重新授权。" : device == null ? "选择工作目录，打开远程连接，在浏览器登录本人账号。"
                : "设备「" + device.label + "」。切换账号前，请在原账号的「我的设备」中撤销授权。");
        }

        void ChooseFolder()
        {
            using (var picker = new FolderBrowserDialog { Description = "选择允许本人远程操作的工作目录",
                ShowNewFolderButton = false, SelectedPath = folder.Text })
                if (picker.ShowDialog(form) == DialogResult.OK) folder.Text = picker.SelectedPath;
        }

        public void Show(bool local = false)
        {
            ((TabControl)page.Parent).SelectedIndex = local ? 0 : 1;
            form.Show();
            form.WindowState = FormWindowState.Normal;
            form.Activate();
        }

        void Status(string text)
        {
            bool running = current != null;
            tray.Visible = running;
            connect.Checked = running;
            site.ReadOnly = running;
            choose.Enabled = !running;
            login.Enabled = store.Login || running && store.Bound != null && store.Bound.cwd == folder.Text && store.Bound.site == site.Text;
            status.Text = store.Bound == null ? text : "绑定账号　" + store.Bound.member + "\n" + text;
            done.Text = running ? "收起到托盘" : "关闭";
        }

        void UpdateLogin(bool enabled)
        {
            try { store.Save(store.Bound, enabled); }
            catch { MessageBox.Show(form, "未能更新自动连接，请检查 Windows 启动应用和本机权限。", "Phase"); }
            login.Checked = store.Login;
        }

        bool ConfirmStop()
        {
            return current == null || MessageBox.Show(form,
                "助手独立启动的任务可能中断。已接续的桌面任务会留在电脑上。确定断开远程连接吗？",
                "断开连接", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                MessageBoxDefaultButton.Button2) == DialogResult.Yes;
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
            var tabs = (TabControl)page.Parent;
            tabs.SelectedTab = page;
            var error = "连接已停止。请检查站点、工作目录和 ChatGPT 桌面版。";
            Bridge bridge = null;
            try
            {
                string origin = Install.Origin(site.Text);
                site.Text = origin;
                if (folder.Text == "" && !automatic) ChooseFolder();
                if (!Directory.Exists(folder.Text)) { error = "请选择本机工作目录。"; return; }
                var device = store.Bound;
                if (device != null && (device.site != origin || device.cwd != folder.Text))
                {
                    if (automatic) return;
                    if (MessageBox.Show(form, "站点或目录已更改。继续授权将替换此电脑上的绑定，原设备可在网页移除。",
                        "重新授权", MessageBoxButtons.OKCancel, MessageBoxIcon.Information,
                        MessageBoxDefaultButton.Button2) != DialogResult.OK) { error = "已取消授权。"; return; }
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
                        if (MessageBox.Show(form, message.Confirmation(origin), "授权这台电脑", MessageBoxButtons.YesNo,
                            MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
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
                            login.Checked = false;
                            error = "设备授权已撤销。需要再次连接时，请重新授权。";
                            return;
                        }
                        if (message.state == "online") Status("已连接。用本人账号打开 Phase 的「我的设备」即可操作。");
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
                if (current == bridge && !form.IsDisposed)
                {
                    current = null;
                    Status(error);
                    if (!form.Visible) Show();
                }
            }
        }

        public void Dispose()
        {
            var bridge = current;
            current = null;
            if (bridge != null) bridge.Dispose();
            tray.ContextMenuStrip.Dispose();
            tray.Dispose();
        }
    }
}
