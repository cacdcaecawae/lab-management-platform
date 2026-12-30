# 系统架构

依据：`../2026-11-16_课题组管理平台研讨_会议纪要.md`（业务意图）、`../2026-11-16_课题组管理平台_开发手册_v0.1.md`（功能细节）。冲突时以会议纪要和最新开发指令为准。

## 总体

模块化单体：一个 Django 项目 + 一个 Vue SPA + 一个 PostgreSQL。

```
本人浏览器 ──WSS──> Nginx ──> 设备中继 <── Nginx <──WSS── 电脑助手 <──> 本机 Codex App Server

本地 Codex（可选）──HTTPS──> Nginx ──┬── 内部鉴权 /api/codex/check/ ──> Django（仅密钥）
                                      ├── 同机 POST /codex/v1/responses、images/*、alpha/search ──> 私网 Magpie ──> 获准的模型服务
                                      ├── 同机 WebSocket ──> 后台中继（逐轮鉴权）──> 私网 Magpie
                                      └── 异机 /codex/v1/responses、images/*、alpha/search ──> Django 流式转发 ──HTTPS──> Magpie

浏览器 ──HTTPS──> Nginx ──┬── /            Vue 打包后的静态文件
                          ├── /api/  ──> Gunicorn ──> Django ──> PostgreSQL
                          │   （/admin/ 只在服务器本机的 127.0.0.1:8091，见 infra/nginx.admin.inc）
                          └── （文件下载也走 /api/，由 Django 校验权限）      └──> 文件存储（DATA_ROOT 或以后的对象存储）
```

开发环境：PostgreSQL 用 Docker 启动；Django（`runserver`）和 Vite 在本机运行；Vite 把 `/api`、`/admin` 代理到 Django，浏览器只看到一个源，Session 和 CSRF Cookie 的行为与生产环境一致。

AI 网关（Magpie）独立部署。第一期[暂缓 AI](../.agents/notes/implemented/feature/2026-11-16-ai-module-deferred.md)的决定已经调整，试用功能默认关闭，按组单独开通。

[AI 服务](ai-service.md)与功能开关共用 `core.ModuleSettings` 单行设置和版本号。一个请求只读一份网关快照，流式回调沿用其凭证和地址。检测密钥和管理密钥各自加密，派生密钥区分地址和用途。异机每次连接核对 DNS 的全部结果，TCP 使用已检查的地址，TLS 保留原始主机名。后端容器在迁移完成后启动单独的 `monitor_ai` 进程，启用前不发模型请求。各进程在事务内领取到期任务，事务外调用模型。结果表只保留模型、时间、是否定时、耗时和状态。

[我的用量](../.agents/notes/implemented/feature/2026-12-17-personal-ai-records.md)在服务器上按当前成员、课题组和网关调用方读取。本人可查近期请求指标。管理员与导师的汇总权限不授予其他人的逐条记录。Phase 不再落一份明细。

## 后端 Django Apps

按层排列，下层不引用上层。"可以引用"一列由 `scripts/check_module_deps.py` 检查（后端测试 `backend/tests/test_module_deps.py` 会运行它），新增模块或依赖时同时改脚本和这张表。方案见[模块边界](../.agents/notes/implemented/architecture/2026-11-17-module-boundaries.md)。

| 层 | App | 职责 | 可以引用 |
|---|---|---|---|
| 底座 | `core` | 数据范围（`scope_private` / `scope_research` / `scope_group`）、权限类、统一错误格式、分页、修改历史、文件存取（`files.py`）、Excel 导出、邮件发送与 SMTP 配置（`SiteSettings`）、站内通知 | 运行期只用 Django / DRF；通知迁移引用账号及课题组模型 |
| 账号 | `accounts` | 课题组 `ResearchGroup`、自定义用户 `User`、登录/退出/改密、成员管理接口 | core |
| 可选 | `codex_access` | 网页和本地共用的网关授权、计量、个人密钥和用量。同机 POST 直达网关，WebSocket 经后台中继，异机经后端流式转发。管理员和导师管理本组授权，成员本人领取密钥 | accounts、core |
| 可选 | `agent_access` | MCP 服务：成员自己的 AI 客户端在浏览器里取得授权，MCP 端点、工具和文件令牌。只通过 REST 接口使用别的模块 | accounts、core |
| 项目 | `projects` | 项目、项目成员、项目进展、任务、里程碑 | accounts、core |
| 业务 | `datasets` | 记录的文件（数据集）：上传/下载、SHA256、不可覆盖、版本、未锁定文件的删除；文件的共享范围（`queries.py`） | projects 及以下 |
| 业务 | `procurement` | 经费来源、采购申请与两级审批、报销与统计、财务提醒 | projects 及以下 |
| 业务 | `meetings` | 组会、议程、行动项、附件 | projects 及以下 |
| 业务 | `achievements` | 论文、专利、获奖、软著，导出 | projects 及以下 |
| 业务 | `specimens` | 试样与标准件台账、缺陷参数（盲测时对学生隐藏）、借用登记 | projects 及以下 |
| 业务 | `equipment` | 设备台账、预约（排他约束防冲突）、使用登记与照片、异常邮件 | procurement、projects 及以下 |
| 业务 | `inventory` | 耗材品类、出入库流水（库存由流水汇总） | procurement、projects 及以下 |
| 业务 | `research` | 实验与原始数据（自带原始数据文件和现场照片，可关联台账设备和试件）、数据处理（引用实验，自带脚本和结果文件）、提交/退回、修改历史 | datasets、equipment、specimens、projects 及以下 |
| 业务 | `knowledge` | 知识库文档与版本 | equipment、projects 及以下 |
| 业务 | `reports` | 每周的压缩包、PPT 预览、评语、谁要交和未交名单、模板 | research、datasets、projects 及以下 |
| 汇总 | `workbench` | 工作台与存储汇总接口、每日提醒发送去重账本 | 所有业务模块 |
| 汇总 | `system` | 系统管理 `/api/system/`，含功能管理、AI 服务与检测、运维记录、邮件配置、课题组和所有组的账号 | accounts、core |
| 可选 | `assistant` | `/api/ai/` 网页对话、附件、管理员和导师按组授权及查看用量。会话只按本人及当前组过滤 | accounts、core、codex_access.shared |

模块的对外部分：别的模块只能引用 `models`、`serializers`（简要序列化器、"本组对象"选择字段）、`mixins` 和专门给别人用的文件（`versions.py`、`queries.py`）；`views`、`urls`、`admin` 属于模块内部。被几个模块共用的查询放进 `queries.py`，例如"哪些采购单等我审批"（`procurement/queries.py`）由采购列表和工作台共用。测试、迁移、`conftest.py` 不受这些规则限制。

模块边界（第一期多代理开发时的分工规则）：
- **第一期全部模型和 0001 迁移由主代理在基线中定义。** 子代理只写序列化器、视图、`urls.py`、业务校验和测试；确需改模型时，只能改自己 app 的 `models.py` 并生成本 app 的迁移，同时在交付说明里写明。
- 公共文件（`config/*`、`core/*`、`conftest.py`、`accounts/models.py`、`docs/*`、`frontend/src/api/client.ts`）只由主代理修改。
- 每个 app 在 `config/urls.py` 中已挂载到 `/api/`，子代理只改本 app 的 `urls.py`。

## 权限与数据隔离

[全站功能管理](../.agents/notes/implemented/feature/2026-12-16-module-controls.md)由运维在 `/system/modules` 保存。登录、个人资料、改密和运维不随业务功能关闭。业务请求在 `IsActiveMember` 中先验身份，再读取一次 `core.ModuleSettings`，按 Django app 或显式 `module_key` 判断。请求之间不缓存选择。跨模块查询按来源分别过滤，关联字段校验目标模块，姓名选择只返回本组的编号和姓名。设备与预约共用一个开关，实验、数据和处理记录共用一个开关，采购、审批、报销和经费共用一个开关。

「AI 管理」沿用 `/ai/usage`，仅本组管理员和导师可见。网页或本地任一开放即可进入。只访问当前可用的接口，汇总页只读统计，网页对话、个人凭证和设备授权仍归本人。模型准入由 Magpie 决定。网页读取成员调用方的模型目录。网页与本地共享该调用方的周期金额。网页经后端注入内部密钥，设备持有可单独撤销的 Phase 密钥。Nginx 的内部鉴权子请求不接受用户指定的转发目标或凭证。

部署默认保留旧菜单和原业务权限。保存全站选择后，服务端再按 AI 课题组范围、成员角色与授权收窄。已有引用在原权限下可显示摘要，关掉对应功能后不再跳入详情。凭证入口也按当前配置检查。发放个人密钥和登记设备时先核对全站设置，再锁定个人授权或成员，防止关闭入口时签发新凭证。

[远程连接](codex-handoff.md)按本人、课题组和设备授权。浏览器和助手通过同源 HTTPS 站点连接单个 `relay_devices` 进程，独立于 Gunicorn。中继校验会话、设备凭证和开关，为每个浏览器窗口分配独立标识，按标识转发密文。站点保管加密后的设备消息密钥，不保存对话列表和消息。浏览器汇总在线电脑的对话，助手通过本机 Codex App Server 分页查阅和接续原任务。网页 AI 的模型请求另行转给 Magpie。

角色：基础角色 `User.role` 是 `student` 学生或 `advisor` 导师；另有两个可叠加的标签 `is_manager` 管理员、`is_approver` 终审人（[笔记](../.agents/notes/implemented/architecture/2026-11-23-roles-and-identity.md)）。导师看全组的科研记录并批阅；管理员管事务（任何基础角色都可以是管理员，学生 + 管理员看不到别的同学的科研记录）；终审人做采购终审，并能给本组账号加或去掉管理员。下表的 supervisor 指"导师或管理员"。身份、入学年份、在籍状态和词条只用于展示和筛选，不参与权限。运维使用 Django 超级用户（通常不属于任何课题组），登录网页后只有"系统管理"（邮件、课题组、账号，接口 `/api/system/`），在业务接口中不获得特殊权限；`/admin/` 留作少见操作的后备，只在服务器本机的端口上开放（SSH 隧道访问），且要先改掉初始密码。

| 数据类别 | 内容 | 读 | 写 |
|---|---|---|---|
| 个人数据 | 实验与原始数据、数据处理（含它们的文件和照片） | 本人 + 本组导师 | 本人；提交后锁定，导师可退回、批阅 |
| 项目内共享 | 关联了项目并已提交的实验与原始数据、数据处理，连同文件和照片（[笔记](../.agents/notes/implemented/feature/2026-11-25-research-records-merge-and-project-sharing.md)） | 另加该项目的当前成员和负责人 | 只读；可以在自己的数据处理里引用 |
| 个人数据（经费） | 采购申请、报销 | 本人 + 本组管理员和终审人 | 本人；初审：管理员；终审：终审人；报销退回、到账：管理员 |
| 组内公开 | 项目与进展、成员公开信息 | 本组全员 | 项目：supervisor 或项目负责人；成员：管理员 |
| 组内公开 | 项目文件（阶段资料）、进展的修改 | 本组全员 | 文件：项目成员、项目负责人、supervisor 上传，上传人、项目负责人、supervisor 删；进展：记录人、项目负责人、supervisor 改删 |
| 组内公开 | 组会、议程、纪要、行动项、附件 | 本组全员 | 建改：supervisor；本场记录人只改纪要和行动项；删：管理员；附件：议程里的汇报人和 supervisor 上传，上传人和 supervisor 删；行动项完成：负责人或 supervisor |
| 个人数据（周报） | 压缩包、PPT 和页面图片，旧周报的附图、附件 | 本人 + 本组导师 | 压缩包：本人随时可以替换；已阅和评语：导师；旧附件只读。谁要交：导师；模板：supervisor |
| 组内公开 | 项目任务与里程碑 | 本组全员 | 任务建改：项目成员、项目负责人、supervisor；删：任务创建者、项目负责人、supervisor；里程碑增删改：项目负责人或 supervisor |
| 组内公开（第二期） | 设备、预约与使用登记、耗材与流水 | 本组全员 | 台账、入库、盘点：管理员（不含导师）；预约、领用、退回：本人；取消：本人（未开始）或管理员 |
| 组内公开（试样） | 试样与标准件、借用记录；缺陷参数在盲测时（`defects_public=false`）只给管理员和导师 | 本组全员 | 台账：管理员（不含导师）；借用：本人；归还：本人或管理员 |
| 成员隐私 | 学号（登录名）、电话、邮箱 | 本人 + 本组 supervisor | 已有邮箱由本人通过验证流程更换，其他资料由管理员维护（普通学生和自己）。管理员标签：终审人；基础角色和终审人：运维 |

实现规则（必须遵守）：
1. 所有业务视图的 `get_queryset()` 必须用 `core.permissions.scope_private()` 或 `scope_group()` 构造。越权对象因此返回 **404**（不泄露是否存在），而不是 403。
2. 写权限在对象级检查（`IsOwnerOrReadOnly` 等），状态流转在视图里显式检查角色和状态。
3. 引用其他对象（如实验关联数据集、数据处理引用实验）时，被引用对象也必须在同一范围内校验，不能只信任前端传来的 id。
4. 文件下载只能通过带权限检查的视图；`MEDIA_URL` 不对外路由。
5. 默认权限 `IsActiveMember`：未登录 403；初始密码未修改时业务接口 403（`code=password_change_required`）。

## 认证

Django Session（HttpOnly Cookie）+ CSRF。SPA 先 `GET /api/auth/csrf/` 取得 `csrftoken` Cookie，此后所有非 GET 请求带 `X-CSRFToken` 头。登录接口也做 CSRF 校验（防登录 CSRF）。密码哈希、会话、CSRF 全部使用 Django 自带实现。

## 文件存储

- 所有读写都经过 Django Storage API（`FileField`）。开发和单机部署用本地目录 `DATA_ROOT`（持久化卷）；以后改对象存储只需安装 `django-storages[s3]` 并修改 `STORAGES`。
- 磁盘上的文件名由服务器生成（`datasets/<数据集id>/<uuid>`，使用登记照片为 `usage-photos/<uuid>.<扩展名>`），用户文件名只存数据库，杜绝路径穿越。
- 入库时流式计算 SHA256；同一数据集内文件名唯一（数据库约束），重复上传返回 409，不覆盖。
- 未实现：分片上传、断点续传、浏览器直传对象存储、Nginx `X-Accel-Redirect` 下载加速。见 [文件上传与存储](../.agents/notes/implemented/architecture/2026-11-16-file-upload-and-storage.md)。

## 持久化与备份

网关账本由 Magpie 管理。[容量预警](../.agents/notes/implemented/feature/2026-12-17-gateway-storage.md)沿用 `run/codex` 只读挂载。运维脚本最多保存 8 个日期的时间戳和容量数值。后端不读取账本正文或连接网关机器采集磁盘信息。采样既不改变上传保护，也不清理任一服务的文件。

- PostgreSQL 数据：Docker 卷 `pgdata`。
- 上传文件：`DATA_ROOT`（生产环境挂载数据盘）。
- 配置：环境变量（`.env`，不入库）。
- 备份：`scripts/backup.sh` 把 `pg_dump` 的导出和上传文件写进同一个 restic 快照（restic 跑在 Compose 的 `restic` 服务里，profile `ops`），每天一份留 30 天、每月一份留 12 个月；`scripts/restore.sh` 恢复。
- 推送 `vX.Y.Z` 标签后，GitHub Actions 检查同一提交并发布独立的文档预览、后端与前端镜像。预览使用 `backend:preview-vX.Y.Z`。运维从「系统管理 → 版本」请求更新，由宿主机上的助手运行 `scripts/update.sh`。脚本先拉取镜像，停站备份后切换 `.env` 的 `APP_VERSION`，检查站点和三项服务的运行版本。失败后仅在迁移记录未变时自动退回，有变化或无法核对时停站保留数据。见[发版与备份](../.agents/notes/implemented/process/2026-11-18-release-update-backup.md)及[网页更新](../.agents/notes/implemented/process/2026-11-21-one-click-update.md)。
- [Windows 配置助手](../.agents/notes/implemented/process/2026-12-18-windows-assistant-release.md)由 Windows 构建机从同一标签编译和测试，跟随后端镜像更新。下载接口读取镜像里的只读程序，运维状态仍从 `run/codex` 挂载目录读取。

## [网页对话](../.agents/notes/implemented/feature/2026-12-16-phase-ai-chat.md)

浏览器使用原有 Session 和 CSRF，Django 通过配置的 Responses 服务发送问题及有限的上下文，用 NDJSON 流式返回文字和来源。密钥只在服务端。

生产 Compose 为 Word 和 PDF [内置文档转换](../.agents/notes/implemented/process/2026-12-18-preview-image.md)。`ai-preview` 和后端通过独立内部网络通信。转换容器无模型凭证、共享文件卷、外网或公开端口。后端一次只提交一份转换任务，保存原件、提取文字和预览，其他请求无需等待转换服务。

同一个容器还为[周报](../.agents/notes/implemented/feature/2026-12-24-weekly-report-package.md)读 7z 和 rar 的目录、取出 PPT 并转成图片。`process_packages` 是后端容器里第三个受监管的后台命令，一次转一份，并在每天第一次运行时删除满 15 天的压缩包。压缩包存在 `/data/packages`，不在备份的 `/data/files` 里。

[模型核验](../.agents/notes/implemented/feature/2026-12-23-model-check.md)用 `modeltrace` 运行从 GitHub 自动更新的 ModelTrace。它和后端通过独立内部网络通信，没有外网、凭证和数据。`modeltrace-fetch` 只负责下载，不执行下载内容。

## 前端

Vue 3 + TypeScript + Vite + Element Plus + Pinia + Vue Router。
- `src/api/client.ts`：唯一的请求入口，处理 CSRF 与统一错误（`ApiError`）。
- `src/api/types.ts`：与 `api-contract.md` 一一对应的类型。
- `src/stores/auth.ts`：登录状态；路由守卫负责未登录跳转登录页、未改初始密码跳转改密页。
- 菜单按开发手册 §5，只显示已上线的模块；`meta.supervisor`、`meta.manager`、`meta.finance`（管理员或终审人）只控制界面显示，权限以后端为准。
- 模块目录 `src/modules/<模块>/`（所有业务页面）：`api.ts` 对外，`views/`、`components/` 属于模块内部，`index.ts` 导出路由。前端的依赖按页面承担的职责定，不套用后端分层表：任何模块都可以引用别的模块的 `api`（例如设备详情页列出这台设备的知识库文档），但不能引用别的模块的页面和组件；公共部分（`api/client.ts`、`api/types.ts`、`components/`、`composables/`、`utils/`、`stores/`、`layouts/` 和 `views/` 的外壳页）不能引用 `src/modules/`，只有 `router/index.ts` 引用各模块的 `index.ts`。由同一个脚本检查。

### 管理操作

[操作日志](../.agents/notes/implemented/feature/2026-12-17-management-audit.md)由 `core.AdminEvent` 保存操作时的身份、课题组和各入口明确选出的字段。业务模块在写入事务内记录，`system` 向运维提供只读筛选与分批展开。预算先随待确认状态写入，同步成功后再更新该条结果。冲突和失败在预算写入回滚后单独记录。与登录、邮件和科研记录各自的历史分开。

### 账号与安全

[安全邮箱和网页登录](../.agents/notes/implemented/feature/2026-12-21-account-security.md)由 `accounts` 管理。`email_verified_at` 记录验证时间。本人通过密码和已启用的身份验证器后，目标地址收取验证码。验证码与账号凭据、目标地址和当前会话绑定。换绑成功会通知原地址，撤销其他网页会话和原地址的找回码。个人资料与管理接口只读已有邮箱。

[二次验证](../.agents/notes/implemented/feature/2026-12-21-authenticator.md)按账号自愿开启。密码正确后保留 5 分钟的待验证会话，验证完成才建立登录状态。应用密钥用站点密钥加密，恢复码只保存摘要。账号行锁串行处理验证、消费和重置。管理员和运维经身份核实可以为受管账号关闭二次验证，此操作写入管理日志。

`WebDevice` 用 UUID 标识一条 Django 网页会话。仅展示未过期的登录，登记浏览器类别和操作系统，不保存原始 UA。退出设备时删除对应会话。新浏览器提醒使用按账号签名的 Cookie 去重，浏览器标记没有认证权限。网页会话、登录记录、本地 Codex 和网关授权各自独立。

### MCP 服务

[组内 skill](../.agents/notes/implemented/feature/2026-12-29-group-skills.md) 由组内管理员或运维在网页发布，存在 `Skill`、`SkillVersion`，通过两个普通工具和一个文件令牌送到成员的客户端。

[成员自己的 AI 客户端](../.agents/notes/implemented/feature/2026-12-24-agent-access.md)凭访问令牌调用 `POST /api/mcp`。每个工具在进程内以成员身份调用现有的 REST 视图，不直接查业务表，所以角色、数据范围、功能开关、事务、通知和修改历史只有视图里的一套。新增工具写在 `agent_access/tools/`，用 `pick()` 列出要返回的字段：返回的内容会发给成员所用的模型公司。导师的工具不返回学生周报和科研记录里写的内容。

令牌由[浏览器授权](../.agents/notes/implemented/feature/2026-12-24-agent-oauth.md)取得，`agent_access/oauth.py` 是只给本机客户端用的授权服务。数据库里没有令牌：令牌是签名的，里面写着那次授权（`AgentKey`）的随机编号。授权绑定当时的账号状态和课题组，每次请求都重新核对，改密码、改邮箱、开关二次验证、停用或换组时删除。文件不进入工具的回答：工具返回一条 curl 命令，带限时的签名令牌，由客户端在成员的电脑上运行。

### 登录记录

最小化的登录审计记录由 `accounts` 持有，`system` 只向运维提供 180 天窗口。采集开启时，账号本人也能在安全页查看窗口内最近 20 条自己的登录结果。失败表单里的原样标识、密码和 UA 不入库。应用限流仅保留全站发生分钟，不记录每次请求。按受信任反向代理配置解析来源 IP。

全站搜索由 `workbench/search.py` 汇总，沿用各模块数据范围，匹配和返回字段使用显式白名单。新增模块时按需接入并补权限对照测试，不自动搜索序列化器字段。
