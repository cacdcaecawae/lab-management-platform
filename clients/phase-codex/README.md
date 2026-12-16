# Phase 的 Windows 配置助手

需要已安装、支持自定义模型提供商和命令认证的 Windows Codex。**确认前请检查代理运行环境。** 助手的认证命令使用 Windows 路径，只支持 Windows 原生代理。若代理在 WSL 中运行，请先取消，按[官方 Windows 说明](https://learn.chatgpt.com/docs/app/windows)切换到原生环境，或在 WSL 中手动配置。助手只为当前用户添加 Phase，不替换个人登录，不修改全局环境变量，不关闭桌面程序，不启动后台服务。网站需要同时提供本地 Codex 的配置包和激活接口。

## 成员使用

1. 登录 Phase，进入「本地 Codex」，确认导师已开通额度。选择「配置 Windows」。请在自己的电脑解压全部文件，核对来源和程序签名。安装包包含个人一次性激活码，不要转发。
2. 先完成正在运行的 Phase 任务，避免换密钥时中断。个人提供商的对话可以继续。下载后 5 分钟内运行 `PhaseCodex.exe`。核对显示的 HTTPS 站点与刚登录的站点完全一致，再选「确认配置」。关掉窗口而不确认不会消耗激活码。成功激活会使这个组此前发给你的本地密钥失效，其他设备也需更新，月用量保留。
3. 当前任务可以继续。空闲时完全退出 Codex 再打开，在「设置 → 模型提供商」中切换到 Phase。新建对话并选助手提示的模型。使用个人订阅时切回原提供商。Codex CLI 0.134.0 及以上可直接运行 `codex --profile phase`，见[官方命名配置说明](https://learn.chatgpt.com/docs/config-file/config-advanced)。
4. 不支持切换的版本、使用相对路径或其他自定义 `CODEX_HOME` 或已有同名配置时，先查看网页的手动配置说明。保留原来的设置，不要把两种认证同时写入一个提供商。选不到模型时请让管理员核实版本与授权清单。

## 运维与构建

- 在带 .NET Framework 4.8 的 Windows 上运行 `clients\phase-codex\build.ps1`。脚本调用系统编译器并运行隔离目录测试，输出在 `backend/var/codex-build/`。构建和测试不连接 Phase。首次构建会下载 [Tomlyn 0.20.0](https://www.nuget.org/packages/Tomlyn/0.20.0) 与其许可，校验 SHA-256 后嵌入程序。离线构建可以预先把两份相同文件放入输出目录的 `deps/`，程序的「开源许可」可查看许可条款。
- 检查来源、签名并验证最终的 `PhaseCodex.exe`。只将这一个文件放到部署目录的 `run/codex/`。助手不会自行更新。测试程序、预置密钥、激活码和站点配置都不随二进制分发。
- 站点按当前成员生成 ZIP，包含助手和 `setup.json`。配置只包含站点根地址、一次性激活码及过期时间。助手只向原站的 `POST /api/codex/activate/` 提交 Bearer 激活码，不跟随重定向。先用测试数据检查当前 Windows 用户的 DPAPI 加解密，收到 201 后再用它保护个人密钥。能以同一 Windows 身份运行的程序仍可能访问它。
- 使用 [Codex 官方网关配置](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway) 的提供商认证命令。网关按完整的供应商和模型名限制调用，客户端使用斜杠后的内置模型名。只配置实际可用、客户端列出且网关能按原名正确路由的模型。自定义别名需要另备官方格式的模型目录，当前助手不提供目录。
- 若本机 `%ProgramData%\OpenAI\Codex\requirements.toml` 要求其他提供商，助手在激活前停止。组织通过云端下发的限制需另向管理员确认。首次使用前请核对当前提供商确实为 Phase。
- 程序只读检查 `%ProgramData%\OpenAI\Codex\config.toml` 和用户命名配置 `~/.codex/*.config.toml` 中的同名提供商，再用 UTF-8 读取默认的 `%USERPROFILE%\.codex\config.toml`，追加带标记的提供商。另写 `phase.config.toml`。若有 `profile = "phase"` 或 `[profiles.phase]`，参照上面的官方说明迁移旧配置。检测到同名配置、手改的配置段、文件冲突或站点变化时停止。先在目标目录写好程序和合并后的配置，再激活并保存返回的模型和密钥。网络中断或激活成功后写盘失败，应到网站核对密钥状态，必要时撤销后重新下载。激活和本地写盘无法组成同一个事务。

使用 Windows EFS 加密的文件请保留加密并手动配置。助手检测到加密属性后会在创建临时副本和激活前停止。

### 配置包与激活接口

`setup.json` 和成功响应都是不超过 4096 字节的 UTF-8 JSON 对象。

| 文件或响应 | 字段 | 要求 |
|---|---|---|
| setup.json | site | HTTPS 站点根地址，含末尾斜杠，可带端口。主机名使用 ASCII，不含用户信息、路径、查询参数或片段 |
| setup.json | ticket | 43 位无填充 Base64url 字符串，一次有效 |
| setup.json | expires | 带时区的 ISO 8601 过期时间 |
| POST /api/codex/activate/ 的 201 响应 | key | 32 至 192 位可打印 ASCII 字符，不含空格 |
| 同上 | model | `provider/model`，两段均非空，仅含字母、数字、下划线、点或短横线 |

失败时不跟随跳转。403 表示激活码不可用或授权暂停，429 提示稍后重试。其他失败需回站点核对本人的授权状态。

## 分发前复测

1. 在临时 Windows 用户或虚拟机运行 `clients\phase-codex\build.ps1`。核对 `codex --version`。只使用测试账号、临时证书和模拟模型。确认没有继承日常的 `CODEX_HOME` 或个人登录。
2. 在隔离版 #103 站点挂载刚编译的程序，给测试成员小额配额。下载、核对站点、取消，确认旧密钥仍可使用。重新运行并确认，用同一份激活包第二次尝试应被拒绝。
3. 运行 `codex --profile phase`，查看私网 Magpie 收到请求并由模拟上游响应。在桌面版自带的 `codex app-server --listen stdio://` 上列出并切换提供商，选择已授权模型发一轮，再切回原提供商。检查个人登录和其他配置。加入一个测试 MCP 配置后重新领取，比较 `config.toml` 字节。
4. 另用仅支持 TLS 1.3 的临时站点，使用测试机信任的测试证书。让激活接口发出响应头后每秒仅发送一个字节，检查约 30 秒后超时。模拟回包丢失时，在 Phase 确认密钥状态再重新领取。不要关闭证书校验。

## 停用与移除

如果助手报告保存冲突，先暂停继续修改，检查配置或助手文件旁的 `.recovery`、`.recovery.second`。若有其他程序占用，助手创建的同目录临时文件也可能保留。它们和恢复副本都可能包含原有设置。仅由本人在本机比对确认，勿上传到工单或代码仓库。

先在 Phase 撤销个人密钥，再将 Codex 切回原提供商并完全退出。备份 `config.toml`，只移除 `[model_providers.phase]` 和 `[model_providers.phase.auth]` 两张表，每张表到下一个表头前为止。保留其他表，包括后来加的 `[mcp_servers.…]`。旧版的 `# Phase Codex begin` 和 `# Phase Codex end` 两行注释也可以移除，勿按这两个标记整段删除。

核对并移除助手创建的 `phase.config.toml` 和 `%LOCALAPPDATA%\Phase\Codex\` 下的 `phase.key`、`PhaseCodex.exe`。不要删除整个 `.codex` 或个人登录文件。
