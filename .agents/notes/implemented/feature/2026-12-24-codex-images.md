# Agent Note: 本地 Codex 可以通过 Phase 画图和联网搜索

Status: implemented

## Problem

2026-12-24 本地 Codex 用 Phase 画图时报 404。Codex 对话用 `/responses`，画图、改图和联网搜索另有地址，[本地 Codex 入口](2026-12-16-codex-access.md)只放行了对话，网关本身都支持。

放行地址还不够。Codex 默认不向自定义提供商提供这些工具：当时网关记录里，本地 Codex 的 6479 次请求没有一次搜索，网页对话有 49 次。Mac 的临时启动命令只对当次有效，重启后报缺少环境变量，成员按提示重做后仍未解决。

## Decision

- Nginx 用同一个位置块接收 `responses`、`images/generations`、`images/edits` 和 `alpha/search`，把匹配到的地址名交给内部鉴权。后端按同一份名单核对，再返回对应的网关地址。密钥、额度、账号组、请求大小和异机并发限制都沿用对话的规则。其他地址仍是 404。
- 在 Phase 提供商下写入固定标记 `x-openai-actor-authorization` 和 `supports_standalone_web_search = true`。sub2api 的配置也用这个标记。没有登录 ChatGPT 的成员因此也能画图。
- Windows 助手沿用[按需更新](2026-12-21-codex-setup-update.md)。它先不带密钥请求搜索地址，401 表示站点支持，404 表示旧站点，不支持时不写入。
- [Mac 助手](2026-12-27-macos-codex-assistant.md)也按站点能力更新。手动配置仍可运行站点提供的 `codex-mac.sh`，一次写好提供商、密钥和这两行。密钥写进 `config.toml`，不再依赖环境变量。

## Alternatives considered

- 放行整个 `/codex/v1/` 最省事，但网关以后新增的接口会自动对成员开放。
- 由服务器给对话请求附带画图工具，成员不用改配置。实测 Codex 0.180.0-alpha.5.1 收到夹在回答里的图片后既不显示也不保存。
- 只用 `requires_openai_auth = true`，成员必须登录付费的 ChatGPT 账号。
- Mac 把密钥写进 `~/.codex/.env`，仍要手动添加提供商和两行配置。

## Consequences

画图计入成员预算，搜索不计入，网关没有记录。标记不在 OpenAI 的公开文档里，Codex 更新后可能失效，对话不受影响。开了「显示桌面版 Fast 按钮」时标记不起作用，画图取决于登录的账号。旧助手遇到新加的两行会拒绝改动。Mac 的密钥以明文保存在本人可读的文件里。只更新网页镜像或只更新后端镜像时，对话照常，画图和搜索要等两者都更新。

## Verification

- 后端测试覆盖同机和异机的四个地址、名单外的地址、错误密钥和停用后的密钥。助手测试覆盖补写、重复打开、Fast 开关、换密钥、自定义请求头和关闭搜索。Mac 脚本在 Linux 终端里测试首次配置、换密钥、保留其他设置和拒绝写入，并在 macOS 自带的 bash 3.2 上跑过。
- 桌面版自带的 Codex 0.180.0-alpha.5.1，用助手写出的配置、不登录 ChatGPT，经 Nginx 和 HTTPS、本分支的 Phase 接到生产网关。真实模型完成画图、搜索和改图，对话走 WebSocket。
- 没有在安装了 ChatGPT 的 Mac 上测试，没有测试登录免费版账号的情况，也没有在生产站走完整流程。
