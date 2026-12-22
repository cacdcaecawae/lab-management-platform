# Agent Note: 打包后的回答公式从本站加载字体

Status: implemented

## Problem

打开远程对话中的公式时，Chrome 报告 KaTeX_Size3 字体被应用入口的内容安全策略拦截。Vite 把较小的字体编码进了样式，开发模式没有复现。

## Decision

Vite 构建时将 WOFF、WOFF2 和 TTF 写成同源资源，其他资源沿用默认阈值。保留[应用入口的内容安全策略](../process/2026-12-19-phase-web-headers.md)，在前端镜像的响应头检查中验证 CSS 没有内联字体。

## Alternatives considered

允许 data: 字体会放宽整个站点的策略。取消所有资源内联会影响小图标。

## Consequences

首次使用[公式](../feature/2026-12-22-codex-answer-math.md)时，浏览器可能多取几个小文件，文件名带哈希，可长期缓存。

## Verification

旧构建的 CSS 命中内联字体检查，新构建通过。对照 Nginx 策略运行打包后的网页，Chrome 在 1440、986 和 390 像素宽度、WebKit 在 320 像素宽度各自加载全部 20 个 KaTeX 字体，未出现拦截。未在生产站验证。
