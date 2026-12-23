# Agent Note: 统一 Codex 上传请求中的安装 UUID

Status: implemented

## Problem

Phase 已在 Nginx 和后端转发层剥离客户端的全部 HTTP 请求头（包括 `User-Agent`、`originator` 与 `x-codex-*` 头），但 Codex 仍会在 `/codex/v1/responses` 的请求体和 WebSocket 文本帧的 `client_metadata` 中携带每台设备的持久化安装编号（`x-codex-installation-id` 及 `x-codex-turn-metadata` JSON 字符串内的 `installation_id`）。Magpie 转发时不改写这两个字段，导致不同成员设备上传各自的持久化 UUID。同时，同机 HTTP POST 原先由 Nginx 直接转给 Magpie，不经过后端，如果只改 WebSocket 或异机转发，同机回退 HTTP 时仍会透传原设备的 UUID。

## Decision

在全部三条 `/codex/v1/responses` 上传路径（同机 WebSocket、异机 HTTP POST、同机 HTTP POST）统一替换 Codex 的安装 UUID，使同一 Phase 部署发出的所有 Codex 请求携带同一个固定 UUID：

- 固定值默认由当前站点的 `DJANGO_SECRET_KEY` 通过 `salted_hmac("phase.codex.v1", "installation-id")` 派生为规范小写 UUIDv4，跨进程、重启和镜像升级保持不变，不在公开仓库写入任何个人设备标识。运维可在 `.env` 中配置 `PHASE_CODEX_INSTALLATION_ID` 覆盖为指定设备的 UUID，启动时校验格式并归一化。
- 改写仅作用于请求 JSON 顶层 `client_metadata` 中已存在的非空 `x-codex-installation-id`、`installation_id` 以及 `x-codex-turn-metadata` JSON 内的 `installation_id`（与兼容键 `x-codex-installation-id`）。非 Codex 请求（未带或为空）保持原字节/原帧不变，不凭空注入安装编号，避免干扰 Magpie 通过 `client_metadata["x-codex-installation-id"]` 识别原生 Codex 请求（`codexOwnBody`）的逻辑。其余会话、线程、缓存键与环境上下文均保持不变。
- `check` 在收到 `X-Phase-Routing: 1` 后对同机和异机 POST 统一返回内部路由 `http://backend:8000/api/codex/relay/`，不再向 Nginx 返回网关内部密钥，且无需修改现有 `nginx.codex.inc`。`relay` 对同机与异机均在占用并发槽和校验账号组后，按 32 MiB 上限直接读取流并改写安装 UUID 再转发。同机 WebSocket 在 [responses.py](../../../../backend/codex_access/responses.py) 转发前通过 `asyncio.to_thread` 执行同一改写函数（延续[同机网关的 Codex 增量请求逐轮核对成员权限](2026-12-21-codex-response-socket.md)）。

## Alternatives considered

- **直接删除 `x-codex-installation-id`**：实现更短，但 Magpie 依赖非空 `x-codex-installation-id` 判断请求来自原生 Codex 客户端；删除会导致 Magpie 误判为第三方客户端并重复拼接系统提示词或改写项 ID。
- **保留同机 HTTP POST 由 Nginx 直转 Magpie**：不占用 Gunicorn 线程，但 Codex 关闭或回退 WebSocket 时会漏改同机 POST 的请求体，留下不一致缺口。
- **在「系统管理 → AI 服务」数据库和网页表单中新增可编辑字段**：需要前后端表单、接口契约变更与额外配置状态，超出“默认固定值 + 可选覆盖”的最小需求；环境变量覆盖已足够且不增加热路径数据库查询。
- **在 Windows 助手 `PhaseCodex.exe` 改写本机文件**：只覆盖使用 Windows 助手配置的机器，无法覆盖 macOS、Linux 或手动配置的客户端。

## Consequences

- 收益：全部 3 条上传路径的 Codex 安装 UUID 统一为站点固定值，网关内部密钥不再经由 `/_internal/codex/check/` 响应头传给 Nginx，且无数据库迁移、无 Nginx 镜像协同变更。
- 代价：同机 HTTP POST（仅在未启用或回退 WebSocket 时触发）现在经过 Django `relay` 转发，受每进程 4 条并发槽限制且需在内存中解析不超过 32 MiB 的 JSON 请求体；同机日常开启 Responses WebSocket 时仍走独立异步中继进程，不受该线程槽限制。轮换 `DJANGO_SECRET_KEY` 会同步改变未显式覆盖时的默认派生 UUID（需保持固定时可显式设置 `PHASE_CODEX_INSTALLATION_ID`）。

## Verification

- 本地运行 `write-notes-like-deepseek` 全部三项笔记校验脚本、`makemigrations --check --dry-run`、纯 Python 单元测试与隔离 WebSocket/HTTP 改写自检；因本机 Docker 容器存储 I/O 异常导致本地 PostgreSQL 不可用，完整 PostgreSQL 后端测试集、前端测试与构建由 PR 触发 GitHub Actions `CI` 跑完并确认全部通过。
- 尚未在生产环境连真实 Magpie 与真实 Codex 客户端抓包复核线上实际转发报文。
