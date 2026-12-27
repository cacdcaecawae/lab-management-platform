# Agent Note: Mac 成员下载 Phase 配置助手并接续本机对话

Status: implemented

## Problem

原来的「本地 Codex」只有 Windows 可以下载 PhaseCodex.exe。Mac 需要终端命令，换钥要重新运行，也无法把这台 Mac 授权给「我的设备」。两个平台的成员需要同一套配置和远程连接流程。

## Decision

- 提供可解压双击的通用 macOS 应用。沿用[Windows 助手流程](../../implemented/feature/2026-12-21-codex-helper-setup.md)、[按需更新](../../implemented/feature/2026-12-21-codex-setup-update.md)和 [Fast 选择](../../implemented/feature/2026-12-20-codex-desktop-fast.md)。首屏可打开网页领钥，也能只用远程。保留现有配置、个人登录及旧对话。只有成员主动确认才重启 ChatGPT。
- 兼容[原 Mac 配置](../../implemented/feature/2026-12-24-codex-images.md)中本人可读的提供商和密钥。用固定版本的 Swift TOMLDecoder 在修改前后解析，防止注释、多行字符串或重复表使文本替换写错位置。Swift 标准库没有对应的 TOML 解析器。仅在构建时获取依赖，用户无需安装编译器、Node 或 Python。
- 复用[设备授权](../../implemented/feature/2026-12-19-codex-history.md)、[共享本机服务](../../implemented/bug-fix/2026-12-19-codex-shared-desktop.md)和[按对话核对权限](../../implemented/feature/2026-12-20-codex-thread-permissions.md)。从 ChatGPT 应用包定位运行时。远程默认关闭，浏览器和本机分别确认。设备凭证存入当前用户钥匙串，站点和桌面状态分别展示。登录时自动连接需已绑定的成员主动开启，只使用原授权。
- 沿用[镜像分发](../../implemented/process/2026-12-18-windows-assistant-release.md)和成员访问限制。[网页](2026-12-19-codex-setup-page.md)按系统选择入口，Mac 压缩包与 Windows 程序分别检查，下载不领取密钥。解压后不能依靠文件名预填站点，下载页另提供只含 HTTPS 站点的应用链接。助手仅接受空白表单的地址建议，不能从链接保存、授权或执行动作。
- 正式分发使用 Developer ID 签名和 Apple 公证，未提供正式包时保留 Mac 原配置入口。独立的本地构建与测试不上传文件。

## 已有决策

[助手窗口](../../implemented/feature/2026-12-19-windows-assistant-layout.md)、[托盘](../../implemented/feature/2026-12-18-codex-windows-tray.md)、[默认提供商](../../implemented/feature/2026-12-19-codex-helper-phase-default.md)和[设备列表](../../implemented/feature/2026-12-18-my-devices.md)的交互适用于两端。原 Windows 配置和一次性激活包仅作历史参考。其余搜索命中涉及网页的对话、项目、流量和内容渲染，仍由现有网页及共享脚本负责。

## Alternatives considered

- 包装现有终端脚本可以快速完成首次配置，但缺少远程授权、后台连接和设备撤销，脚本还会结束匹配的进程。
- 为 Mac 另写一套远程协议可以完全使用 Swift，但对话权限、审批范围和失败重连容易出现两套规则。
- 将密钥写进用户级环境变量能复用 Windows 方案，但从程序坞启动的应用未必继承，且其他程序也会读到。

## Consequences

桌面包内的路径和共享服务入口随 ChatGPT 版本变化，必须区分站点在线与真实桌面接入。远程授权涉及本人全部可见对话，包含个人订阅和已有任务的权限。模型密钥和可能含旧密钥的备份需按私密文件保管。设备凭证与自动连接选择单独保存在钥匙串。发布需要 macOS 构建机，配置正式签名后任何签名或公证失败都会阻止发布。

## Verification

2026-12-27 在 Mac 临时副本中验证。Swift 调试和发布配置各通过 20 项。覆盖首次保存、换钥、Fast、配置更新、换行与编码、冲突、备份、授权和重启时机。共享连接脚本通过 76 项，跳过 3 项 Windows 专用测试。

通用包的两个架构、应用资源和临时签名通过校验。用包内脚本、模拟站点和模拟桌面服务验证 Swift 管道的授权、取消、绑定、恢复连接和撤销。离屏检查 7 种界面状态。独立检查了下载字节、系统切换、旧站点回退和只用远程的逻辑。

尚需在完整环境验证 Django 权限与下载、Vue 页面和浏览器流程。在隔离 Mac 上另验真实钥匙串、登录项和桌面双向接续。正式签名、公证和镜像发布另验。
