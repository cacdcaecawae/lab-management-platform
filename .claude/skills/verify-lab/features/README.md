# Phase 浏览器验证清单

这里是在浏览器里验证用户可见行为的维护来源。驱动前先读本页，再按对应的功能文件操作。

## Phase AI

| 文件 | 范围 | 实际走通 |
|---|---|---|
| [Mac 配置助手](./codex.md)和[设备接续](./codex-handoff.md) | 下载与回退、首次配置、授权、菜单栏、共享桌面 | 2026-12-27，原生界面离屏检查和模拟授权、接续通过。浏览器、菜单栏和真实桌面接续待验 |
| [运维跨组管理](./system.md#跨组-ai-用量和成员管理) | 组与成员排名、个人额度、批量操作、权限、日志 | 2026-12-29，`feat/ops-ai-1229`。隔离 PostgreSQL、模拟网关，4 组 13 人。Chrome 320 至 1440 宽。核对同名成员、单人修改、旧版本冲突、重置前后月账单、跨组批量启停与调整、组内权限和日志。证据 `2026-12-29-ops-ai/`。 |
| [远程接续](./codex-handoff.md) | 对话被占用时的提示、保留草稿及核对本机调用 | 2026-12-21，`fix/desktop-busy-guidance`，390、1360 宽。隔离 HTTPS、WSS、真实中继和助手连接脚本，模拟桌面 App Server。未操作真实桌面 |
| [远程项目](./codex-handoff.md) | 项目分组、同名切换和路径卡 | 2026-12-22，`fix/remote-desktop-projects-1222`，320、390、1440 宽。桌面包 App Server、隔离中继、模拟桌面项目设置和模型。核对新建和首次发送、鼠标、键盘和触摸。 |
| [电脑原件](./codex-handoff.md) | 回答中的 Word 和 PDF | 2026-12-22，`fix/remote-codex-citations-1222`。Windows App Server、隔离中继与模拟模型，Chrome 1440、390 和 WebKit 320。另在离线回放中核对真实桌面输出、段落表格、页数、翻页与下载摘要。 |
| [本机操作记录](./codex-handoff.md) | 进行中、展开步骤、查看图片 | 2026-12-22，`feat/remote-codex-activity-1222`。隔离 Windows App Server 的三次审批、成功、失败和查看图片，Chrome 1440 和 390、WebKit 320 重读历史。 |
| [本机文件预览](./codex-handoff.md) | 工作表、缩放、缩略图、代码与异常 | 2026-12-22，`feat/remote-document-previews-1222`。Chrome 1440 和 390、WebKit 320 的七种样例，核对缩放翻页、切表、复制和下载。异常文件、关闭和迟到分片，电脑端另测缺失后重试。 |
| [Windows 助手授权](./codex-handoff.md) | 管道输入编码 | 2026-12-22，`fix/remote-windows-utf8-1222`。代码页 936 和 65001 均通过隔离编译与自测，未接入个人客户端。 |
| [我的用量](./ai.md#我的用量) | 两个入口、一年的方格、个人趋势、金额与逐笔记录 | 2026-12-26，`fix/phase-ai-budget-display-1226` 在隔离 Magpie 0.1.6651 接入两个模拟渠道，同名模型互切、换日及 320、390、820、1440 宽检查通过。 2026-12-23，`feat/usage-activity-1223`。真实 Magpie v0.1.6651 读 41,155 条虚构记录，后端结果与账本逐日相同，上海和 UTC 时区各一遍。页面用虚构数据，320、390、1000、1440、1920 宽，鼠标、触屏和键盘选中一天。2026-12-20，`ux/ai-dashboard-colors`，隔离网关和模拟模型。26 条网页与本地记录，含一次上游失败，核对 11 列、键盘展开、翻页与模型趋势配色。2026-12-18，`feat/personal-usage-trend`，隔离 Magpie 与模拟上游，两名成员共 24 次，三个周期与导师总览逐点核对，320、390、820、1440 宽，键盘读数、翻页、模型筛选和切换指标不重复请求。2026-12-17，`feat/ai-usage-records`，临时 Magpie 与模拟模型，22 条记录，320、390、820、1400 宽，筛选、展开与翻页 |
| [ai.md](./ai.md) | 授权、用量、私人对话、Word 预览与导出 | 2026-12-16，基于 `ee6b2b6` 的 `feat/phase-ai`，模拟 Responses，真实隔离转换，320、390 与 1440 宽。同日在 `33c22c5`（1440 宽，模拟 Responses）只走了开通、提问和键盘复制：把 `navigator.clipboard` 设为 `undefined` 来模拟内网 HTTP，真实的内网 HTTP 地址没有测 |
| [AI 管理](./ai.md) · [成员密钥](./codex.md) | 组内管理、流量、共享金额、批量启停 | 2026-12-26，`fix/ai-recurring-budget-copy-1226` 测了单人和批量切换周期、重建取消与确认，核对 320、390 和电脑宽度与数据库，证据 `2026-12-26-ai-rebuild/`。 2026-12-20，`ux/ai-dashboard-colors`，核对成员每周与每月标签、额度用完和手机批量调整取消。2026-12-19，`feat/ai-default-budget`，隔离 Magpie 与模拟上游。390、1360 宽，分批审核后默认每人每月 10 美元，空账单、双端共用、首次使用前后停用。2026-12-17，`feat/advisor-ai`，隔离 Magpie 与模拟模型。320、390、947 和 1440 宽，限额生效、停用、过期页面、单独开放入口和月份切换 |
| [首次开通](./ai.md) · [运维核对](./system.md) | 网页、本地共用初始额度，失败后继续 | 2026-12-19，`fix/ai-first-use-recovery`，隔离 Magpie 0.1.6651、模拟模型目录，390、1360 宽。创建和额度延迟，轮换丢回包，运维逐人核对，四份预算逐一核对网关 |
| [AI 总览](./ai.md#统一额度下的管理总览) | 一年的方格、组内趋势、模型占比、成员排名、账号池 | 2026-12-23，`feat/usage-activity-1223`，同上账本的 32 个调用方，8 人在网关的分段统计之外。页面用虚构的 9 人，点选一人和比较三人，同样五种宽度。2026-12-20，`ux/ai-dashboard-colors`，两名成员共 27 次，费用与 Token 排名互换，核对两页模型颜色和隐藏、恢复成员曲线。2026-12-17，`feat/ai-overview`，隔离 Magpie 与模拟上游，两名成员共 6 次请求，320 至 1400 宽，订阅窗口为模拟读数 |
| [重置本期额度](./member-reset.md) | 单人和批量重置周或月额度、原账单和密钥、过期确认 | 2026-12-27，`feat/reset-current-ai-quota-1226`。隔离 Magpie 和模拟模型，Chrome 320、390、1380 宽。混合周月、搜索全选、跳过、重复提交、部分冲突、断网后继续计费和批次日志。另用 64 人模拟名单验证短屏。12 月 26 日核对单人重置和调整上限 |
| [最近对话](./ai.md#入口) | 普通布局侧栏和全部对话 | 2026-12-18，`feat/ai-recent-sidebar`，隔离 Magpie 与模拟上游，空历史和 10 条对话，1280 × 550 滚动、折叠、切页、查看更多，320、390 和 1440 宽切换 |

## 跨模块复查

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [导航](./navigation.md) · [登录](./login.md) · [工作台](./workbench.md) · [搜索](./search.md) · [列表](./lists.md) · [手机](./phone.md) · [看板](./project-tasks.md) · [周报](./reports.md) · [AI](./ai.md) | 外观、组件和页面布局 | 2026-12-28，基于 `5fdaeed4` 的 `ux/phase-1228`。本地隔离预览，320 至 1920 像素，67 个页面或状态检查宽度，55 项浏览器流程检查，另测筛选计数、窄栏待办、登录降级等 12 项。明暗两种外观下核对搜索入口、快捷键、权限、周报时间和筛选行，共 78 项。另在成员、设备等 10 类列表核对 104 种配色和宽度组合。对比页覆盖 173 个场景。AI 与远程服务用模拟数据，打印检查到 PDF。证据在 `2026-12-28-ui/`。 |
| [module-walkthrough.md](./module-walkthrough.md) | 按业务路径查找相关 PR、复现条件和现场待验项 | 2026-12-14，`test/module-walkthrough` 汇总 `ff4395a` 上的独立分支和临时组合副本。区分原有科研流程与待审改动，下面的历史记录保留当时的范围 |

## 基线前提

- 已运行 `bash .claude/skills/verify-lab/scripts/launch.sh`，并且 `doctor.sh` 全部为 ok。
- 应用地址 `http://127.0.0.1:5273`，数据库 `lab_verify_<运行编号>`，种子账号和项目见 `../SKILL.md`。保留本次启动输出的清理命令。
- 每个功能文件都从刚启动的状态开始，除非文件里另写了前提。
- 只驱动本次 launch.sh 启动的实例。

### 详情页长名称复查

| 文件 | 详情页验证 | 实际走通 |
|---|---|---|
| [phone.md](./phone.md) · [knowledge.md](./knowledge.md) · [project-tasks.md](./project-tasks.md) · [meetings.md](./meetings.md) | 资产、详情页头、文档和附件长名称 | 2026-12-14，`feat/detail-card-wrap`，320 至 1440 像素，含预览、跨角色下载与内容比对 |

## 驱动约定

| 多人共用网络 | 实际走通 |
|---|---|
| [集中入组](./signup.md) | 2026-12-15，基于 `ff4395a`。同一来源开 11 个独立会话，修复前第 11 份被限流，修复后 11 份全部待审核。证据在 `2026-12-15-audit-signup-after/` |

- 每个账号一个 `isolatedContext`，名字就用账号名，例如 `s_a`。
- 按无障碍名称定位：按钮文字、输入框标签、菜单项文字。名称照抄下面文件里的写法，包括全角括号和斜杠两侧的空格。必填字段的名称前有星号，例如 combobox "*项目"、textbox "*名称"。
- 标着"未走过"的功能文件是按页面代码写的，第一次走时以快照为准，把不一致的地方改回文件里。
- 下拉框用"点击 → `ArrowDown` → `Enter`"选择，详见 `../SKILL.md`。

### 登录中断与恢复

| 功能 | 已走过的场景 | 最近验证 |
|---|---|---|
| [login.md](./login.md) | 会话重试、首次改密、退出和重新登录、目标页权限 | 2026-12-14，`feat/session-startup-recovery`，320、390、1440 宽，含断网和响应丢失 |
| [账号与安全](./login.md#账号与安全) | 邮箱红点、绑定与换绑、二次验证、设备及登录提醒 | 2026-12-21，`feat/account-security-1221`。隔离 PostgreSQL 走查 0006 升级。桌面和手机浏览器核对红点、验证码、恢复码、找回密码、会话退出、组管理员及运维代关、操作日志。测试 SMTP 延迟应答时能先登录，恢复后只发一封新设备提醒 |

### 成员自己的 AI 客户端

| 功能 | 已走过的场景 | 最近验证 |
|---|---|---|
| [MCP 服务](./agent-access.md) | 提示词、三种命令、授权、取消、没登录和首次改密后回到授权页、参数被改、续期、断开、退出、交周报和下载 | 2026-12-24，`feat/agent-oauth-1224`。真实的 Codex 和 Claude Code 用一次性配置，Linux 经生产 Compose 和 HTTPS，Windows 用桌面端自带的 Codex，320 到 1920 宽。工具按开关和角色变化由后端测试覆盖。没有点过 ChatGPT 桌面端的按钮，没有用 Mac。12-25，`feat/agent-any-client-1225`：真实的 VS Code、Cursor、OpenCode、Pi 和 Gemini CLI 用一次性配置登录并列出工具，提示词、三张卡片在 320 到 1440 宽检查 |

### 本地 AI

| 功能 | 已走过的场景 | 最近验证 |
|---|---|---|
| [本地 Codex](./codex.md) | 分组授权、共享预算、密钥和本地配置 | 2026-12-18，隔离 Magpie、Nginx 和模拟上游。网页版与本地调用、换钥和撤销，320、390、1400 宽。另在 `feat/bundle-windows-assistant` 用模拟网关核对下载文件、成员权限和密钥状态，320、390、1440、1920 宽 |
| [我的设备](./codex-handoff.md) | 电脑授权、跨设备历史、原对话续聊、审批和撤销 | 2026-12-19，两套隔离 Codex App Server 与模拟模型，双窗口、命令拒绝、文件批准、CSV 预览，320、390、768、769、1024、1360 宽。2026-12-21 在 Chromium 和 WebKit 用模拟设备核对手机输入字号、长模型、权限和对话操作，覆盖 320 至 1280 宽及短视口。主屏幕标记已检查，未用实体 iPhone。同日 `ui/member-directory-1221` 复验单行模型、面板内 Fast、无思考档位的模型、键盘调整和运行中保留草稿，见 `2026-12-21-codex-composer/` |
| [切换提供商](./codex-handoff.md) | 保留设备连接、按窗口恢复对话 | 2026-12-19，`feat/provider-handoff`，真实 App Server、模拟登录和上游，HTTPS 双窗口，1360 和 390 宽。停用模拟中转站后新任务仍由另一提供商处理。旧删除确认用组件测试覆盖 |
| [本机重连提示](./codex-handoff.md) | 连续失败提示、恢复列表、保留草稿 | 2026-12-19，`fix/codex-reconnect-guidance`，Chrome 320、390、1360 宽，模拟站点和本机故障，核对第三次提示、每四秒重试、恢复后只重读列表与原对话 |

## 证据与跳过

| 受限条件 | 核对结果 |
|---|---|
| [设备使用登记](./equipment.md) · 低磁盘余量 | 2026-12-15，基于 `ff4395a` 的上传保护修复。隔离实例调高余量阈值，带照片返回 507，移除照片后异常登记成功，管理员看到待检查。证据在 `2026-12-15-audit-disk-final/` |

- 证据放在 `backend/var/verify-evidence/<日期>-<功能文件名>/`。
- 界面证据：截图加无障碍快照。数据变化要再从第二个视角确认（query.sh 读数据库、看磁盘，或者换一个账号查看）。
- 走不通的步骤写清尝试了什么、缺什么前提；不要用另一条路径代替后报告"已验证"。

### 注册状态走查

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [signup.md](./signup.md) | 链接迟到、两个窗口更换与关闭、失败重试、申请丢失响应、拒绝后重申请和审批 | 2026-12-14，`feat/registration-link-state`，隔离 Chromium 390、1440 宽 |

## 功能文件格式

每个文件以 H1 标题开头，接一段话说明用户看得到的行为，然后依次是四个 H2：`Sub-features`、`How to get to it (user POV)`、`Driving it with chrome-devtools MCP`、`Gotchas`。只写用户路径、元素名称、前提条件和可观察的结果，不写实现细节。

### 手机卡片中的长文本

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [phone.md](./phone.md) | 报销说明、采购用途、项目最新进展的换行和电脑悬停查看 | 2026-12-14，`feat/mobile-card-text`，320、390、768、769 和 1440 宽 |

## 功能

### 运维查询

| 功能 | 实际走通 | 最近验证 |
|---|---|---|
| [邮件和公告](./system.md#sub-features) | 延迟读取和保存，断网后重试，核对本机收件箱与设置记录 | 2026-12-21，`fix/guard-system-settings-requests`，390、1440 宽 |
| [登录记录](./system.md#登录记录) | 采集关闭与开启、权限、筛选、第二页重试与过期页 | 2026-12-14，`feat/login-history-retry`，桌面及手机视口 |

### 从页面到打印文件

| 功能 | 实际走通 | 最近验证 |
|---|---|---|
| [二维码标签](./labels.md) | 设备、试件、耗材，A4 实际页数与解码，缺项重试和首次改密回跳。仍需实物试印 | 2026-12-14，`feat/label-print-sheets` 本机隔离实例 |

### 分功能记录

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [navigation.md](./navigation.md) | 可收起的侧栏分组、模块颜色、共用的顶栏标签、离开前提醒 | 2026-11-21，PR #39 分支（mgr，1440 宽）。2026-12-14 在 `feat/tablet-sidebar` 用 12 页对照宽窄窗口，复验侧栏偏好、触摸、菜单权限和手机抽屉 |
| [search.md](./search.md) | 分组搜索、角色范围、导航、窄屏 | 2026-11-23 issue #48 其余提案分支走过新增类别（成员、经费、报销、任务、行动项、文件）、编号搜索和 ↑ / ↓ / Enter；里程碑、角色范围、窄屏未走 |
| [notifications.md](./notifications.md#sub-features) | 未读筛选与批量范围 | 2026-12-26，`fix/notifications-task-tab-1226` 电脑指派任务，390 宽手机点开新旧两条通知都直达任务，核对已读。从项目列表进入仍在进展。 2026-12-14，`feat/notification-read-scope` 在 1440、390、320 宽走通项目和组会混合通知、单条和按模块已读、角标、跳转、外组空列表、21 条未读末页回退和全量已读 |
| [lists.md](./lists.md) | 即时搜索、按列排序、新筛选、编号搜索、远程下拉、填写提示、上传中离开先问 | 2026-11-23 issue #48 其余提案分支走过设备、采购、任务看板；上传中离开先问、知识库标签筛选未走 |
| [datasets.md](./datasets.md) | 数据集页：旧地址跳转、提交时的版本与 ZIP、被引用处、下载与 SHA256、隔离、项目成员看到的文件数字 | 2026-12-24，`fix/dataset-update-1224`，实验草稿删除后旧页保存返回 404，数据集保持删除。2026-11-25 #58 P1 分支 `feat/p1-research-records` 走过（证据 `2026-11-25-p1-research/README.md`，文件夹拖入用合成 drop 事件；手机宽度未走）；改版前：2026-11-17 `d01c121`，2026-11-23 `e10bbb5` 实测预览与整包下载；2026-12-15 `fix/shared-file-stats-and-scripts` 上用脚本（Playwright 连本实例的 Chrome）走过 `datasets-member-numbers`，证据 `2026-12-15-followup-stats-scripts/` |
| [notifications.md](./notifications.md) | 通知角标、跳转、已读和账号隔离 | 2026-11-23 issue #48 其余提案分支走过按模块筛选、单条标为已读和新增的几类通知；账号隔离未走 |
| [lists.md](./lists.md) | 列表失败重试、失效页返回和勾选清理 | 2026-12-14，`feat/paged-list-recovery` 上用设备和报销验证查询失败、重试、分页和切换菜单，未给每个模块断网 |
| [login.md](./login.md) | 首页、登录弹窗防误关、首次登录改密、退出 | 2026-11-22 首页改版时走过 `home`、`home-next`、`login-ok`、`login-wrong`（见 login.md 顶部）；改版前没按本文件的步骤走过；2026-11-17 在本机试用栈（`scripts/trial.ps1`，不是 verify-lab 实例）上走过 `login-ok`、`login-wrong`、`login-first-change`（运维、管理员、学生各一次），`login-logout` 未走 |
| [登录框](./login.md) | 新会话登录、点击背景和拖选文字 | 2026-12-18，`c91b9f25`，Chrome 1440 宽拖选两个输入框后在框外松手、390 宽模拟触屏点击背景，输入保留，Esc 和关闭按钮可退出，重新打开后登录成功。2026-12-21 在 WebKit 用六个无 Cookie 的新会话分别登录，一次提交即返回目标页 |
| [experiments.md](./experiments.md) | 实验与原始数据：草稿（项目选填）、现场照片、上传与同名拒绝、拖入文件夹、删除未锁定文件、提交锁定、导师退回、修改历史、项目内共享、隔离、预填 | 2026-12-26，`fix/dataset-upload-leave-1226` 在 390 和 1366 宽核对上传中离开只收首份、留下传完三份，新建时自动保存仍能继续，证据 `2026-12-26-experiments/`。 2026-12-24，`fix/draft-files-1224`，实验和数据处理共用的 `draft-upload-delete` 已通过。Chrome 双标签页验证重名、删除和迟到的上传，核对数据库与磁盘，证据 `2026-12-24-audit/`。2026-11-25 #58 P1 分支 `feat/p1-research-records` 走过（证据 `2026-11-25-p1-research/README.md`，文件夹拖入用合成 drop 事件；手机宽度未走）；2026-12-15 `fix/v0.2.0-review` 上用脚本（Playwright 连本实例的 Chrome）走过 `experiments-submit-waits`（关提示不漏传、提交期间照片区不可点）和 `experiments-saving-readonly`（390 宽），证据 `2026-12-15-v021-fixes/`；同日 `fix/shared-file-stats-and-scripts` 上用脚本走过 `experiments-shared` 里列表"文件数"的部分，证据 `2026-12-15-followup-stats-scripts/` |
| [runs.md](./runs.md) | 数据处理：缺项提示、只写方法说明也能提交、脚本与结果文件、版本固定、引用队友已提交的实验、被退回后不能提交、复制共用脚本、共用提示与删除确认、私有草稿新传的脚本不共享、旧实验的多份版本 | 2026-11-25 #58 P1 分支 `feat/p1-research-records` 走过（证据 `2026-11-25-p1-research/README.md`，文件夹拖入用合成 drop 事件；手机宽度未走）；2026-12-15 `fix/v0.2.0-review` 上用脚本走过 `runs-copy-private-file`、`runs-legacy-versions`、`runs-saving-readonly`（390 宽），证据 `2026-12-15-v021-fixes/`；同日 `fix/shared-file-stats-and-scripts` 上用脚本走过 `runs-shared-scripts`、`runs-delete-confirm`（含另一个标签页删掉或新复制一条之后的确认框、结果文件夹共用；接口失败时的文字和"确认框出来前开始上传"只有前端测试），证据 `2026-12-15-followup-stats-scripts/` |
| [reports.md](./reports.md) | 交压缩包、预览、补交、替换、按周连续看、评语、谁要交、模板、到期清理 | 2026-12-26，`fix/report-current-preview-1226` 在 390 和 1366 宽延迟一次真实预览响应，核对替换后下载地址、导师评语和学生端回显，证据 `2026-12-26-reports/`。 2026-12-24 `feat/weekly-package-1224` 用真实后端、数据库、预览镜像和后台命令走过主流程，证据 `2026-12-24-weekly-ppt/`。以下是改版前的记录： 其余流程待复验；2026-11-23 `e10bbb5` 实测跨年带入、上周缺报、未交名单失败后重试；`reports-manager-not-advisor` 在 R1 分支上走过；2026-11-25 在 #58 P4 分支走过 `reports-withdraw`、`reports-files`、`reports-week-records`、`reports-digest-review`，证据在 `2026-11-25-p4-reports/`；2026-12-15 `fix/v0.2.0-review` 上用脚本走过 `reports-files` 的上传与提交互锁（390 宽），证据 `2026-12-15-v021-fixes/` |
| [signup.md](./signup.md) | 学生用注册链接申请、邮件启用时先用邮箱验证码核对邮箱、待审核不能登录、管理员通过 / 拒绝 / 全部通过、换链接后旧链接失效 | 2026-12-16 `feat/signup-email-code` 走过 `signup-email-code`（1440 和 390 宽，证据在 `2026-12-16-signup-email-code/`）。2026-11-20，基于 `c22694e` 的改动：全部子功能走通（`signup-hidden` 用学生丙的视角看）；"复制链接"没有读回剪贴板 |
| [members.md](./members.md) | 管理员新建学生、角色和标签、身份、组内头像与花名册、重置密码 | 2026-12-24，`fix/member-dialog-1224`，保存资料的响应推迟时弹窗不能关、输入框变灰，返回后编辑第二人正常。2026-11-17 在本机试用栈上走过 `members-create`、`members-no-edit-supervisors`；2026-11-23 在 R1 分支上走过 `members-identity`、`members-filters`、`members-manager-tag`（另外走过取消管理员、导师给自己加管理员）。2026-12-14 `feat/compact-table-columns` 核对学生可见范围、联系方式、排序、双角色菜单与运维账号列。证据在 `2026-12-14-columns-after/`。2026-12-16 `fix/identity-follows-role` 走过新建和编辑学生时的身份选项，证据在 `2026-12-16-identity-follows-role/`。2026-12-21 在隔离实例核对同组头像、跨组拒绝、21 人翻页、年级筛选、组合筛选及导出，证据在 `2026-12-21-members/`。同日 `ui/member-directory-1221` 检查导师兼管理员的操作、姓名与学号间距、长邮箱换行、窄屏固定列和手机筛选，见 `2026-12-21-codex-composer/` |
| [equipment.md](./equipment.md) | 设备台账、拖选预约、提前结束、预约列表、扫码登记、重叠与并发拒绝、使用登记与照片、待检查、编辑不覆盖待检查、取消、实验记录选设备、修改历史显示名字、维护预约、导师只读、外组隔离、手机日视图 | 2026-11-17，代码 `e6d92a7`；"编辑不覆盖待检查"在 F1 修复后单独走过；修改历史显示名字、维护预约、导师只读在第二期收尾时走过；`booking-max` 在 `c38b47a` 上走过；集成实例中管理员已打开使用统计页；Excel 下载仍以自动测试为据 |
| [equipment.md](./equipment.md) | 预约筛选链接、视图切换、清单搜索、时区提示 | 2026-12-14 在 `feat/booking-calendar-filters` 复验工作台、项目、单设备、手机登记、桌面拖选、并发、提前结束、取消和延迟加载后的预约配色 |
| [labels.md](./labels.md) | 设备与试件二维码标签、批量或单件打印、扫码登录与首次改密回跳 | 集成实例已核对设备与试件的打印入口、首次改密回跳；纸质标签和实体扫码待验证 |
| [耗材流水](./consumables.md) | 重开流水 | 2026-12-24，`fix/consumable-edits-1224`，隔离 Chrome 和 PostgreSQL，21 条流水分两页读全 |
| [consumables.md](./consumables.md) | 耗材新增、入库、领用与超量拒绝、低库存提醒、盘点、流水、退回、导师只读、外组隔离 | 2026-12-14，`feat/stock-in-purchase` 在电脑和手机走通采购转入、连续入库、结束关联、领退、两种过期盘点、扫码入口、批次、提醒和流水导出，未实物扫码 |
| [项目](./project-tasks.md) 和 [经费来源](./procurement.md) | 两页同时编辑，结束项目时改阶段，停用经费时改备注 | 2026-12-24，`fix/project-fund-patch-1224` 与 `fix/member-dialog-1224` 组合验证。Chrome 同时放行两次保存，刷新两页并回查数据库，两项改动都在，证据 `2026-12-24-audit/` |
| [specimens.md](./specimens.md) | 试样与标准件：新增与缺陷参数、盲测时学生看不到（页面和接口）、借用与逾期、别人借不了、归还、公开缺陷参数、修改历史不记数值、实验记录选台账试件 | 2026-11-18，分支 `feat/specimens`（走查中发现详情地址直接打开是"页面不存在"，修好路由后重走）；集成 Chromium 已走借用筛选、外组隔离及点击侧栏清除逾期筛选；2026-11-23 `e10bbb5` 实测两次带照片归还后展示最新位置 |
| [procurement.md](./procurement.md) | 经费来源、采购申请、附件、初审退回、过期审批被拒（409）、两级审批、手机宽度终审、批准后改价重审、已采购 / 已到货、设备和入库关联、外组和同组隔离 | 2026-12-24，`fix/member-dialog-1224`，新建经费来源的响应推迟时按 Esc 不关。停用负责人后只改备注，原关联保留。2026-11-17，代码 `4692d22`（走查中修的问题已包含在内）；`total-limit` 在 `b136cfa`、`attachments-after-review` 在 `c38b47a` 上单独走过；2026-11-23 在 R1 分支上走过 `two-level`、`same-reviewer`（导师兼管理员、组里唯一的终审人）。2026-12-14 在 `feat/reimbursement-attachments` 复验退回、重送后拒绝旧审批、两级审批、改价重审和到货发起报销，附件慢网步骤见 [报销](./reimbursements.md) |
| [操作日志](./system.md#操作日志) | 改权限、调整周期、批量冲突和整批展开 | 2026-12-17，`feat/ops-change-history`，隔离网关和 2 名模拟学生，320 至 1400 宽，运维可见，另 4 种身份均被拒绝 |
| [system.md](./system.md) | 运维账号侧栏九页：存储与备份（含用量）、账号、课题组、功能管理、AI 服务、邮件、版本、登录记录、操作日志，管理员可改本组财务邮箱 | 2026-12-24，`fix/member-dialog-1224`，编辑账号、新建课题组的响应推迟时弹窗不能关，重名错误标在当前表单。`module-controls` 和 `module-sweep` 的浏览器记录见本机 `2026-12-16-module-controls/`。2026-11-22 拆页时走过 `ops-landing`、`backup-status`（菜单"需处理"随重新检查出现和消失）、`not-for-others`、`storage-usage`（只有 0 B 的合成数据）；2026-11-17 验证邮件与账号（`74595d4`）；集成 Chromium 已打开存储与备份、容量和登录记录标签；2026-11-20 验证备份状态 `backup-status`（基于 `fdb4524` 的改动，逾期只有自动化测试）；2026-11-23 在 R1 分支上看过账号编辑框（基础角色、管理员 / 终审人勾选、身份、入学年份、词条）；2026-12-16 `fix/identity-follows-role` 走过 `accounts-identity`（证据在 `2026-12-16-identity-follows-role/`）；2026-12-16 `feat/mail-branding` 的 `mail-dress` 没有从页面上走（验证实例被另一个会话占用），改为经真实 SMTP 往本机收件箱发三封后读回（证据在 `2026-12-16-mail-design/`）；学校 SMTP 待验证 |
| [lists.md](./lists.md) · [system.md](./system.md) | 百条以后选人、选设备、搜耗材、选课题组 | 2026-12-14 `feat/complete-directory-options` 分支用四份各 103 条的目录走过。1440 宽核对设备、项目、年级、词条、日历和运维开通账号，390 宽核对试件，两种宽度都走过耗材流水。证据在 `2026-12-14-directories-before/` 和 `2026-12-14-directories-after/` |
| [网关磁盘](./system.md#网关磁盘预警) | 未配置、增长过快、逾期、损坏 | 2026-12-17，`feat/gateway-storage` 以合成读数在 320、390、900、1370 宽检查。采样脚本另在 Ubuntu 临时目录测试 |
| [equipment.md](./equipment.md) · [consumables.md](./consumables.md) · [reimbursements.md](./reimbursements.md) | 预约、流水、报销的单日区间与导出 | 2026-12-15，`refactor/shared-day-params` 在 1440 和 390 宽度复查本地零点后的预约、入库、两笔报销与统计。核对四份 Excel 和六个查询对空值及非法日期的处理。证据在 `2026-12-15-audit-dates-ui/` |
| [knowledge.md](./knowledge.md) | 知识库：新建文档、多版本与 SHA256、PDF 打开 / 其他下载、按设备编号和名称搜索、其他学生只读、只有管理员能删、设备页"资料"、外组隔离 | 2026-11-17，代码 `3c45126`；证据在 `2026-11-17-phase4/`；2026-11-23 `e10bbb5` 实测GB18030 中文附件预览 |
| [project-tasks.md](./project-tasks.md) | 项目任务、里程碑、历史、权限和工作台，进展改删、项目文件、逾期直达 | 2026-12-24，`fix/member-dialog-1224`，项目里有停用的成员时，只改阶段、再加一名新成员都能保存，原成员保留。2026-11-23 issue #48 B8/U1/U3 分支走过历史显示名字、里程碑边框和 `?tab=`；2026-11-25 在 #58 P4 分支走过 `project-files`、`log-edit`、`assets`、`overdue`，证据在 `2026-11-25-p4-projects/`；其余未走过 |
| [meetings.md](./meetings.md) | 组会：新建、汇报人上传 PPT、其他学生只读、工作台"我的行动项"、负责人勾选完成、外组隔离、时间地点与记录人 | 2026-12-26，`fix/meeting-edited-fields-1226`，管理员和记录人分别编辑行动项与纪要、地点，交换保存顺序并用手机和数据库核对。 2026-11-17，代码 `e4786ff`（走查中看到上传提示和文件选择框只列 PDF / JPG / PNG，改为任意类型后重走；`upload_file` 不受 `accept` 限制，`accept` 没有读回）；证据在 `2026-11-17-phase4/`；2026-11-25 在 #58 P4 分支走过 `time-place-recorder`、`recorder` 和导师勾行动项完成，证据在 `2026-11-25-p4-meetings/` |
| [achievements.md](./achievements.md) | 成果：登记、上传全文、按类型 / 年份 / "已录用（含已发表）"筛选、导出清单加全文、外组隔离 | 2026-12-24，`fix/excel-text-1224`，标题含换页符和 U+FFFE，核对 Excel 和 ZIP 的两行清单、纯文本、原始记录及 PDF 文件内容。2026-11-17，代码 `e4786ff`；第一篇论文走的表单，另外 4 条对照记录是用同一接口直接建的；外组导出只看了状态码，内容由后端测试核对；证据在 `2026-11-17-phase4/`；成果统计：待真实浏览器走查 |
| [reimbursements.md](./reimbursements.md) | 交接版本核对、补发票、批量确认、退回和统计乱序 | 2026-12-14 在 `feat/reimbursement-handoff` 走过双窗口、手机、只读和 Excel 对照 |
| [reimbursements.md](./reimbursements.md) | 登记报销、没有发票不能交财务、交财务后只读、管理员退回、到账、修改历史、统计与 Excel 导出、财务提醒提示、导师和其他学生的权限 | 2026-11-17，代码 `4692d22`；交财务后不能上传在 `c38b47a` 上走过；对话框里改了不存直接交财务、财务提醒先确认、手机表单一列在 2026-11-23 issue #48 分支上走过；真实发信未验证 |
| [phone.md](./phone.md) | 手机骨架：底部标签栏、列表页顶栏和按钮、列表变卡片、筛选收起、全屏弹窗、详情字段一行一对、电脑不受影响 | 2026-11-21，本地 390×844 走过成员、设备台账和详情、新建设备、报销（两组按钮）、工作台、菜单抽屉；1440 宽对比设备台账。2026-12-14 `feat/phone-list-navigation` 核对 320 至 1440 宽的分页，手机筛选与跨月日期范围，证据在 `2026-12-14-phone-lists-after/` |


| 文件 | 补充验证 | 实际走通 |
|---|---|---|
| [knowledge.md](./knowledge.md) | 版本上传与未保存的文档修改 | 2026-12-14，`feat/knowledge-version-edits` 复验中断重试、版本补齐、错开编辑、离开提醒、下载、预览、标签和跨组隔离，未测大文件 |

2026-11-23 在 issue #48 B8/U1/U3 分支（`fix/issue-48-b8-u1-u3`）上走过：equipment 的 `mobile`、`booking-link`；achievements `phone-title`；meetings `not-found` 和行动项手机卡片；consumables 到期文字；reports `reports-week-fixed`、`reports-feedback-guard`；system `mail-unsaved`；login `login-wrong`（重开不留红字）、`login-first-change`（连点只发一次）；knowledge 菜单清掉设备筛选；phone `phone-two-tags`；首页图标在 375 / 490px 不出卡片。证据在 `backend/var/verify-evidence/2026-11-23-issue48-b8/`。

### 工作台预览验证

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [workbench.md](./workbench.md) | 超过 20 条的待办和预约、名单人数、角色范围 | 2026-12-14，`feat/workbench-preview-counts`，320、390、1440 宽 |

2026-11-23 在 issue #48 其余提案分支（`feat/issue-48-rest`）上走过：procurement、reimbursements、consumables 的采购到货链（入库、登记为设备、发起报销、低库存发起采购、批量交财务）；consumables 标签扫码领用和流水；equipment 提前结束、预约列表、"登记本次使用"；meetings 导师新建、带入行动项、行动项标签页；reports 提醒未交的人；project-tasks 资产标签页、成员写进展、看板按负责人筛选；datasets 拖入上传（合成 drop 事件）；experiments 关联数据集按编号远程搜索；工作台新待办。证据和没走的部分在 `backend/var/verify-evidence/2026-11-23-issue48-rest/README.md`。

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [achievements.md](./achievements.md) | 成果全文导出上限与失败后重试 | 2026-12-15，`fix/achievement-archive-size` 在 1440 和 390 宽度复验超限、筛选重试、Excel 和 ZIP 全文校验，外组 ZIP 只有空表。证据在 `2026-12-15-audit-zip-browser/` |

开发计划里"未在浏览器验证"的项目（导师角色、退回、修改历史抽屉、处理记录完整提交、窄屏等）还没有对应的功能文件或尚未走过；做这些功能时按上面的格式补齐。

2026-12-14 在 `feat/stock-in-purchase` 核对批次期初转拨净额为零、近效期优先、过期不可领用、清零后退回原批次。隔离证据在 `2026-12-14-stock-batches/` 和 `2026-12-14-stock-ledger/`。

### 统计与导出复验

| 文件 | 内容 | 实际走通 |
|---|---|---|
| [equipment.md](./equipment.md) · [achievements.md](./achievements.md) | 设备使用统计、成果统计、Excel | 2026-12-14，`feat/stats-filter-export` 复验无效区间、失败重试和迟到响应，核对跨月、四种设备分组、多人署名去重及外组空表。未实测成员转组后的匿名分组 |

### Linux 合成数据试跑

浏览器试跑草稿新增独立 GitHub Actions 工作流，仅对 `test/browser-experiments-reports` 同仓分支 PR 启动。实验记录与周报分别用一个 Ubuntu 托管作业，复用现有合成账户；PostgreSQL、Django、Vite、ChromeDriver 都只监听回环地址。没有生产数据、凭据或调度。截图、可见文字和数据库只读断言存到 3 天过期的合成证据附件，不提交到仓库。

- 实验记录：通过页面新建数据集并上传第一、第二份文件；用数据库核对文件清单、版本固定、退回状态和历史。
- 周报：用数据库核对交压缩包、已阅、评语，以及替换后同一周仍只有一份。

| 功能 | 已走过的场景 | 最近验证 |
|---|---|---|
| [首页](./login.md)、[搜索](./search.md) | 窄屏插图、登录入口和五种身份的搜索与详情 | 2026-12-14，`feat/home-visibility-copy`，两名作者的实验与周报草稿、键盘和手机跳转，不含共享项目 |

2026-11-19 在集成提交 `e37d56d` 上，10 个合成 Chromium 场景全部通过，涵盖实验、周报、登录与改密回跳、成员、处理记录、组会、成果、知识库、试件筛选和 390×844 窄屏。运行记录保留各作业的断言结果，合成证据附件保留 3 天。[集成浏览器验证](https://github.com/cacdcaecawae/lab-management-platform/actions/runs/44661844878)

本机隔离实例另用管理员、运维和学生走通 12 条页面路径；证据在 `backend/var/verify-evidence/2026-11-19-pr-integration/`。窄屏只验证合成账号的菜单页，实体设备和纸质标签仍待现场验证。

### 跨时区期限

| 功能 | 结果 | 验证时间与分支 |
| --- | --- | --- |
| [试件](./specimens.md)、[耗材](./consumables.md)、[项目任务](./project-tasks.md)、[组会](./meetings.md) | 北京、悉尼、蒂华纳查看同一批合成记录，逾期与过期标记一致。逾期行动项完成后移出筛选结果 | 2026-12-14，`feat/deadline-local-days`，Chromium 390、820、1440 宽 |
