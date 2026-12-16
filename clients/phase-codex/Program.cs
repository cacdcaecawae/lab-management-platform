using System;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PhaseCodex
{
    static class Program
    {
        [STAThread]
        public static int Main(string[] args)
        {
            var source = AppDomain.CurrentDomain.BaseDirectory;
            if (args.Length == 1 && args[0] == "token") return Install.PrintToken(source);
            if (args.Length != 0) return 1;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                var data = Activation.Load(Path.Combine(source, "setup.json"));
                var home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".codex");
                var other = Environment.GetEnvironmentVariable("CODEX_HOME");
                if (!UsesDefaultHome(other, home))
                    throw new InvalidDataException("检测到自定义 CODEX_HOME。为保留现有配置，请使用页面的手动配置。");
                var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Phase", "Codex");
                Application.Run(Dialog(data, () => {
                    var system = Path.Combine(Environment.GetFolderPath(
                        Environment.SpecialFolder.CommonApplicationData), "OpenAI", "Codex");
                    Install.CheckOtherConfig(Path.Combine(system, "requirements.toml"));
                    Install.CheckOtherConfig(Path.Combine(system, "config.toml"));
                    return Install.Apply(home, folder, Application.ExecutablePath, data, data.Redeem);
                }));
                return 0;
            }
            catch (Exception error)
            {
                MessageBox.Show(error is InvalidDataException ? error.Message :
                    "请从 Phase 下载配置包，解压全部文件后再打开助手。", "Phase · 本地 Codex",
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 1;
            }
        }

        internal static bool UsesDefaultHome(string other, string home)
        {
            return string.IsNullOrEmpty(other) ||
                String.Equals(other.Replace('/', '\\').TrimEnd('\\'), home, StringComparison.OrdinalIgnoreCase);
        }

        internal static Form Dialog(Activation data, Func<string> activate)
        {
            var blue = Color.FromArgb(0, 102, 204);
            var dark = Color.FromArgb(28, 28, 30);
            var form = new Form {
                Text = "Phase · 本地 Codex", StartPosition = FormStartPosition.CenterScreen,
                Font = new Font("Microsoft YaHei UI", 10), ForeColor = dark, BackColor = Color.White,
                FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
                ClientSize = new Size(504, 328), AutoScaleDimensions = new SizeF(96, 96), AutoScaleMode = AutoScaleMode.Dpi
            };
            var title = new Label {
                Text = "连接到课题组的 Phase", Left = 28, Top = 22, Width = 452, Height = 40,
                Font = new Font(form.Font.FontFamily, 16, FontStyle.Bold)
            };
            var site = new TextBox {
                Text = data.site, ReadOnly = true, Multiline = true, BorderStyle = BorderStyle.None,
                Left = 30, Top = 68, Width = 444, Height = 28, BackColor = Color.White, ForeColor = blue,
                AccessibleName = "请核对登录站点"
            };
            var info = new Label {
                Left = 28, Width = 450, Top = 110, Height = 145,
                Text = "请核对上方站点。仅支持 Windows 原生代理。\n" +
                    "使用 WSL 时请取消，切换到 Windows 后再配置。\n\n" +
                    "保留个人登录和默认模型。密钥由 Windows 加密保存。\n" +
                    "请先完成正在运行的 Phase 任务。\n激活后旧密钥失效，其他设备需要重新配置。"
            };
            var cancel = new Button {
                Text = "取消", Left = 246, Top = 266, Width = 98, Height = 38,
                FlatStyle = FlatStyle.Flat, DialogResult = DialogResult.Cancel
            };
            cancel.FlatAppearance.BorderSize = 0;
            var confirm = new Button {
                Text = "确认配置", Left = 350, Top = 266, Width = 124, Height = 38,
                BackColor = blue, ForeColor = Color.White, FlatStyle = FlatStyle.Flat
            };
            confirm.FlatAppearance.BorderSize = 0;
            var license = new LinkLabel {
                Text = "开源许可", Left = 28, Top = 274, AutoSize = true, LinkColor = blue
            };
            license.LinkClicked += (sender, args) => {
                using (var reader = new StreamReader(typeof(Program).Assembly.GetManifestResourceStream("Tomlyn.License")))
                    MessageBox.Show(form, reader.ReadToEnd(), "Tomlyn · BSD-2-Clause");
            };
            form.Controls.AddRange(new Control[] { title, site, info, license, cancel, confirm });
            form.ActiveControl = cancel;
            form.Load += (sender, args) => {
                int extra = site.GetPositionFromCharIndex(site.TextLength - 1).Y - site.GetPositionFromCharIndex(0).Y;
                form.Height += extra;
                site.Height += extra;
                foreach (var control in new Control[] { info, license, cancel, confirm }) control.Top += extra;
            };
            cancel.Click += (sender, args) => form.Close();
            form.CancelButton = cancel;
            form.AcceptButton = confirm;
            form.FormClosing += (sender, args) => args.Cancel = !confirm.Enabled;
            confirm.Click += async (sender, args) => {
                if (!cancel.Visible) { form.Close(); return; }
                confirm.Enabled = cancel.Enabled = false;
                confirm.Text = "正在配置…";
                try
                {
                    var model = await Task.Run(activate);
                    title.Text = "Phase 已添加";
                    info.Text = "个人订阅的任务可继续。空闲时完全退出 Codex 再打开。\n\n" +
                        "在「设置 → 模型提供商」切换到 Phase。\n新建对话时选择 " + model + "，个人使用时切回原提供商。\n\n" +
                        "命令行 0.134.0 及以上可用 codex --profile phase。";
                }
                catch (Exception error)
                {
                    title.Text = "还没有完成配置";
                    info.Text = error is InvalidDataException ? error.Message :
                        "请检查文件权限和站点连接，并在 Phase 核对密钥状态。配置包请勿转发。";
                }
                confirm.Enabled = true;
                cancel.Visible = false;
                confirm.Text = "关闭";
                form.CancelButton = confirm;
                form.ActiveControl = confirm;
                site.Select(0, 0);
            };
            return form;
        }
    }
}
