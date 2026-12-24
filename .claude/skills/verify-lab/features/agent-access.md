# AI 接入：成员自己的 Codex 或 Claude Code 使用 Phase

成员在「账号与安全」复制提示词，粘给自己电脑上的客户端，由它运行脚本完成接入。之后客户端以本人身份查询和操作。规则见[笔记](../../../../.agents/notes/implemented/feature/2026-12-24-agent-access.md)。

## Sub-features

- `agent-switch`：运维在「功能管理」打开「AI 接入」前，成员的「账号与安全」没有这一块。关闭后，已接入的客户端立即收到 401，页面上的这一块消失。运维自己的账号始终没有。
- `agent-connect`：点 button「接入 AI 工具」，填当前密码，点「下一步」，弹窗换成提示词和「等待接入」。点「复制提示词」。密码填错时字段下写「当前密码不正确」。开了二次验证的还要填动态码。
- `agent-script`：在终端里运行提示词中的一条命令，末尾的 `client` 换成 `codex` 或 `claude`，输出「已接入：<姓名>」，不出现密钥。几秒后弹窗自己关上，提示「<客户端>（<电脑名>）已接入」，列表多一行。同一条命令再运行一次，提示接入码已用过。
- `agent-again`：同一台电脑的同一个客户端再接入一次，列表仍是一行。`config.toml` 里原有的设置和别的 MCP 服务不变，只有一段 `[mcp_servers.phase]`。
- `agent-disconnect`：点「断开」，确认后这一行消失，原密钥收到 401。改密码、改邮箱、开关二次验证、停用、换组后，列表清空。
- `agent-tools`：客户端列出的工具跟着功能开关和角色变。关掉「周报」，带 weekly 的工具都没有了。学生没有 `group_weekly_reports`，导师没有 `my_weekly_reports`。
- `agent-download`：`adv` 让客户端下载一周的周报，运行工具返回的命令，每个压缩包一行 `200 <大小>`，存进以周六日期命名的子文件夹。文件名是学生交上来的原名，没写姓名的前面加上，内容逐字节一致，周报仍是未看。
- `agent-hand-in`：`s_a` 用工具返回的命令交压缩包，输出「已提交」。同一条命令再运行一次被拒绝。这一周已经交过时，工具先要求确认替换。
- `agent-scope`：`adv` 的工具里没有学生周报和科研记录的正文、文件名和评语。`mgr`（学生 + 管理员）没有全组周报的工具。

## How to get to it (user POV)

左下角姓名 → 「账号与安全」→「AI 接入」，地址 `/security`。

## Driving it

前提：隔离实例，后端 `DJANGO_DEBUG=1`（否则只收 HTTPS），`DJANGO_CSRF_TRUSTED_ORIGINS` 含页面地址，运维已打开「AI 接入」和「周报」。

1. 只用一次性的配置文件夹：Codex 设 `CODEX_HOME`，Claude Code 设 `CLAUDE_CONFIG_DIR`，都指向新建的空文件夹。不碰本机真实的配置。
2. 按 `agent-connect` 复制提示词，从剪贴板取出命令，用 PowerShell 和 Git Bash 各跑一遍。中间有代理时设 `NO_PROXY=127.0.0.1`。
3. 不用模型也能核对工具：带上密钥向 `/api/mcp/` 发 `tools/list` 和 `tools/call`。
4. 在 1440、390 和 320 宽检查列表和弹窗，提示词在手机上整段可见，没有横向滚动。
5. 截图遮住接入码，不记录密钥。

## Gotchas

- 要当前密码的接口按账号限速，连续试错后等一分钟。
- 新密钥 10 分钟内没连上就失效，不会出现在列表里。
- 不要用 `codex mcp get` 或 `claude mcp get` 检查，会把密钥打印出来。
