# Agent Note: 让远程对话里的结果文件便于核对

Status: implemented

## Problem

[桌面输出](../../implemented/bug-fix/2026-12-22-codex-output-citations.md)可以打开原件。多份文档的卡片相似，手机上小字看不清，工作簿缺少入口，代码只能逐行读纯文本。

## Decision

沿用[对话原件](../../implemented/feature/2026-12-22-codex-thread-files.md)的点击读取、分批校验和下载。浏览器用已有的 ZIP、XML、PDF 和代码高亮工具。XLSX 按工作簿顺序切换可见工作表，显示保存时的值，保留空格与空行。不运行公式、不跟随外部关系。PDF 和图片支持缩放和复位，源码按现有语言上色。点开过的文件在卡片上显示小图或 Word 开头的文字。

## Alternatives considered

自动把一个对话的所有文件取回来会挤占中继，还会读取用户没有选择的内容。引入桌面 Office 或服务器转换会增加安装和保密成本。

## Consequences

只在当前对话保留最近 16 个预览的小图或文本摘录。关闭面板释放原件，切换对话或断线移除预览。Word 提取段落和表格，不能还原精确分页。工作簿只解压指定的 XML，限制实际解压量、共享字符串展开量和行列。每张表超出 500 行或 50 列时给出提示，保留完整下载。日期和数字采用原始值。

## Verification

用真实 Windows App Server、隔离中继与模拟模型，在 Chrome 1440、390 和 WebKit 320 打开 DOCX、XLSX、PDF、PNG、SVG、Python 和 CSV。核对空列、布尔值、未缓存公式、长表截断与切换、源码高亮、复制、缩放复位、翻页和关闭后位置。逐个比对下载摘要。另测损坏工作簿、缺失文件、重试、迟到分片和大文本。未在生产站、付费模型和实体手机验证。
