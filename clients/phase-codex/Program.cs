using System;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

namespace PhaseCodex
{
    static class Program
    {
        [STAThread]
        public static int Main(string[] args)
        {
            if (args.Length != 0) return 1;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                var home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
                var other = Environment.GetEnvironmentVariable("CODEX_HOME");
                if (!UsesDefaultHome(other, home))
                    throw new InvalidDataException("检测到自定义 CODEX_HOME。请按网页说明在该目录手动配置。");
                using (var dialog = Dialog(Install.ConfiguredUrl(home), (site, key) => {
                    var system = Path.Combine(Environment.GetFolderPath(
                        Environment.SpecialFolder.CommonApplicationData), "OpenAI", "Codex");
                    Install.CheckOtherConfig(Path.Combine(system, "requirements.toml"));
                    Install.CheckOtherConfig(Path.Combine(system, "config.toml"));
                    Install.Apply(home, site, key,
                        () => Environment.GetEnvironmentVariable(Install.KeyName, EnvironmentVariableTarget.User),
                        value => Environment.SetEnvironmentVariable(Install.KeyName, value, EnvironmentVariableTarget.User));
                }, Desktop.Restart))
                    Application.Run(dialog);
                return 0;
            }
            catch (Exception error)
            {
                MessageBox.Show(error is InvalidDataException ? error.Message :
                    "请检查 Windows 账户权限和 .codex/config.toml。", "Phase · 本地 Codex",
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 1;
            }
        }

        internal static bool UsesDefaultHome(string other, string home)
        {
            return string.IsNullOrEmpty(other) ||
                String.Equals(other.Replace('/', '\\').TrimEnd('\\'), home, StringComparison.OrdinalIgnoreCase);
        }

        internal static Form Dialog(string url, Action<string, string> apply, Func<bool> restart)
        {
            var blue = Color.FromArgb(0, 102, 204);
            var form = new Form {
                Text = "Phase · 本地 Codex", StartPosition = FormStartPosition.CenterScreen,
                Font = new Font("Microsoft YaHei UI", 10), ForeColor = Color.FromArgb(29, 29, 31), BackColor = Color.White,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
                ClientSize = new Size(508, 352), AutoScaleDimensions = new SizeF(96, 96), AutoScaleMode = AutoScaleMode.Dpi
            };
            var title = new Label {
                Text = url == "" ? "添加 Phase 提供商" : "更新 Phase 密钥",
                Left = 28, Top = 22, Width = 452, Height = 38,
                Font = new Font(form.Font.FontFamily, 16, FontStyle.Bold)
            };
            var address = new Label { Text = "接口地址", Left = 28, Top = 74, Width = 92, Height = 28 };
            var site = new TextBox {
                Text = url, ReadOnly = url != "", Left = 126, Top = 71, Width = 350,
                AccessibleName = address.Text, TabStop = url == ""
            };
            var keyLabel = new Label { Text = "个人密钥", Left = 28, Top = 121, Width = 92, Height = 28 };
            var key = new TextBox {
                Left = 126, Top = 118, Width = 350, UseSystemPasswordChar = true, AccessibleName = keyLabel.Text
            };
            var info = new Label {
                Left = 28, Width = 452, Top = 174, Height = 100,
                Text = "从 Phase 的「本地 Codex」复制" + (url == "" ? "接口地址和" : "新的") + "个人密钥。\n\n" +
                    "密钥存入当前 Windows 用户的环境变量，登录此账号的程序可以读取。"
            };
            var cancel = new Button {
                Text = "取消", Left = 218, Top = 284, Width = 98, Height = 40,
                FlatStyle = FlatStyle.Flat, DialogResult = DialogResult.Cancel
            };
            cancel.FlatAppearance.BorderSize = 0;
            var confirm = new Button {
                Text = "保存", Left = 322, Top = 284, Width = 154, Height = 40,
                BackColor = blue, ForeColor = Color.White, FlatStyle = FlatStyle.Flat
            };
            confirm.FlatAppearance.BorderSize = 0;
            var license = new LinkLabel {
                Text = "开源许可", Left = 28, Top = 293, AutoSize = true, LinkColor = blue
            };
            license.LinkClicked += (sender, args) => {
                using (var reader = new StreamReader(typeof(Program).Assembly.GetManifestResourceStream("Tomlyn.License")))
                    MessageBox.Show(form, reader.ReadToEnd(), "Tomlyn · BSD-2-Clause");
            };
            form.Controls.AddRange(new Control[] { title, address, site, keyLabel, key, info, license, cancel, confirm });
            form.ActiveControl = url == "" ? site : key;
            cancel.Click += (sender, args) => form.Close();
            form.CancelButton = cancel;
            form.AcceptButton = confirm;
            bool saved = false;
            form.FormClosing += (sender, args) => args.Cancel = !cancel.Enabled;
            confirm.Click += async (sender, args) => {
                if (saved)
                {
                    confirm.Enabled = cancel.Enabled = false;
                    confirm.Text = "正在重启…";
                    bool opened;
                    try { opened = await Task.Run(restart); }
                    catch { opened = false; }
                    cancel.Enabled = true;
                    if (opened) { form.Close(); return; }
                    form.ActiveControl = cancel;
                    confirm.Visible = false;
                    cancel.Text = "关闭";
                    title.Text = "请手动重启 ChatGPT";
                    info.Text = "配置已保存。请先完成任务，再从系统托盘完全退出 ChatGPT 并重新打开。\n\n" +
                        "在「设置 → 模型提供商」切换到 Phase，然后新建对话。";
                    return;
                }
                var location = site.Text.Trim();
                var value = key.Text.Trim();
                confirm.Enabled = cancel.Enabled = site.Enabled = key.Enabled = false;
                confirm.Text = "正在保存…";
                try
                {
                    await Task.Run(() => apply(location, value));
                    saved = true;
                    key.Clear();
                    foreach (var control in new Control[] { address, site, keyLabel, key }) control.Visible = false;
                    title.Text = "Phase 已保存";
                    info.Top = address.Top;
                    info.Height = cancel.Top - info.Top;
                    info.Text = "打开 ChatGPT，在「设置 → 模型提供商」切换到 Phase，新建对话。使用个人订阅时可随时切回 OpenAI。\n\n" +
                        "重启后新密钥才会生效。重启可能中断正在运行的任务，请先保存工作。";
                    cancel.Text = "稍后";
                    confirm.Text = "重启 ChatGPT";
                    form.AcceptButton = cancel;
                }
                catch (Exception error)
                {
                    info.Text = error is InvalidDataException ? error.Message :
                        "保存失败，请检查磁盘空间、文件占用和 .codex 的读写权限。";
                    confirm.Text = "保存";
                    site.Enabled = key.Enabled = true;
                }
                confirm.Enabled = cancel.Enabled = true;
                form.ActiveControl = saved ? (Control)cancel : key;
            };
            return form;
        }
    }
}
