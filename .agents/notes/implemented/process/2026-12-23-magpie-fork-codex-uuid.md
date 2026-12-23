# Agent Note: 使用单 commit Magpie fork 按上游账号固定 Codex 安装 UUID

Status: implemented

## Problem

Phase 的 Nginx 和后端转发层会剥离客户端的 Codex 安装编号请求头。请求体的 `client_metadata` 仍可能带上成员设备的安装编号。Magpie 决定每次用哪个上游账号，并在限流或过载时切换账号。Phase 无法预知最终使用的账号。升级若直接拉取上游镜像，还会丢失此处的处理逻辑。

## Decision

- 使用 [cacdcaecawae/magpie](https://github.com/cacdcaecawae/magpie) 维护单个功能补丁。Phase 继续使用原有同机 Nginx 直转和 [WebSocket 逐轮鉴权](../feature/2026-12-21-codex-response-socket.md)。
- Magpie 每次选定账号后按 `codex\x00<user>\x00<chatgpt-account-id>` 派生稳定的小写 UUID。即使工作区相同，不同用户也有独立的值。网关在压缩前只改已有的非空安装编号，支持对象和字符串形式的 `x-codex-turn-metadata`。缺少 Codex 专属标记时保留其他客户端的通用 `installation_id`。可用 `MAGPIE_CODEX_ACCOUNT_UUID=0` 恢复透传。
- 按 [运维文档](../../../../docs/ai-service.md) 和 [FORK.md](https://github.com/cacdcaecawae/magpie/blob/main/FORK.md) 变基升级。等待 fork 的 Test 通过后合入 `main`。核对同一提交的 Docker 构建和 `ghcr.io/cacdcaecawae/magpie:edge` 对应的镜像摘要，按摘要部署。`:latest` 由正式版本标签更新。
- 只有确认上游提供等效能力且回归通过后，才考虑恢复上游镜像。

## Alternatives considered

- **在 Phase 统一改写全站安装编号（#270）** 可以直接随 Phase 发布。所有上游账号会共用一个值，同机 HTTP 还要经过 Django 转发，占用线程并改变超时行为。
- **在 Phase 预先指定上游账号** 可以避免维护 fork。Phase 必须同时承担额度调度、切号重试和跨轮会话一致性，重复实现网关已有的逻辑。
- **在 Magpie 外部代理改写** 可以复用上游二进制。要读取发给上游的 TLS 正文就要新增解密和密钥管理环节，扩大了敏感数据的接触范围。

## Consequences

Phase 保留同机直转和现有鉴权。网关只将安装编号与本次上游账号关联。该编号是稳定的请求元数据，不能证明用户身份，也不承诺隐藏其他设备信息。未知登录和上游 API key 请求保持原样。

每次升级要维护补丁，验证账号选择、压缩及重试顺序，保留旧镜像和配置以便回退。部署前应检查镜像拉取权限。

## Verification

- [Magpie #1](https://github.com/cacdcaecawae/magpie/pull/1) 在 Linux、Go 1.26.12 和模拟上游上验证了 HTTP、WebSocket、zstd、429 和 529 切号、账号头缺省及关闭开关。针对改写逻辑、请求头和主要转发路径的竞态检测连续运行五次通过。
- Phase 在本仓库运行 `verify-agent-note-tree`、`verify-agent-note-format` 和 `verify-archived-agent-notes`。上线需单独核对镜像摘要、服务健康、网关访问和成员鉴权。
