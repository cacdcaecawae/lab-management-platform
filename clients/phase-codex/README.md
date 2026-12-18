# Phase 的 Windows 配置助手

需要带 Codex、支持自定义模型提供商的 ChatGPT 桌面版。适用于 [Windows 原生代理](https://learn.chatgpt.com/docs/app/windows)。使用 WSL 或自定义 `CODEX_HOME` 时，请在对应环境按网页说明手动配置。

## 成员使用

1. 登录 Phase，打开「本地 Codex」。领取个人密钥，下载 `PhaseCodex.exe`，核对来源和签名。保留这份程序，换钥时可以再用。
2. 双击助手，从网页复制接口地址和个人密钥。确认站点后点「保存」。助手把密钥存入当前用户的环境变量 `PHASE_CODEX_KEY`。登录该 Windows 账号的程序可以读取它，请只在本人可信的电脑使用。
3. 新密钥在重启客户端后生效。先完成任务，再选「重启 ChatGPT」。选「稍后」可继续当前工作。如果应用仍在托盘，请从托盘正常退出后重新打开。
4. 在「设置 → 模型提供商」切换到 Phase，新建对话，选择客户端提供的模型。用个人订阅时切回 OpenAI。操作方法见[官方网关说明](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway?gateway-auth=api-key)。
5. 在网站刷新密钥后，旧密钥在所有设备上失效。在各台使用 Phase 的 Windows 电脑重新双击同一个助手，核对显示的接口地址，粘贴新密钥并保存。请勿把密钥发给他人或写进命令行。

## 运维与构建

- 在带 .NET Framework 4.8 的 Windows 上运行 `clients\phase-codex\build.ps1`。脚本调用系统编译器并运行隔离目录测试，输出在 `backend/var/codex-build/`。构建和测试不连接 Phase。首次构建会下载 [Tomlyn 0.20.0](https://www.nuget.org/packages/Tomlyn/0.20.0) 与其许可，校验 SHA-256 后嵌入程序。离线构建可以预先把两份相同文件放入输出目录的 `deps/`，程序的「开源许可」可查看许可条款。
- 检查来源、签名并验证最终的 `PhaseCodex.exe`。只将这一个文件放到部署目录的 `run/codex/`。助手不会自行更新。测试程序、预置密钥、激活码和站点配置都不随二进制分发。
- 程序检查系统配置、用户命名配置和 `%USERPROFILE%\.codex\config.toml`。只向原文件追加 `[model_providers.phase]`，通过 `env_key` 引用变量。原有默认模型、当前提供商、个人登录和其他配置保留。再次保存同一地址时只更新变量。遇到同名冲突、组织策略限制、不可写文件或 EFS 加密文件，请核对后手动配置。
- 重启时助手按当前 Windows 用户的应用包定位 ChatGPT。若应用未能正常退出，助手停止重启并提示手动操作。

## 分发前复测

1. 在临时 Windows 用户或虚拟机运行构建，使用测试账号、临时证书和模拟模型。确认没有继承日常的 `CODEX_HOME` 或个人登录。
2. 在隔离站下载程序。确认取消时未写入。首次保存后核对用户变量、配置和备份。添加一个测试 MCP 配置再换钥，比较 `config.toml` 字节。
3. 分别选择稍后和立即重启。用测试客户端切换提供商，再切回个人提供商。另开终端，运行 `codex -c 'model_provider="phase"'`，确认模拟端收到请求。检查个人登录与其他配置仍可用。

## 停用与移除

先在 Phase 撤销个人密钥，将 ChatGPT 切回原提供商并完全退出。在 Windows 的「编辑账户的环境变量」删除当前用户的 `PHASE_CODEX_KEY`。备份 `config.toml`，仅移除 `[model_providers.phase]` 到下一个表头之前的内容。保留其他表和个人登录文件。

首次改写已有配置时，助手会在同一目录保留 `config.toml.*.phase.bak`。若保存时出现冲突，核对当前文件、备份和可能出现的 `.recovery`、`.second` 文件。它们可能包含原配置中的私密内容，请在本机比对。
