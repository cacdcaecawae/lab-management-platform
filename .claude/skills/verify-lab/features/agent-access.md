# MCP 服务：成员自己的 AI 客户端使用 Phase

成员在「账号与安全」复制一段提示词给自己的 AI 工具，或复制命令自己运行，浏览器打开授权页后点「授权」。之后客户端以本人身份查询和操作。规则见笔记：[工具](../../../../.agents/notes/implemented/feature/2026-12-24-agent-access.md)、[授权](../../../../.agents/notes/implemented/feature/2026-12-24-agent-oauth.md)。

## Sub-features

- `agent-switch`：运维在「功能管理」打开「MCP 服务」前，成员的「账号与安全」没有这一块。关闭后，已接入的客户端立即收到 401，页面上的这一块消失，授权页写「「MCP 服务」没有开放」。重新打开后，关闭期间用过的客户端要重新登录，没用过的照常能用。运维自己的账号始终没有。
- `agent-connect`：点 button「接入」，弹窗先显示「让 AI 配置」，是一段带本站地址的提示词，适合 Cursor、VS Code 等任何客户端。再切换 Codex、Claude Code、ChatGPT 桌面端，命令或地址跟着变，「复制」复制的是原文。不问密码。Claude Code 有三条，各有「复制」：先添加，再登录；添加时提示 phase 已存在，原来的不要了就运行第三条移除，再从头来，还要用就换个名字。本机留着 v0.7.0 写的配置或别的网址时会遇到。照提示词做时，AI 按地址认已有配置：本站的直接用，别的站点占用了 phase 就保留它，改用 phase-lab。
- `agent-authorize`：运行命令，浏览器打开 `/authorize`，标题「授权 <客户端>」，卡片里写「<客户端> 想访问你的 Phase 账号 <姓名>」，一项权限两行，只列开放了的功能，按钮下面是要跳转到的地址，最下面是不能做的和内容会发给谁。点「授权 <客户端>」，浏览器显示客户端自己的完成页，终端写登录成功。Cursor 用 `cursor://` 地址时网页留在原处，只写「已授权 Cursor」「请回到 Cursor」，没有按钮。回到「账号与安全」，弹窗自己关上，提示「<客户端> 已接入」，列表多一行。点「取消」则客户端报告被拒绝，列表不变。
- `agent-authorize-login`：没登录时先出现登录弹窗，登录后回到授权页，参数不变。没改初始密码的先改密码，再回到授权页。
- `agent-authorize-wrong`：地址里的 `client_id`、`redirect_uri` 改掉几个字符，只写「请在客户端重新登录」，没有按钮，也不跳走。
- `agent-renew`：访问令牌 1 小时后，客户端自己续期，成员看不到变化。
- `agent-disconnect`：点「断开」，确认后这一行消失，客户端收到 401。改密码、改邮箱、开关二次验证、停用、换组后，列表清空。在 Claude Code 里 `claude mcp logout phase`，列表也少一行。Codex 的 `logout` 不通知站点，这一行还在。
- `agent-tools`：客户端列出的工具跟着功能开关和角色变。关掉「周报」，带 weekly 的工具都没有了。学生没有 `group_weekly_reports`，导师没有 `my_weekly_reports`。
- `agent-download`：`adv` 让客户端下载一周的周报，运行工具返回的命令，每个压缩包一行 `200 <大小>`，存进以周六日期命名的子文件夹。文件名是学生交上来的原名，没写姓名的前面加上，内容逐字节一致，周报仍是未看。
- `agent-hand-in`：`s_a` 用工具返回的命令交压缩包，输出「已提交」。同一条命令再运行一次被拒绝。这一周已经交过时，工具先要求确认替换。
- `agent-scope`：`adv` 的工具里没有学生周报和科研记录的正文、文件名和评语。`mgr`（学生 + 管理员）没有全组周报的工具。

- `agent-skills`：`mgr` 在「组内 skill」点「发布」，弹窗先只有上传区。选一个含 `SKILL.md` 的 zip 或文件夹，名称、介绍和说明书填好了才出现，其他文件列在下面。点「没有现成的，直接写」出现空表单。文件里有 `C:\Users\` 这类路径时黄条列出文件名。同名再发布，错误显示在名称下面。
- `agent-skill-versions`：点开后「更新」，只改说明书，其他文件还在，版本多一条。点旧版的「恢复」，它成为新的一版。`s_a` 和 `adv` 看得到，没有发布、更新、恢复和删除。`x_mgr` 看不到。
- `agent-skills-ops`：`ops` 在「系统管理 → 组内 skill」选课题组，发布、更新、恢复、删除，弹窗标题带组名，发布人显示「运维」。换一个组，列表跟着换。「操作日志」里每次发布和删除各一条，写着课题组、名称和版本。
- `agent-skill-read`：客户端的 `initialize` 介绍里有名单。`read_group_skill` 返回说明书，长的分段。运行返回的命令，文件存进 `~/.phase-skills/<名称>-<编号>`，和原件逐字节一致。删掉再用同名发布一份改过的，重新读，文件夹是新的，脚本是改过的。

## How to get to it (user POV)

左下角姓名 → 「账号与安全」→「MCP 服务」，地址 `/security`。授权页由客户端打开。

## Driving it

前提：隔离实例，后端 `DJANGO_DEBUG=1`（否则只收 HTTPS），`DJANGO_CSRF_TRUSTED_ORIGINS` 含页面地址，`SITE_URL` 就是页面地址（客户端会核对，Vite 转发时换了主机名），运维已打开「MCP 服务」和「周报」。

1. 只用一次性的配置文件夹：Codex 设 `CODEX_HOME`，并在 `config.toml` 写 `mcp_oauth_credentials_store = "file"`，否则凭据会进系统的凭据管理器。Claude Code 设 `CLAUDE_CONFIG_DIR`。不碰本机真实的配置。
2. 不想弹出自己的浏览器时，用 `codex mcp login phase --no-browser` 取得网址，在驱动的 Chrome 里打开。Claude Code 的 `--no-browser` 要真正的交互终端。中间有代理时设 `NO_PROXY=127.0.0.1`。
3. 不用模型也能核对工具：带上访问令牌向 `/api/mcp` 发 `tools/list` 和 `tools/call`，或用 `claude mcp list` 看是否 Connected。
4. 在 1440、390 和 320 宽检查列表、弹窗和授权页，没有横向滚动。
5. 不记录令牌，截图里的网址遮住 `code`。

## Gotchas

- Cursor 3.15 先在 `localhost:8787` 等结果，只听 IPv6。本机代理软件（TUN 模式）拦了 IPv6 时，浏览器显示 localhost 拒绝连接，和站点无关。占住 8787 再启动 Cursor，它会改用 `cursor://`。
- VS Code 的远程窗口只用 `vscode.dev` 的地址，本站不接受。
- 授权按账号限速，一分钟 12 次。
- 授权码 60 秒内有效，用一次。换令牌失败后要从客户端重新登录。
- `/.well-known/oauth-*` 要由前端服务器转给后端（Vite 和 Nginx 都已配置），返回首页的话客户端会报找不到授权服务器。
