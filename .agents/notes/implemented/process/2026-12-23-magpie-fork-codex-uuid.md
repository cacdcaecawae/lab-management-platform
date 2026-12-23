# Agent Note: 使用单 commit Magpie fork 按上游账号固定 Codex 安装 UUID

Status: implemented

## Problem

Phase 已在 Nginx 与后端转发层剥离 Codex 的全部 HTTP 请求头，但请求体 `client_metadata` 中仍携带每台成员设备的持久化安装 UUID（`x-codex-installation-id` 与 `x-codex-turn-metadata.installation_id`）。若在 Phase 侧把全站统一成单个 UUID，共享号池里的多个上游 ChatGPT 账号会共用同一个 UUID；而选号与 429/529 自动切号发生在 Magpie 内部，Phase 无法提前预知最终命中的上游账号。同时，若不把 Magpie 的 fork 镜像来源与升级流程记进本仓库，后续运维或 Agent 升级 Magpie 时容易直接切回官方镜像，静默丢失该补丁。

## Decision

在 `yetone/magpie` 的轻量单 commit fork [`cacdcaecawae/magpie`](https://github.com/cacdcaecawae/magpie)（镜像 `ghcr.io/cacdcaecawae/magpie`）中按最终命中的上游账号改写安装 UUID，并把镜像来源与升级步骤固定在 [docs/ai-service.md](../../../../docs/ai-service.md) 与 fork 的 `FORK.md` 中：

- Magpie 在 `internal/gateway/gateway.go` 与 `internal/gateway/codex_backend.go` 调用 `provider.CodexCompressed` 前执行 `provider.CodexAccountInstallation`，按 `codex\x00<user>\x00<chatgpt-account-id>` 派生规范小写 UUIDv4（同一 Team 工作区的不同席位也会得到独立 UUID），仅替换已存在且非空的安装编号，保留非 Codex 请求原样，并支持 `MAGPIE_CODEX_ACCOUNT_UUID=0` 关闭。
- 升级 Magpie 时必须从 `cacdcaecawae/magpie` 将该单 commit 变基到最新 `yetone/magpie:main`、经 fork 的 GitHub Actions `Test` 校验后合入 fork `main`，由 `docker.yml` 自动构建 `ghcr.io/cacdcaecawae/magpie`；不得在未确认上游已原生支持前直接改拉官方 `yetone/magpie` 镜像。
- Phase 侧维持同机 HTTP POST 由 Nginx 直转 Magpie 的原路径，不强行在 Phase 承担上游选号或单 UUID 覆盖（另见 [同机网关的 Codex 增量请求逐轮核对成员权限](../feature/2026-12-21-codex-response-socket.md)）。

## Alternatives considered

- **在 Phase 侧把全站请求统一替换成单个固定 UUID（PR #270）**：无需维护 Magpie fork，但号池中所有上游账号都会发出同一个 UUID，且同机 HTTP POST 需改经 Django `relay` 占用线程与内存。
- **在 Phase 侧用 `X-Magpie-Account` 提前选定上游账号并改写 UUID**：无需改 Magpie，但会绕过 Magpie 的限流切号 failover 与额度调度，且 WebSocket 会话难以中途换号，相当于在 Phase 重写半套号池调度器。
- **在 Magpie 外层加 HTTPS 透明代理改写请求体**：Magpie 直连 `chatgpt.com` 走 TLS，外部代理必须做 MITM 拆包，运维复杂度和风险远高于维护一个单 commit Go 补丁。

## Consequences

- 收益：每个上游 ChatGPT/Codex 账号在 HTTP、WebSocket 和限流切号重试中始终使用各自独立的固定 UUID，保留 Magpie 全部轮询、缓存亲和与自动 failover 能力；Phase 无需增加线程或内存开销；后续 Agent 检索 `.agents/notes/` 或阅读 `docs/ai-service.md` 时能明确知道不能盲目拉取官方 Magpie 镜像。
- 代价：升级 Magpie 相比直接拉官方镜像多一步 `rebase` 与等待 fork CI 构建镜像；首次在 fork 启用 GitHub Actions 需仓库所有者在 Actions 页点击确认一次。

## Verification

- 本仓库三项决策笔记校验脚本（`verify-agent-note-tree`、`verify-agent-note-format`、`verify-archived-agent-notes`）通过。
- Fork 补丁已提交至 [`cacdcaecawae/magpie#1`](https://github.com/cacdcaecawae/magpie/pull/1)（含 `internal/provider/codex_installation_test.go` 与 `internal/gateway/codex_installation_test.go`），待仓库所有者在 fork Actions 页面启用 workflow 后由 CI 跑完完整 `go test` 与 `docker.yml` 镜像构建，并待审核后上线。
