---
name: verify-lab
description: 在真实浏览器里驱动 Phase 课题组管理平台（Vue 前端 + Django 后端），验证用户可见的行为。启动一套与日常开发隔离的实例（每次新库、后端 :8100、前端 :5273、无头 Chrome :9222），按 features/ 里的功能清单操作页面，留下截图和数据库证据，最后清理。改了页面、接口行为或权限之后，或者需要证明某个流程在浏览器里真的走得通时使用。
---

# 在浏览器里验证 Phase

所有命令都在仓库根目录 `lab-management-platform/` 下用 Bash（Git Bash）运行。浏览器操作用 chrome-devtools MCP 工具（`new_page`、`take_snapshot`、`click`、`fill`、`press_key`、`upload_file`、`wait_for`、`take_screenshot`、`evaluate_script`），它固定连接 `127.0.0.1:9222`。

## 隔离

| 项 | 验证实例 | 日常开发 |
|---|---|---|
| 数据库 | `lab_verify_<运行编号>`，每次启动新建 | `lab` |
| 后端 | `127.0.0.1:8100` | `:8000` |
| 前端 | `http://127.0.0.1:5273` | `:5173` |
| 浏览器 | 无头 Chrome `:9222`，临时配置目录 | — |
| 上传文件 | `backend/var/verify/data` | `backend/var/data` |

- PostgreSQL 与日常开发共用同一个容器（`docker compose up -d db`），只多建一个库，不启停容器，不影响其他会话的 `test_lab_*` 测试库。
- 同一时间只能有一个验证实例：任一端口被占用时 launch.sh 拒绝启动。不是本次 launch.sh 启动的实例，不要驱动，也不要清理。

## 启动

```bash
bash .claude/skills/verify-lab/scripts/launch.sh
```

保存**本次启动输出**的清理命令和运行编号。脚本创建独立数据库、迁移、写入种子数据，再启动 Django、Vite 和无头 Chrome。看到 `READY` 且退出码为 0 才算成功。

端口被占用、已有运行目录或未打印本次清理命令时立即停止，不执行清理，也不要从目录借用其他会话的编号。已打印清理命令再中途失败时，只能在原工作目录、原数据库连接设置下使用该命令。

启动与清理互斥。提示正在操作时等原命令结束，勿抢占。整机中断后若留下空的 `backend/var/verify.lock`，先核实原进程已结束、无人操作，再由原启动者移除这个空目录。

同机不同工作目录的启动也互斥。若 PowerShell 策略限制本地脚本或无法核实进程，就在建库前退出。清理时若浏览器文件仍被占用，脚本会保留 `backend/var/verify.finished`。关闭占用本次文件的程序后，用本次原命令重新清理，勿手动删除标记。

运行目录不能指向其他位置。脚本先写好编号再发布运行目录。若建库中断且未能记录 OID，清理会先核对连接、PostgreSQL 实例和库名。同名库仍存在时保留现场，请启动者人工核对，勿猜测归属。若删除已核验的库后意外中断，仍可用原命令完成剩余清理。无权读取 PostgreSQL 集群标识时会核对服务启动时间，这时重启 PostgreSQL 会阻止自动清理，需要启动者核实。

进程记录仍为 `starting` 时不能确认进程是否启动，脚本会保留现场。请原操作者核对，勿按端口杀进程。若本次进程已退出而数据库仍有连接，关闭本次测试使用的连接后重试原命令，已经释放的端口可以由其他目录使用。

种子数据，密码都是 `Verify-2026!`：

| 账号 | 姓名 | 角色 | 课题组 |
|---|---|---|---|
| `s_a` | 学生甲 | 学生 | 验证课题组 |
| `s_b` | 学生乙 | 学生 | 验证课题组 |
| `s_new` | 新同学 | 学生，首次登录必须改密码 | 验证课题组 |
| `mgr` | 管理员甲 | 学生 + 管理员（管事务，看不到别人的实验记录和周报） | 验证课题组 |
| `adv` | 导师甲 | 导师 + 终审人（看全组科研记录、批阅、采购终审） | 验证课题组 |
| `x_mgr` | 外组管理员 | 学生 + 管理员 | 外组 |
| `ops` | 运维 | 运维账号（超级用户），只能用"系统管理" | 无 |

- 项目：`导波螺栓松动`，属于验证课题组，负责人 s_a，成员 s_a、s_b。没有任何数据集、实验记录、周报、设备、耗材，需要时在页面上创建。
- 上传用的样例文件：`backend/var/verify/files/wave_001.csv`、`wave_002.csv`，设备使用登记用的照片 `photo.png`（1×1 PNG），采购和报销附件用的 `quote.pdf`（一页空白 PDF），以及组会附件用的 `slides.pptx`（内容不是真正的 PPT，服务器不解析），SHA256 在同目录的 `SHA256SUMS`。`upload_file` 需要 Windows 绝对路径，launch.sh 结尾会打印这个目录。
- 登录按账号限速：同一账号每分钟最多 5 次登录请求，超过返回 429。不要反复登录同一个账号。

## 体检（只读）

```bash
bash .claude/skills/verify-lab/scripts/doctor.sh
```

检查三个端口是否由本次启动的进程占用、前端代理到后端是否通、数据库身份和 7 个种子账号，并打印当前代码版本和未提交文件数。页面表现异常时先跑它，退出码非 0 就不要继续驱动。

## 驱动

1. 打开 [`features/README.md`](features/README.md)，找到要验证的功能，按对应文件的 "Driving it with chrome-devtools MCP" 一节操作。
2. 每个账号用一个独立上下文：`new_page` 打开 `http://127.0.0.1:5273/login`，并传 `isolatedContext: "<账号>"`，这样多个账号可以同时登录、互不覆盖会话。这个地址是首页：点首屏的 button "登录"，在 dialog "登录 Phase" 里填 textbox "学号 / 工号"、"密码"，再点里面的 button "登录"。打开带 `next` 的地址（例如 `/login?next=/datasets`）时登录弹窗直接打开，登录后到那一页。
3. 每次操作前先 `take_snapshot` 拿 uid。uid 每次快照都会变，只用最新的。按无障碍名称（按钮文字、输入框标签、菜单项）定位，不按坐标。

Element Plus 页面的几个特点：

- 下拉框（快照里的 `combobox`）展开后，选项不会出现在快照里。点击下拉框后用 `press_key` 按 `ArrowDown` 移到下一项、按 `Enter` 选中；再看快照里下拉框旁显示的文字，确认选对了。
- "上传文件"按钮背后是隐藏的文件输入框，直接对这个按钮用 `upload_file`。
- 成功或失败的浮动提示几秒后就会消失，要用 `wait_for` 等提示文字出现，不要事后再截图找。
- 退回原因、确认框等是页面内的对话框，不是浏览器原生弹窗，在快照里找对话框中的输入框和按钮。

## 证据

证据放在 `backend/var/verify-evidence/<日期>-<功能文件名>/`。这个目录被 git 忽略，cleanup.sh 也不会删除它。每个功能至少要有：

- 操作后的截图（`take_screenshot`，`filePath` 指向证据目录）和无障碍快照（`take_snapshot` 的 `filePath`）。
- 副作用的第二视角：用 query.sh 从数据库读回，或者查看磁盘上的文件。

```bash
bash .claude/skills/verify-lab/scripts/query.sh 'from datasets.models import DataFile; print(list(DataFile.objects.values_list("name", "sha256")))'
```

标准：

- 走用户的真实路径（菜单、按钮、表单）。不调测试专用接口，不直接改数据库造状态；query.sh 只用来读。`evaluate_script` 里用 `fetch` 只限于读当前登录用户本来就能访问的地址，例如下载链接。
- 记录操作和操作后的状态，不只是最后一屏。
- 失败就报告失败。缺前置条件时写清缺什么，不改步骤去凑通过。
- 报告时写明用了哪个功能文件、验证了哪些子功能、哪些没有验证。

## 清理

```bash
bash .claude/skills/verify-lab/scripts/cleanup.sh 本次启动打印的运行编号
```

脚本先核对编号、数据库连接目标和库的 OID，再检查进程启动时间与监听进程归属。只清理本次进程树、数据库和 `backend/var/verify/`，保留证据目录。核验失败请保留现场，联系启动者核实。旧脚本缺少保护，不能用来清理新版实例。

## 脚本

| 脚本 | 用途 |
|---|---|
| `scripts/launch.sh` | 启动 |
| `scripts/doctor.sh` | 只读体检 |
| `scripts/query.sh '<python>'` | 在 Django shell 里只读查询本次验证库 |
| `scripts/cleanup.sh <运行编号>` | 清理自己启动的实例 |
| `scripts/seed.py` | 种子数据，只用于本次验证库或 GitHub Actions 的独占临时库 |
| `scripts/env.sh` | 端口、路径等公共设置，被其他脚本 source |
| `scripts/smtp-sink.py` | 本机收件箱（`127.0.0.1:2526`），验证要发邮件的功能时自己另开一个终端运行，收到的信存在 `backend/var/verify/mail/` |

依赖：Git Bash；Python `/d/anaconda/conda/envs/lab-platform/python.exe`（可用环境变量 `PYTHON` 覆盖）；`frontend/` 已执行过 `npm ci`；Chrome（可用 `CHROME_W` 覆盖其 Windows 路径）；PowerShell（launch.sh 用它在后台启动进程）。

## 维护功能清单

`features/` 是浏览器验证的维护来源。页面文字、路由或流程变了，在同一次改动里更新对应的功能文件；新增用户可见的功能时，加一个文件并在 `features/README.md` 登记。某个功能实际走通后，在 README 的表里写上日期和代码版本。
