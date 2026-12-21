# Agent Note: 同机网关的 Codex 增量请求逐轮核对成员权限

Status: implemented

## Problem

长对话通过普通 HTTP 反复上传历史。Codex 和 Magpie 在同一条 Responses WebSocket 上可以用上一轮编号续接。Phase 入口只接受 POST。仅在握手时交换一次个人密钥会让已撤销的个人密钥继续使用既有连接，因为网关内部密钥由网页和本地共用。

## Decision

保持 POST 和异机转发路径不变。同机部署的 HTTPS 入口把 Responses WebSocket 送到现有后台进程的独立监听端口。与设备连接分开限制消息大小。每轮发送前沿用本地 Codex 的成员、密钥、账号组和站点核对。撤销或更换密钥、停用成员、网关设置变化后，旧连接不能发下一轮。站点不保留对话历史、不记录密钥和消息内容。

助手只查询同一入口能否提供这种连接，不带密钥，不试问模型。连接不能续接时由 Codex 和 Magpie 处理重新发送，Phase 不代用户重发请求。沿用[Magpie 对持续连接的支持](https://github.com/yetone/magpie/issues/4058)和[Responses 增量输入](https://developers.openai.com/api/docs/guides/websocket-mode/)。

## Alternatives considered

只在 Nginx 放行握手最简单，但网页换钥不会更新正在使用的网关内部密钥。每条连接占用一个 Django 请求线程又会影响登录和网页访问。

## Consequences

连接复用只减少能够续接的请求。首次发送、断线和上下文变化时仍可能上传全部内容。并发和内存要按实际的长对话测试，不能从单次上传量推算。

## Verification

- 测试覆盖站点开关、异机、无效授权、浏览器来源、二进制消息、网关重定向、账号组停用和保持连接时轮换个人密钥。
- 隔离 PostgreSQL、HTTPS Nginx、Phase 和 Magpie 0.1.6651 接模拟模型。同机检查通过，切换异机后不再声明支持。普通 POST 完成，撤销密钥后原连接的下一条消息以 1008 拒绝。
- 在临时用户目录运行桌面版自带的 Codex。一次模拟长对话的三轮客户端消息分别为 86,300、19,596、19,595 字节，后两轮只有新增输入和上轮编号。模拟 HTTP 上游仍收到上下文。

未用真实模型、生产线路或大量并发，也没有验证其他 Magpie 版本的续接。
