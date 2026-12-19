# Agent Note: Windows 助手重复配置 Phase 提供商

Status: implemented

## Problem

[一次性配置包](../../implemented/feature/2026-12-16-codex-windows.md)将短期授权和程序一起发放，换密钥还得再次下载。学生需要保留个人登录和默认模型，按需要切换提供商。新版 Windows 助手只需在本机添加提供商和写入密钥。

## Decision

学生在 Phase 领取密钥，首次在助手内粘贴站点接口和密钥。助手将 `PHASE_CODEX_KEY` 写入当前 Windows 用户的环境变量。在原有 `config.toml` 中追加 `model_providers.phase`，用 `env_key` 引用变量。用内置 TOML 解析器核对已有配置和同名冲突，保留个人登录及其他设置。首次修改已有配置时保留备份。换钥时只更新变量，助手不领取密钥，也不指定模型。参见[官方网关说明](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway?gateway-auth=api-key)。

配置完成后，本人在[助手窗口](2026-12-19-windows-assistant-layout.md)决定是否立即重启。默认提供商和重启方式已由[设为默认并完成重启](2026-12-19-codex-helper-phase-default.md)取代：助手把 Phase 设为默认提供商，确认重启后先请应用正常关闭，仍在运行就结束进程再打开。远程入口另有独立授权。通用程序[随后端镜像发布](../process/2026-12-18-windows-assistant-release.md)。

## Alternatives considered

- 原程序能通过命令从 Windows 加密存储读取密钥，但必须安装常驻的凭证读取程序，换钥还要重新领包。
- 自动切换当前提供商可以省一步，却可能让用户的个人任务使用组内额度。当时只添加提供商，把切换交给用户；后来发现已有对话不随默认值切换，改为自动设为默认，见[设为默认并完成重启](2026-12-19-codex-helper-phase-default.md)。

## Consequences

在临时目录检查首次写入、更新密钥、备份、配置冲突、并发写、写入失败回滚、关闭窗口与重启确认分支。以测试替身执行环境变量更新和重启。用官方桌面包附带的 Codex CLI 0.178.0-alpha.5 加载助手在临时目录生成的配置。隔离 HTTPS 模拟服务收到一次带测试密钥的 Responses 请求，返回结果由 CLI 读出。未改真实用户环境变量，未操作已运行的桌面客户端，未签名或连接付费模型。

## Risks

用户环境变量可由该用户的进程读取。只在本人可信的 Windows 电脑使用。替换配置文件及更新变量分两步，断电时应核对配置和备份。找不到应用或无法结束其进程时，自动重启可能无法完成。
