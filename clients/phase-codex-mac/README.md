# Phase 的 Mac 配置助手

成员请看[下载和首次配置](../../docs/codex-mac.md)与[远程连接](../../docs/codex-handoff.md)。在「本地 Codex → Mac」下载 `PhaseCodex.zip`，解压后把应用移到「应用程序」。需要 macOS 13 或更新版本，以及支持 Codex 的官方 ChatGPT。助手自带 Swift 界面和连接脚本，用户无需安装开发工具。

## 更新助手

先保存工作。已开启远程时，在 Mac 菜单栏的 Phase 图标中选「退出助手」，再用新版本替换「应用程序」中的旧版本。重新打开，核对地址和账号。看到「有可用的配置更新」时，按提示保存并重启 ChatGPT。更新程序不会领取新密钥。换密钥时点「本地 Codex」旁的铅笔即可，不需要重新下载。

## 本机行为

- 打开网页上的 `phasecodex://setup?site=…` 只会在未配置、未输入过信息时填入 HTTPS 站点。手动复制接口地址同样可用。网页不能通过这个链接传入密钥、绑定设备、保存配置或重启 ChatGPT。
- 使用普通用户的默认 `~/.codex`。先解析原文件、检查组织策略及同名设置，保存前重读文件。仅首次配置和提供新密钥时设 Phase 为默认提供商。单改 Fast、补齐增量传输、画图和联网搜索时保留默认选择。检查站点能力时不发送密钥。
- 个人模型密钥沿用 Mac 命令的 `experimental_bearer_token`。当前文件和可能含旧密钥的 `config.toml.*.phase.bak` 备份仅本人可读，明文保存在本机。遇到链接、非标准 Phase 配置、不同站点或并发修改时先核对原文件。不要上传这些文件。
- 远程默认关闭。助手通过应用标识 `com.openai.codex` 查找 ChatGPT，核对应用及其内置 Node、Codex 的签名和发布者。需要兼容的桌面包，内含 Node.js 24 或以上版本。只运行助手内的[共享脚本](../phase-codex/phase-handoff.mjs)，设备信息通过管道传递。启动 Codex 前和桌面一样运行一次登录 shell，取得 PATH、代理等环境变量。无项目的新对话默认使用本机桌面，桌面目录不可用时使用用户主目录。请在授权前核对目录和本人账号。
- 使用当前用户的本机钥匙串存放设备凭证和自动连接选择。绑定后可单独开启「登录 Mac 时自动连接」，由 [SMAppService](https://developer.apple.com/documentation/servicemanagement/smappservice) 管理。点「关闭远程」会取消自动连接。「退出助手」只断开本次连接。注销、重启和关机时直接退出。登录和断线重连都不会重启桌面。
- 「站点在线」表示已连上站点。只有用户确认重启后，助手才向目标 ChatGPT 进程传入临时回环地址。请求正常退出，无法退出时由用户处理。共享服务实际接入才显示「ChatGPT 已连接」。该行为依赖桌面版本，见[共享服务决策](../../.agents/notes/implemented/bug-fix/2026-12-19-codex-shared-desktop.md)。
- 停用远程时，在「我的设备」撤销这台 Mac。在线助手收到撤销后清除本机授权。停用本地模型时，在网页撤销密钥，切回个人提供商并完全退出 ChatGPT。备份配置，仅移除 Phase 提供商和不再使用的 Phase 备份，保留其他配置和个人登录。

## 本地构建和测试

在仓库根目录使用 macOS、Swift 6 工具链和 Node.js 24 或更新版本。首次 Swift 构建或测试由 SwiftPM 从上游获取 [TOMLDecoder 0.4.5](https://github.com/dduan/TOMLDecoder/tree/0.4.5)。[Package.resolved](Package.resolved) 固定了对应的提交。本地测试不需要开发者证书。

```bash
swift test --package-path clients/phase-codex-mac --force-resolved-versions
swift test -c release --package-path clients/phase-codex-mac --force-resolved-versions
node --test scripts/tests/phase-handoff.test.mjs
bash clients/phase-codex-mac/build.sh
```

Swift 测试使用临时文件和模拟授权、钥匙串、登录项、浏览器与启动过程。构建脚本检查 arm64、x86_64 两个架构和本地临时签名，生成 `backend/var/codex-build/mac/PhaseCodex.zip`，不安装或打开应用。仅在隔离的 Django 副本中可把测试 ZIP 放入 `backend/PhaseCodex.zip` 验证下载。正式镜像从仓库根目录的 `var/` 接收助手，无需将文件提交到 Git。

分发前按[配置页](../../.claude/skills/verify-lab/features/codex.md)和[设备接续](../../.claude/skills/verify-lab/features/codex-handoff.md)清单验证。真机接续另用无个人数据的隔离 Mac、临时账号、测试站点和模拟模型。分别记录浏览器下载、模拟连接、真实桌面双向续聊的结果。

## 正式分发

正式发行需要 Developer ID Application 证书和 [Apple 公证](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow)。只在 GitHub 托管的 macOS 标签构建中执行 `sign-release.sh`。PR 构建只用临时签名，供校验镜像文件使用。

| GitHub Actions 设置 | 用途 |
|---|---|
| 变量 `MAC_SIGN_IDENTITY` | Developer ID Application 签名身份。未配置时沿用 Windows 镜像和 Mac 手动配置 |
| 机密 `MAC_CERTIFICATE`、`MAC_CERTIFICATE_PASSWORD` | Base64 编码的签名证书和私钥（P12）及其密码 |
| 机密 `MAC_NOTARY_KEY`、`MAC_NOTARY_ID`、`MAC_NOTARY_ISSUER` | Base64 编码的 App Store Connect 团队 API 私钥（P8）、Key ID 和 Issuer ID |

签名、公证、装订和检验均成功后，`release-mac` 镜像才包含 `/app/PhaseCodex.zip`。发布说明列出其 SHA-256。配置签名后任何一步失败都会阻止这次发布。站点的成员下载接口只提供镜像内非空且不超过 16 MiB 的 ZIP。
