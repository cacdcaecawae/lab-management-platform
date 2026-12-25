# Agent Note: 正式部署随站点提供隔离文档预览

Status: implemented

## Problem

[网页文档预览](../../implemented/feature/2026-12-16-phase-ai-chat.md)要求运维单独构建 Office 镜像并把另一个 Compose 文件加到生产站。正常安装或更新后缺少这个步骤，学生只能上传图片和文本。安装和更新验证也只检查两个站点镜像。

## Decision

同一个容器后来还负责[周报](../feature/2026-12-24-weekly-report-package.md)的 PPT 预览和 7z、rar 的读取，为此多了一个只有它自己挂载的 `scratch` 卷，任务一结束就清空，启动时再清一次。

文档转换继续由无外网、无共享存储、无密钥的非特权容器执行。将其并入生产 Compose，后端通过独立内部网络访问。网页、数据库和普通聊天不等待文档转换服务。保留原转换期限、并发、内存和临时目录限制。

[正式发布](../../implemented/process/2026-11-18-release-update-backup.md)在站点镜像之前以同一提交构建独立预览镜像，复用现有 backend 包的公开权限，使用 `preview-vX.Y.Z` 标签。本地构建使用 `preview-local`。安装和[一键更新](../../implemented/process/2026-11-21-one-click-update.md)在停站前拉齐镜像，启动时核对运行版本，失败回退时同样核对。

## Alternatives considered

- 保留手工部署能省下未开启 AI 站点的一份镜像，但运维在打开网页 AI 时仍会遗漏预览。单独的镜像在空闲时只运行一个轻量的请求进程。
- 把转换工具装进持有数据库与模型凭证的应用镜像可以复用发布流程，却失去现有文件处理隔离。单独新建包还会要求运维配置可读权限，首发期间可能导致安装失败。

## Consequences

正式版本、HTTPS、HTTPS 加 NAS 与 Codex、ACME 和本机试用五种 Compose 配置已核对镜像、内网、访问范围和资源上限。替身测试覆盖安装版本、拉取失败不停止站点、启动镜像版本不符和回退核对。只读无网容器分别转换双页 DOC、DOCX 和 PDF，均提取到两页文字和缩略图。未发布镜像，未在生产站升级。

未启用 AI 的站点也要为镜像预留磁盘。首次从旧脚本升级时应先拉取目标预览镜像，使用自定义镜像仓库的站点需同步预览标签。原先手工追加 `docker-compose.ai.yml` 的站点，请先从部署文件列表移除这项再更新。
