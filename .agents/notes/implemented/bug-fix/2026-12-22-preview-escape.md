# Agent Note: 翻到 PDF 最后一页后按 Esc 先关预览

Status: implemented

## Problem

Chrome 将焦点移出刚变灰的翻页按钮，导致 Esc 直接关闭外层远程视图。手机宽度和桌面宽度都能复现。

## Decision

在远程对话框的关闭回调里检查[文件预览](../feature/2026-12-22-codex-thread-files.md)。如果面板还开着，优先走面板已有的关闭和焦点恢复流程。点「关闭远程视图」仍可直接退出。

## Alternatives considered

监听整个页面的键盘事件会和菜单、确认框冲突。单独给翻页按钮加焦点补丁无法处理其他失去焦点的入口。

## Consequences

不添加全局按键监听。最后一页的按钮失去焦点、从列表切换到原件、调整窗口大小后，按 Esc 都应先返回对话。

## Verification

回归测试先确认旧版收到外层关闭请求时会退出远程，再验证修改后两次关闭的顺序。打包版在 Chrome、手机宽度 Chrome 和 WebKit 中从 Word 切到 PDF，切换 12 个窗口宽度，翻到末页后用 Esc 依次关闭预览和远程。第一次关闭焦点回到文件卡片，重进对话后草稿仍在。
