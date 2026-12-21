# Agent Note: 仅给 Phase 应用入口加浏览器内容安全策略

Status: implemented

## Problem

公开的 Vue 入口缺少内容安全策略。浏览器既要限制脚本与提交目的地，也要支持同站远程对话和附件预览。整站套用一条宽泛规则可能让 PDF 不能打开或使文件接口收到第二份互相冲突的策略。Nginx 的默认响应头和错误页还会显示补丁版本。

## Decision

发布镜像隐藏 Nginx 版本号。[正式域名的 HTTPS](2026-11-18-https.md)和私网 HTTP 共用 `nginx.site.inc`，在服务级按最终 URI 选择策略，避免给单个 location 增添响应头时丢失上层 HSTS。只有解析到 `/index.html` 的应用入口带上这份 CSP，包括直接打开的历史路由。[同机其他站点](2026-12-04-extra-static-sites.md)仍各自决定内容策略。

脚本限定同源，样式保留组件需要的内联能力。允许二维码、照片与[文件预览](../feature/2026-11-23-file-preview.md)需要的数据图片和本地 Blob。部分浏览器的 [`connect-src 'self'`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/connect-src) 不覆盖 WebSocket，HTTPS 下为[设备中继](../architecture/2026-12-18-device-relay.md)显式列出配置域名的 WSS 路径。

## Alternatives considered

只观察违规可以减少上线时的影响，但仍然允许页面执行外来脚本。先在隔离环境验证实际构建产物，再直接限制应用入口。给所有响应附 CSP 虽然更短，却会叠加文件接口自己的策略。

## Consequences

开启[登录人机验证](../feature/2026-12-21-account-security.md)时，Nginx 模板只在脚本和框架来源中增加验证服务域名，默认配置保持原限制。

应用入口拦截内联脚本，保留同站请求与文件接口原有策略。以后增加第三方资源或更改入口文件名时须复查策略。HSTS 仍采用短试运行时长，域名与续期稳定后再延长。

## Verification

`bash scripts/tests/web-headers.sh <本地前端镜像>` 在无网络容器里检查首页、深链接和代理文件。另用临时证书和模拟后端核对 HTTP、HTTPS、跳转及证书引导模式的 28 个响应和两次 304。桌面 Chrome 的 PDF、助手下载、视频、WebSocket、流式响应和图片通过，内联脚本被拦截。未验证其他浏览器和正式域名。
