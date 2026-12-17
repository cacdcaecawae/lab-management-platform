# 首页、登录、首次登录改密、退出

`paused-profile` 保留一个已关闭业务页上的草稿，从侧栏打开个人信息。更新研究方向，无需成员管理时不请求该模块的自动补全。保存成功后原业务草稿保持不变。

有登录态时，首页按钮跟随当前可用入口。只开网页 AI 和周报显示「进入 Phase AI」，只开周报显示「进入周报」。未改初始密码时仍先进入改密页。

没登录时打开网站是 Phase 的首页：会动的玻璃环、大字 Phase、"登录"按钮和两张介绍卡片；点"登录"弹出登录框。成员用学号或工号登录。管理员新建的账号带初始密码，首次登录后只能进入"修改密码"页，改完才能使用其他页面。左侧栏底部姓名菜单里能看到自己的头像、学号 / 工号、角色和课题组，可以改个人信息（头像、邮箱、电话、微信号、研究方向）、修改密码、退出登录。

## Sub-features

- `home`：打开网站地址（`/` 或 `/login`）停在首页，不弹登录框：顶栏左边标志和"Phase"，首屏 heading "Phase"、button "登录"、"科研资料存得住，课题组日常管得清。"，下面两张卡片"科研资料原样留存，每一步都可追溯""课题组的日常事务，一个平台管清楚"，页脚"Phase · 仅限课题组成员使用"。首屏的"登录"滚出屏幕后，顶栏右边出现"登录"。浏览器标签页标题是"Phase"，带标志图标。资料卡说明知识库文档保留上传版本，配置每日加密备份后可恢复数据库和附件。不支持 WebGL 时玻璃环换成静态图。
- `home-next`：登录过期或打开某一页的链接（地址带 `next`）时，登录框直接打开；登录后到那一页。
- `session-retry` 打开项目任务页时，首次读取会话失败会保留原地址并提供“重试”。慢请求有等待状态，15 秒没有结果可重试。访客仍需登录，已经登录的成员仍受目标页权限限制。
- `login-ok`：首屏点"登录"，在 dialog "登录 Phase" 里用正确账号密码登录后进入工作台，左侧栏底部显示姓名和课题组。
- `login-wrong`：密码错误时登录框里出现红字"用户名或密码错误"，仍停留在登录页；关掉登录框再打开，红字不在了。
- `login-first-change`：`s_new` 登录后被带到"修改密码"页，页面提示"首次登录，请先修改初始密码。"；改密后才能进入工作台。连点两次"确认修改"只发一次请求（第二次会因原密码已变而报错）。
- `password-result` 首次改密已成功时直接回到原页。提交后没有收到结果时点“检查登录状态”，确认是否仍需改密，期间不会重发密码。普通改密结果未知时提示下次登录先试新密码。
- `login-logout`：姓名菜单 → "退出登录"后回到登录页，再打开 `/datasets` 会被带回登录页。
- `profile`：`mgr` 姓名菜单 → "个人信息"，dialog "个人信息" 顶部是账号卡片（头像、"管理员甲"、灰色标签 `mgr`、"管理员 · 验证课题组"），没有"学号 / 工号"字样，也没有"找谁改"的说明；textbox "邮箱"、"电话"、"微信号"、"研究方向" 能改。邮箱填 `not-an-email` 保存，字段下出现"请输入合法的邮件地址。"；改成 `mgr@example.edu`、微信号填 `mgr_lab` 保存，提示"已保存"，弹窗关闭，再打开是新值；刷新"成员"页，管理员甲那一行"微信号"是 `mgr_lab`。
- `avatar`：在"个人信息"里点 button "更换头像"（头像本身，右下角小相机），选一张不是正方形的 PNG。提示"头像已更换"；侧栏、姓名菜单、弹窗里的头像同时换成照片，是图片正中间的正方形；刷新后仍在。选一个读不出来的文件（例如 `.heic`），提示"只支持 JPG、PNG、WebP 图片"，头像不变。

- `home-scope` 首页日常事务卡片说明“你的周报只有你和本组导师能看”。用[搜索和详情](./search.md)交叉核对。在 320 像素宽度分别检查常驻滚动条和手机模式，四张文件插图都在第一张卡片内，页面无横向滚动，滚到页脚后可从顶栏登录。

## How to get to it (user POV)

- 打开网站地址，未登录时到首页 `/login`；打开其他页面，未登录时到 `/login?next=<那一页>`，登录框直接打开。
- 左侧栏底部姓名按钮展开的菜单：最上面是账号卡片（头像、姓名加灰色标签 `mgr`、"管理员 · 验证课题组"），然后 menuitem "个人信息"、"修改密码"、"退出登录"。

## Driving it with chrome-devtools MCP

前提：

- 刚启动的实例。`s_new` 尚未改过密码。
- 证据目录：`backend/var/verify-evidence/<日期>-login/`。

步骤：

- **首页。** `new_page` 打开 `http://127.0.0.1:5273/`，`isolatedContext` 为 `s_a`。URL 变为 `/login`（不带 `next`），快照里没有 dialog，有 heading "Phase"、button "登录" 和两张卡片的标题。用 `emulate` 分别看 1440、1000、390 宽，各截一张整页图；390 宽时卡片上下排列。`evaluate_script` 读 `document.title`（"Phase"）和 `document.querySelector('canvas')` 是否存在（无头 Chrome 有 WebGL 时是 canvas，没有时是静态图）。
- **正常登录。** 在首页点首屏的 button "登录"，出现 dialog "登录 Phase"。textbox "学号 / 工号" 填 `s_a`，textbox "密码" 填 `Verify-2026!`，点 dialog 里的 button "登录"。URL 变为 `http://127.0.0.1:5273/`，快照里有 左侧栏的账号按钮（写着"学生甲"，下一行"验证课题组"）。
- **密码错误。** `new_page` 打开登录页，`isolatedContext` 为 `wrong`。点 "登录"，填 `s_b` 和 `wrong-password`，点 dialog 里的 "登录"。URL 仍为 `/login`，弹窗里出现 alert "用户名或密码错误"。截图存证。只试一次，避免触发登录限速。
- **带 next。** `new_page` 打开 `http://127.0.0.1:5273/datasets`，`isolatedContext` 为 `next`。URL 变为 `/login?next=/datasets`，dialog "登录 Phase" 已经打开。用 `s_b` / `Verify-2026!` 登录，URL 变为 `/datasets`。
- **首次改密。** `new_page` 打开登录页，`isolatedContext` 为 `s_new`。用 `s_new` / `Verify-2026!` 登录。页面跳到 `/password`，heading "修改密码"，有文字"首次登录，请先修改初始密码。"。此时 `navigate_page` 到 `/datasets`，仍被带回 `/password`。在 textbox "原密码" 填 `Verify-2026!`，"新密码"和"确认新密码"都填 `Verify-2026-new!`，点 button "确认修改"。页面进入工作台。
- **改密的第二视角。** 运行 `bash .claude/skills/verify-lab/scripts/query.sh 'from accounts.models import User; u = User.objects.get(username="s_new"); print(u.must_change_password, u.check_password("Verify-2026-new!"))'`，输出 `False True`。
- **退出登录。** 在 `s_a` 的页面点 左侧栏的账号按钮（写着"学生甲"，下一行"验证课题组"），再点 menuitem "退出登录"。回到 `/login`；`navigate_page` 到 `/datasets` 后仍在登录页（URL 带 `next=/datasets`）。

在隔离浏览器延迟或中断首次会话读取，观察慢速、断网和服务不可用。点“重试”，核对原路径、参数、锚点和目标页权限。分别用已登录与未登录的会话。再让修改密码请求分别在送达前中断、保存后丢失响应，核对“检查登录状态”只读会话。两次都不要自动重发。每次从全新的首次登录状态开始。不要把实际密码写进记录。

## Gotchas

- 登录按"账号 + 来源地址"限速：同一账号从同一地址每分钟最多 5 次登录请求（验证实例里所有请求都来自 127.0.0.1）。重复跑这个文件前等一分钟，或者重新 launch。
- 改密成功后 `s_new` 的密码不再是 `Verify-2026!`；同一个实例里再验证其他功能时不要用 `s_new`。
- 新密码要通过 Django 的密码校验（长度、常见密码、纯数字等），`Verify-2026-new!` 可以通过。
- 下拉菜单项在点击姓名按钮之后才出现在快照里，点完要重新 `take_snapshot`。
- 选头像：chrome-devtools 没法替你在系统文件框里点文件。用 `evaluate_script` 在页面里画一张 600×400 的 canvas（左右两边涂红），转成 `File`，用 `DataTransfer` 放进 dialog 里的 `input[type=file]`，再派发 `change`。之后取 `/api/auth/me/` 的 `avatar_url`，应是 256×256 的 `image/jpeg`，左右边缘不是红色（取的是中间）。

首次改密期间打开受保护的数据集页，完成改密后应回到该页。
