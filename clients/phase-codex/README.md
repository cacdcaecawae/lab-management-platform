# Phase 的 Windows 配置助手

需要带 Codex、支持自定义模型提供商的 ChatGPT 桌面版。适用于 [Windows 原生代理](https://learn.chatgpt.com/docs/app/windows)。使用 WSL 或自定义 `CODEX_HOME` 时，请在对应环境按网页说明手动配置。

## 成员使用

1. 登录 Phase，打开「本地 Codex」。领取个人密钥，下载 Windows 配置助手。程序目前未做 Windows 代码签名。在下载目录用 PowerShell 执行 `Get-FileHash .\PhaseCodex.exe -Algorithm SHA256`，与站点对应版本的 [GitHub 发布说明](https://github.com/cacdcaecawae/lab-management-platform/releases)核对。结果不一致时请勿运行。
2. 双击蓝色双环图标的「Phase 配置助手」，在「本地 Codex」粘贴接口地址和个人密钥。输入地址后，可以点「前往网页领取」回到该站点。点击眼睛仅显示刚输入的密钥，切换到远程页面或其他窗口会恢复遮盖。核对地址后点「保存配置」。助手把密钥存入当前用户的环境变量 `PHASE_CODEX_KEY`。登录该 Windows 账号的程序可以读取它，请只在本人可信的电脑使用。
3. 保存后点「设置远程连接」进入第二步，只在本机使用就点「完成」。先完成当前任务、保存工作，再选「重启 ChatGPT」。打开远程时，按钮为「重启并连接」。助手先请应用正常关闭，等待 15 秒后会结束仍在运行的进程，再重新打开。选「稍后重启」可以继续当前工作。
4. 重启后新建的对话使用 Phase。之前的对话仍用创建时的提供商。用个人订阅时在「设置 → 模型提供商」切回 OpenAI。操作方法见[官方网关说明](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway?gateway-auth=api-key)。
5. 在网站刷新密钥后，旧密钥在所有设备上失效。在各台使用 Phase 的 Windows 电脑重新双击同一个助手，核对锁定的接口地址，粘贴新密钥并点「更新密钥」。请勿把密钥发给他人或写进命令行。

## 远程连接

远程默认关闭。请用本人独享的 Windows 账户，以普通权限运行助手。只在本机使用时可以一直关闭。远程授权和模型提供商相互独立。使用个人提供商时，费用归个人提供商。

1. 保存本地配置后点「设置远程连接」，或双击助手后进入「远程连接」。核对自己的 Phase 站点，打开「允许远程连接」。每台电脑分别授权。使用旧版按目录授权的成员需要下载新版助手，重新确认授权范围。
2. 浏览器打开 Phase 时，登录本人账号并按提示授权。回到电脑核对账号和设备名。授权范围包括当前用户在本机的全部 Codex 对话，也包括个人订阅的历史。本人账号可以查看历史、接续任务、发送新任务、批准命令和文件修改。已有任务沿用本机权限，可能直接修改文件、运行命令或读取其他目录。审批只出现在 Codex 提出请求时。命令可能在沙箱外运行，请逐项核对。
3. 要从手机接着操作 ChatGPT 里的对话，先保存工作。在设置末尾选「重启并连接」，或在「远程连接」里点「连接桌面版」并确认。只在你同意后，助手才会启动或重启 ChatGPT。
4. 核对「站点在线」和「ChatGPT 已连接」。前者表示手机能找到这台电脑，后者表示手机和桌面能继续同一条 Codex 对话。在手机登录同一账号，打开「我的设备」，点开这台电脑。保持电脑开机联网，关闭助手窗口可收起到托盘。
5. 登录 Windows 时自动连接需绑定后单独开启。自动连接不会重启 ChatGPT。若从原图标启动、重新开启远程或换密钥后提示未连接，双击托盘图标，再点「连接桌面版」。
6. 右键托盘图标选「退出助手」断开当前连接并保留自动连接设置，选「关闭远程」同时取消自动连接。已连接的桌面仍可继续工作。没有桌面连接时，断开可能中断远程任务。换用另一 Phase 账号前，请在原账号的「我的设备」撤销授权。

## 运维与构建

- 正式版在 GitHub Actions 上从同一标签构建、测试并打包。升级站点就能更新可下载的助手。个人电脑上的副本不会自行更新，换密钥可以继续使用原文件。站点只分发镜像内的 `/app/PhaseCodex.exe`，忽略 `run/codex/` 中的旧程序。程序不含站点地址、预置密钥或激活码。
- 在带 .NET Framework 4.8 的 Windows 上运行 `clients\phase-codex\build.ps1`。脚本调用系统编译器并运行隔离目录测试，输出在 `backend/var/codex-build/`。WPF 界面和多尺寸图标一并编入程序，[矢量原图](../../frontend/src/assets/phase-codex.svg)供维护使用。构建和测试不连接 Phase。首次构建会下载 [Tomlyn 0.20.0](https://www.nuget.org/packages/Tomlyn/0.20.0) 与其许可，校验 SHA-256 后嵌入程序。离线构建可以预先把两份相同文件放入输出目录的 `deps/`，点「关于助手」可查看许可条款。
- 本地调试 Django 时，可将构建出的程序复制到 `backend/PhaseCodex.exe`。默认的本机 Compose 构建不打包助手。要复测正式镜像，将程序放在仓库根目录的 `var/PhaseCodex.exe`，运行 `docker build --target release -f infra/backend.Dockerfile .`。空文件或超过 4 MiB 会使正式构建失败。
- 程序检查系统配置、用户命名配置和 `%USERPROFILE%\.codex\config.toml`。向原文件追加 `[model_providers.phase]`，通过 `env_key` 引用变量，并把根级 `model_provider` 设为 `phase`（有这一行就改写，没有就加在文件开头）。原有默认模型、个人登录和其他配置保留。再次保存同一地址时只更新变量，并在默认提供商被改回时重新设为 Phase。遇到同名冲突、组织策略限制、不可写文件或 EFS 加密文件，请核对后手动配置。
- 重启时助手按当前 Windows 用户的应用包定位 ChatGPT，先请求窗口正常关闭，15 秒后结束仍在运行的进程。仍结束不了或找不到应用时提示手动操作。

- 远程仅从当前用户注册的官方桌面包启动随包的 Node 和 Codex。需要含 Node.js 24 或更新版本的桌面包和已开放远程连接的站点。连接脚本随助手嵌入，临时脚本在进程结束后删除。工作目录和设备凭证通过管道传递。设备凭证使用 Windows DPAPI 按当前登录用户加密，保存在 `%LOCALAPPDATA%\Phase\Remote\device.dat`。启用自动连接时在当前用户的 `Run` 项写入 `PhaseCodexRemote`，仅含带引号的助手路径和 `--remote`。
- 远程列表按 ChatGPT 侧栏的项目分组：助手只读打开 `%USERPROFILE%\.codex\.codex-global-state.sqlite`（设了 `CODEX_HOME` 时用该目录），只取项目名称和目录，读不到时沿用上次结果。网页的置顶只存对话编号，保存在 `%LOCALAPPDATA%\Phase\Remote\pins.json`。归档和删除使用 Codex 自带的功能，运行中的对话不处理。
- 助手在站点确认授权后启动一个带鉴权的本机 App Server。只有经确认启动的桌面进程会收到临时 `CODEX_APP_SERVER_WS_URL`。这个启动方式依赖桌面版本，见[共享服务决策](../../.agents/notes/implemented/bug-fix/2026-12-19-codex-shared-desktop.md)。两条本机连接都仅监听回环地址，不能通过反向代理对外开放。

## 分发前复测

1. 在临时 Windows 用户或虚拟机运行构建，使用测试账号、临时证书和模拟模型。确认没有继承日常的 `CODEX_HOME` 或个人登录。
2. 在隔离站下载程序。确认取消时未写入。首次保存后核对用户变量、配置和备份。添加一个测试 MCP 配置再换钥，比较 `config.toml` 字节。
3. 分别选择稍后和立即重启。用测试客户端切换提供商，再切回个人提供商。另开终端，运行 `codex -c 'model_provider="phase"'`，确认模拟端收到请求。检查个人登录与其他配置仍可用。
4. 使用测试站、临时工作目录和无个人登录的客户端核对首次授权、取消、旧授权失效、跨目录查看历史、设备撤销和重连。确认自动连接默认关闭。关闭远程后应保留本地配置。
5. 按[远程验证清单](../../.claude/skills/verify-lab/features/codex-handoff.md)测试两端轮流续聊，核对桌面重载、离线、更新密钥、退出、撤销和独占对话。

## 停用与移除

使用过远程时，先在助手关闭远程连接，登录 Phase 移除对应设备，退出助手。可移除上述本机设备文件。若先前选过自动连接并移动过助手，请核对 Windows 的启动应用。

先在 Phase 撤销个人密钥，将 ChatGPT 切回原提供商并完全退出。在 Windows 的「编辑账户的环境变量」删除当前用户的 `PHASE_CODEX_KEY`。备份 `config.toml`，仅移除 `[model_providers.phase]` 到下一个表头之前的内容。保留其他表和个人登录文件。

首次改写已有配置时，助手会在同一目录保留 `config.toml.*.phase.bak`。若保存时出现冲突，核对当前文件、备份和可能出现的 `.recovery`、`.second` 文件。它们可能包含原配置中的私密内容，请在本机比对。
