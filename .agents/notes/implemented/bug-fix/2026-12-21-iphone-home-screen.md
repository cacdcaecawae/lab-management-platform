# Agent Note: 手机主屏幕图标从首页打开，换页不弹网址栏

Status: implemented

## Problem

用户把正式站添加到手机主屏幕后，图标总是打开添加时的「本地 Codex」。再点「Phase AI」或「成员」，页面顶部弹出网址栏。当时的 HTML 只有独立窗口标记，没有 Web App Manifest，系统只能按保存的那一页判断启动地址和站内范围。同样使用 Vue 路由的站点有[相同的报告](https://stackoverflow.com/questions/59010554/ios-13-pwa-url-bar-shows-up-when-navigating-to-a-new-page)。安卓 Chrome 同样记住添加时的页面，而且没有清单和 192、512 像素的图标就不能安装成 App。

## Decision

用清单指定启动地址 `/`、站内范围 `/` 和独立窗口，iPhone 与安卓共用。启动后沿用现有的默认页、登录和权限。清单和图标放在 `frontend/public/`，地址固定。图标由原始标志图生成，白底不透明，四周留出安卓裁切的余量。不注册离线缓存，不另存对话和登录信息。

## Alternatives considered

- 从 `/codex` 启动对只用设备对话的成员少点一次，对其他成员多一次切换。用户选择首页。
- 把路由改成 `#` 形式也能避开网址栏，但会让已有的链接、通知和邮件地址失效。

## Consequences

已添加的图标不会自动更新，需要删除后重新添加。用户关闭「作为网页 App 打开」或跳到其他域名时，系统仍可显示浏览器工具栏。不支持清单的手机浏览器仍按普通网页打开。

## Verification

[清单测试](../../../../frontend/src/manifest.test.ts)核对启动页、范围和图标的实际尺寸。用打包后的页面询问 Chrome：改动前没有清单，改动后启动页为首页，没有解析错误，安装检查只剩测试所用无痕窗口的提示，`/ai`、`/members`、`/codex` 都在范围内。未用实体 iPhone 或安卓手机试过，发版后按[复测清单](../../../../.claude/skills/verify-lab/features/codex-handoff.md)从新图标核对。
