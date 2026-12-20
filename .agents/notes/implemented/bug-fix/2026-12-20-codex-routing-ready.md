# Agent Note: 本机账号初始化完成时保持远程对话

Status: implemented

## Problem

在已登录的电脑启用[桌面版 Fast](../../implemented/feature/2026-12-20-codex-desktop-fast.md) 后，本机 Codex 可能在每次连接后通知同一账号的工作区已就绪。助手把它当作换账号，断开刚建立的订阅。网页重新读取对话会再次触发相同通知。

## Decision

- 按 [App Server 协议](https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/schema/typescript/v2/AccountUpdatedNotification.ts)，只对 `account/updated` 的 `workspaceRoutingReady` 保留订阅和任务。其他原因、缺少原因和未知值仍按[账号变化](../../implemented/bug-fix/2026-12-19-codex-provider-reconnect.md)处理，立即清除原列表、标题和消息并作废旧操作。设备保持在线。
- 第一次换号立即重连，同一窗口同一电脑连续换号时，自动重连至少间隔四秒。即使期间收到了列表，也不能反复立即重连。[设备列表刷新](../../implemented/bug-fix/2026-12-20-codex-remote-keep-on-return.md)不能跳过等待。离开五分钟后回来仍立即连接。普通[连接失败](../../implemented/bug-fix/2026-12-19-codex-local-retry.md)仍单独计数。

## Alternatives considered

登录方式和套餐都相同的两个人仍可能是不同账号。忽略全部更新、按套餐推断身份或忽略连接后的第一条通知都会让旧账号的操作有机会继续执行。只延迟重试也不能让用户读到对话。

## Consequences

修复判断需要更新助手。网站单独更新可降低旧助手反复重连的频率。无需修改密钥、Fast 设置或设备授权。

## Verification

用 Windows 桌面版自带的 Codex 生成协议，检查 `AccountUpdateReason`。测试覆盖读取列表和已选任务时的就绪通知、未知原因、连续换号、等待中刷新设备、草稿和旧操作。隔离站点上的两个浏览器窗口连到同一个真实 App Server，回放三次就绪通知只建立一次本机订阅。再回放原因缺失或未知的通知，核对旧内容立即清除、重连间隔、草稿和 Fast 状态。在 v0.5.5 的网页和后端上回放同一通知，旧助手每次都让两个窗口重新领票。从新助手程序读取连接脚本后，四次通知未触发重连。使用模拟模型，未登录真实 ChatGPT 账号。
