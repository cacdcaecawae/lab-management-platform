# API 接口约定

本文件是前后端和各子代理之间的契约。修改须由主代理进行；子代理发现需要改动时，在交付说明中提出。

## 通用约定

- 前缀 `/api/`，JSON，UTF-8。日期 `YYYY-MM-DD`，时间 ISO 8601（带时区）。
- 认证：Session Cookie。所有非 GET 请求带 `X-CSRFToken`（值取 `csrftoken` Cookie）。例外是成员自己的 AI 客户端，用访问令牌，见 [MCP 服务](#mcp-服务)。
- 更新用 `PATCH`（部分更新）。`PUT` 不作为契约的一部分。
- 列表分页：`?page=1&page_size=20`（最大 100），响应 `{"count", "next", "previous", "results": [...]}`。
- 内嵌用户统一为 `UserBrief = {"id": 1, "name": "陈同学"}`；内嵌项目为 `{"id", "name"}`。
- 写入时引用其他对象用 `xxx_id` / `xxx_ids` 字段；读取时返回内嵌对象。
- 编号 `code`（如 `EX-2026-0018`）只读，由年份和主键生成。列表的 `search` 是一个完整编号时（不分大小写），只返回这一条（实验记录 `EX`、处理记录 `RUN`、数据集 `DS`、采购 `PR`、报销 `RB`），仍在原有的可见范围内；年份按 UTC 记的创建时间（`core/filters.py`）。
- 排序：下面写了"可排序"的列表接受 `?ordering=<列>`，前面加 `-` 为倒序；不在名单里的列忽略（保持默认顺序），同值按 ID 倒序，翻页不重复。导出带 `ordering` 时按同样顺序。
- 文本筛选（如设备的 `category`、`location`）按原样精确匹配；外键筛选（如 `custodian`、`fund`、`owner`）要整数，不是整数或含 NUL 时返回空列表。
- 只读字段（如数据集的 `project_id`、`kind`，成员的 `username`）在 PATCH 中提交会被忽略，不报错。
- 列表过滤参数只作用于列表；带着过滤参数访问详情地址不受影响。非法的整数型参数返回 400。

### 错误格式

```json
{"code": "validation_error", "message": "提交的数据有误", "errors": {"title": ["该字段是必填项。"]}}
{"code": "not_found", "message": "未找到。"}
```

| HTTP | code | 场景 |
|---|---|---|
| 400 | `validation_error` | 字段校验失败，`errors` 为 `{字段: [信息]}`，非字段错误在 `non_field_errors` |
| 403 | `not_authenticated` | 未登录 |
| 403 | `password_change_required` | 初始密码未修改 |
| 403 | `no_group` | 账号未分配课题组（如运维的超级用户），不能使用业务接口 |
| 403 | `invalid_credentials` | 用户名或密码错误 |
| 403 | `permission_denied` | 已登录但无权执行该操作（对象在可见范围内） |
| 404 | `not_found` | 对象不存在**或不在可见范围内**（不区分） |
| 409 | `conflict` / `file_exists` / `invalid_state` / `stale_status` / `stale` / `not_configured` | 唯一性冲突、文件已存在、当前状态不允许该操作、设备状态在编辑期间被他人改过、采购申请在审批人打开后变了、财务邮箱或发信邮箱没配置 |
| 502 | `mail_failed` | 手动发送财务提醒或测试邮件时 SMTP 出错，`message` 带上服务器给的原因 |
| 413 | `file_too_large` | 超过 `MAX_UPLOAD_SIZE` |
| 507 | `insufficient_storage` | 遇到首个文件时，用整批请求大小估算上传后余量，低于 10 GB（`MIN_FREE_DISK`）时拒绝整批。纯文字 multipart 表单不触发，例如不带照片的设备使用登记 |
| 429 | `throttled` | 登录限速：同一账号从同一来源地址每分钟最多 5 次，不锁定账号（计数不是原子的，同一瞬间的大量并发请求能多过几次）；硬上限是 Nginx 按 IP 每分钟 60 次（非 JSON 响应） |

后端抛 `core.exceptions.Conflict(detail, code=...)` 得到 409。

### 权限速查

- 个人数据（实验、数据集/文件、处理记录、周报）：本人 + 本组导师可读；只有本人可写。关联了项目并已提交的实验和处理记录，连同它们的文件，该项目的当前成员（含负责人）也可读（`core.permissions.scope_research`、`datasets/queries.py`）。
- 组内公开（项目、成员公开字段；第二期的设备、预约、使用登记、耗材与流水）：本组全员可读。
- 设备台账、耗材品类、入库、盘点调整只有本组**管理员**（`is_manager=true`，任何基础角色；不含没有管理员标签的导师）可写。
- 第三期：采购申请、报销和它们的附件是个人数据（本人 + 本组管理员、终审人）；经费来源组内公开，只有管理员可写。
- 越权读取一律 404。
- 系统管理 `/api/system/` 只有运维账号（超级用户）可用，其他账号 403；运维账号访问业务接口仍然 403 `no_group`。

---

## 认证 `/api/auth/`（主代理，已实现）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/auth/csrf/` | 204，设置 `csrftoken` Cookie |
| POST | `/api/auth/login/` | `{username, password, captcha?}` → 200 `Me`。失败 403 `invalid_credentials`，待审核且密码正确时 403 `pending_approval`。配置人机验证时，连续三次输错密码返回 403 `captcha_required` 和公开的 `site_key`，重试须带 Turnstile 的一次性 `captcha`。已开启二次验证且密码正确时返回 403 `two_factor_required`，尚未登录 |
| POST | `/api/auth/login/verify/` | 同一浏览器携带 CSRF 和待验证会话，提交 `{code}`，可用 6 位动态码或一个恢复码。成功返回 200 `Me`，用恢复码时附加 `recovery_codes_remaining`。错误返回 400 `invalid_two_factor`。5 分钟过期、输错 5 次或凭据变化后返回 403 `two_factor_expired`，须重新输入密码。同一账号跨登录连续输错 10 次后，15 分钟内返回 429 `two_factor_locked`，并通知已验证邮箱 |
| GET | `/api/auth/security/` | 仅限已改初始密码的本人。返回 `{email, verified, mail_enabled, two_factor_enabled, recovery_codes_remaining, devices, audit_enabled, history}`。仅列有效会话 `{id, name, signed_in_at, current}`，不返回会话密钥。本人最近 180 天内最多 20 条记录含 `{at, ip, outcome}`，未启用采集时为空 |
| POST | `/api/auth/security/logout/` | `{device: UUID}` 退出其他设备中的一台，或 `{all_others: true}` 退出全部其他设备。成功 204，他人或当前设备编号返回 404 |
| POST | `/api/auth/security/email/` | 同一会话先提交 `{email, step: "start", password, code?}`，已开启二次验证时 `code` 必须是动态码。向目标邮箱发信并返回 `{step: "new"}`。再提交 `{email, step: "new", code}`，此处填邮件验证码。成功 204，地址变化时撤销其他网页会话并通知原邮箱 |
| POST | `/api/auth/security/two-factor/` | `{action: "setup", password}` → `{secret, uri}` 供手填或本地生成二维码。10 分钟内在原会话提交 `{action: "enable", code}`，动态码正确才启用，并退出其他网页会话。成功返回 `{recovery_codes: string[]}` |
| POST | `/api/auth/security/two-factor/` | `{action: "regenerate", password, code}` 作废旧恢复码，返回 `{recovery_codes: string[]}`。`{action: "disable", password, code}` 关闭二次验证并退出其他会话，返回 204。两项均可用动态码或一个恢复码 |
| POST | `/api/auth/logout/` | 204 |
| GET | `/api/auth/me/` | 200 `Me`（未改初始密码也可访问） |
| PATCH | `/api/auth/me/` | `{phone?, wechat?, research_direction?, identity?, enrollment_year?}` → 200 `Me`。身份要与基础角色相符，入学年份 1950–2100。姓名、登录名和角色只读。个人、成员和系统账号编辑接口均接受原样带回的邮箱，改写或清空邮箱返回 400 `errors.email`。未改初始密码返回 403 `password_change_required` |
| GET | `/api/auth/me/avatar/` | 本人头像图片（浏览器里直接显示，`nosniff`）；没有头像 404 |
| POST | `/api/auth/me/avatar/` | `multipart`，字段 `file` → 200 `Me`；只收 JPG、PNG、WebP（否则 400），最大 2 MB（413）；替换的旧文件在提交后删除；未改初始密码 403 `password_change_required`。页面先在浏览器里裁成 256px 正方形 JPEG 再上传 |
| POST | `/api/auth/password/` | `{old_password, new_password}` → 204。按 Django 密码规则校验，保留当前登录，撤销其他网页会话，二次验证设置保持不变 |
| GET | `/api/auth/password/forgot/` | 匿名。`{available}`：站点的邮件启用时为 true，登录框据此显示"忘记密码？"。不计入限速 |
| POST | `/api/auth/password/forgot/` | 匿名，要 CSRF。`{username, email}` → 204。学号和邮箱同属一个在籍账号（不含运维账号、待审核和已停用的账号，邮箱不分大小写）时，给该账号的邮箱发 6 位验证码，10 分钟有效。对不上、邮件没发出去也一样返回 204，不透露账号是否存在；同一学号和邮箱 60 秒内再要 429，不论对不对得上。地址不合法 400；邮件没启用 409 `mail_off`；同一来源地址每小时 30 次 |
| POST | `/api/auth/password/reset/` | 匿名，要 CSRF。`{username, email, email_code, password}` → 204，设新密码、清除"需修改初始密码"，该账号其他已登录的会话失效，并给邮箱发"密码已修改"。验证码不对、过期、已用过，或学号和邮箱对不上，都是 400（`errors.email_code`），猜错 5 次作废；密码不合规则 400（`errors.password`），验证码仍可再用。同一来源地址每小时 30 次，和发验证码分开计数。重置密码不自动登录，二次验证保持开启 |
| GET | `/api/auth/register/` | 匿名。`{verify_email}` 在启用邮件时要求邮箱和验证码。关闭成员管理时返回 `{verify_email: false, open: false}`，暂停申请和验证码发送，保留原链接。已经打开的表单请求验证码或提交时返回 403 `module_disabled`，不消耗验证码的尝试次数。不计入注册限速 |
| GET | `/api/auth/member-options/` | 已开放表单按原角色选择成员时使用。分页，仅返回本组非待审核成员的 `{id, name}`。可传 `is_active=true` |
| POST | `/api/auth/register/email-code/` | 匿名，要 CSRF。`{code, email}` → 204，给 `email` 发一封 6 位数字的验证码，10 分钟有效。`code` 是注册链接里的码，不对 400（`errors.code`），所以没有链接不能让站点发信；地址不合法 400（`errors.email`）；邮件没启用 409 `mail_off`；同一邮箱 60 秒内再要 429（`message` 写还要等几秒）；同一来源地址每小时 60 次，和申请分开计数；邮件没发出去 502 `mail_failed`，这个邮箱可以马上再要 |
| POST | `/api/auth/register/` | 匿名，要 CSRF。`{code, username, name, email?, identity?, enrollment_year?, email_code?, password}` → 201。`identity` 只能是学生的身份（博士后、博士生、硕士生、本科生、科研助理），`enrollment_year` 1950–2100，都可以不填。站点的邮件启用时 `email` 必填（否则 400 `errors.email`），`email_code` 是发到这个邮箱的验证码，没带、不对、过期或已用过都是 400（`errors.email_code`），同一个验证码猜错 5 次作废；邮件没启用时两者照旧不要求。`code` 是课题组注册链接里的码，在事务里按它锁住课题组后、先于其他字段核对（链接关闭或更换与在途申请不会交错），不对 400（`errors.code`），不会提示学号是否已存在；学号已存在 409；密码按 Django 规则校验。建成该组的学生账号，`is_active=false`、`pending=true`、`must_change_password=false`，并给本组管理员发站内通知。每组已有 30 个待审核时再申请返回 409 `too_many_pending`；同一来源地址每小时 60 次，链接或表单校验未通过也占次数，超过时返回 429 和 `Retry-After` |

安全邮箱验证码为 6 位数字字符串，10 分钟有效，猜错 5 次作废，每个账号每分钟限发一次。发信未开启返回 409 `mail_off`，发送失败返回 502 `mail_failed`，限速返回 429。注册时通过邮件验证码的账号会记为已验证。

身份验证器按 [RFC 6238](https://www.rfc-editor.org/rfc/rfc6238.html) 使用 SHA-1、6 位数字和 30 秒周期，容许前后各一个周期，拒绝已经用过及更早的时间片。每次生成 10 个一次性恢复码，仅在生成时返回。新浏览器提醒默认开启，成功登录后用按账号签名的 HttpOnly Cookie 去重一年。此标记不影响二次验证。

`Me = {id, username, name, role, is_manager, is_approver, is_supervisor, is_superuser, group: {id, name} | null, email, phone, wechat, research_direction, identity, enrollment_year, must_change_password, avatar_url, needs_email, two_factor_enabled, ai_mode, codex_enabled, modules, notice}`（`is_supervisor` 为导师或管理员，`is_superuser` 为运维账号。每次上传改变 `avatar_url`，没有头像时为 `null`。`notice` 是运维发布的公告横幅 `{text, detail, at}`，没有时为 `null`）。`needs_email` 表示邮件服务已开启且本人尚未验证邮箱。`two_factor_enabled` 表示已开启身份验证器。

`modules` 是本组有效的业务功能名数组，`codex_enabled` 与其中的 `codex` 一致。仍须逐项检查角色、对象范围与个人授权。运维保存选择后，关闭功能的业务接口返回 403 `module_disabled`，AI 接口返回 404，本地推理密钥校验返回 401。原有精简部署在未自定义时保留旧接口权限和引用详情，菜单另受 `ai_mode` 限制。

`role`（基础角色）: `student` | `advisor` | `other`（其他：权限同学生，没有 `identity`，默认不用交周报，由运维设置）；`is_manager` 管理员、`is_approver` 终审人是可叠加的标签

## Phase AI `/api/ai/`

`ai_mode` 可为 `off`、`full`、`ai` 或 `ai-reports`。按课题组和入口开关限制访问。其余模式按现有登录、改密、在组和 CSRF 规则校验。本组管理员和导师可以管理成员用量，包含本人。所有内容及文件接口均限本人、当前组，其他人访问返回 404。暂停授权会阻止后续上传和发送，本人仍可读、删既有对话。

| 方法 | 相对路径 | 约定 |
|---|---|---|
| GET | `overview/` | `{enabled, configured, first_use, search, documents, history_days, usage, drafts}`。授权来自共同预算。`first_use` 含义同本地 Codex。未发送附件保留 24 小时 |
| GET | `usage/?month=YYYY-MM` | 本组管理员或导师按月查看网页请求统计，包括 `month, daily, members`，已转组成员不返回身份 |
| POST | `catalog/` | 已开通的成员获取本人的实时模型列表 `[{id,name,efforts}]`。网页对话按需启用内部凭证，查询名称时传 `{existing_only:true}` 只使用已有凭证，没有则返回空列表。读取目录不试问 |
| GET | `/api/codex/dashboard/` | 本组管理员或导师，不接受参数。返回 `{as_of, incomplete, to, members, accounts}`。members 按姓名列出在册成员，已离开的只列用过的人，每行 `{id, name, quota, days, hours, models, unpriced}`。quota 同成员概览，未设额度为 null。days、hours、models、unpriced、to 同下文的 `/api/codex/activity/`。incomplete 表示有成员的身份或用量无法核对，这些人不在 members 里。accounts 仅含匹配账号的套餐、状态、读取时间、5 小时及周窗口的已用比例、时间进度和重置时间。读不到用量时 members 和 to 为 null，读不到账号时 accounts 为 null。无网关地址、调用方或账号标识 |
| GET | `management/health/` | 本组管理员和导师查看全站选定模型的健康记录，只需开放网页或本地其中一项。与运维的 `GET ai/probes/` 共用快照，不含网关地址、凭证、账号、提示词和回答。要求 HTTPS，只读，不触发检测 |
| GET | `conversations/` | 分页 `{id, title, updated_at}`，最近发问排前 |
| GET / DELETE | `conversations/{id}/` | 详情带 `turns: [{id, question, answer, model, effort, state, sources, files, pictures}]`。files 是提问的附件，pictures 是回答里画的图，字段相同，都用 `files/{id}/` 读取。删除返回 204，一并删除附件，生成中返回 409 |
| POST | `files/` | multipart 字段 `file`，201 返回 `{id, name, pages, size, truncated}`。最多暂存 12 份，每份 8 MiB。AI 请求体上限为 9 MiB，超出返回 413。只收可解码且不超过 1600 万像素的静态 PNG 或 JPEG 图片。图片无效返回 400，原件和预览合计会使磁盘余量过低时返回 507。文档预览未配置或不可用时返回 503 |
| GET / DELETE | `files/{id}/` | 取原件，`?download=1` 强制下载，`?text=1` 取 `{text}`。仅未发附件能单独删除 |
| GET | `files/{id}/pages/{page}/` | JPEG，页码从 1 到 pages，最多前 12 页 |
| GET | `turns/{id}/word/` | 下载有正文的回答，格式为 DOCX |
| POST | `turns/{id}/stop/` | 仅本人可请求停止该轮生成。返回 `{stopped}`，已完成时为 false。请求生效后直到生成线程退出仍占用原有并发名额，等待结束帧后再重试 |
| POST | `send/` | `{request_id, conversation_id?, last_turn_id?, model, effort?, question, files?}`。追问须同时带会话和最后看到的轮次编号。上下文所需图片无法读取时，返回 404 `missing_image`，提示本人核对文件，不发给模型。发现新轮次时返回 409 `stale_conversation`，不发给模型，核对对话后再发。请求编号用 UUID，模型为网关完整标识，由 Magpie 判定访问权限。深度可留空，或使用目录提供的 none / minimal / low / medium / high / xhigh / max。问题至多 12000 字，至多 3 份附件，可用未发送的草稿或同一会话中失败、中断轮次的原件编号，按数组顺序提交，共 80000 字，每条会话最多 100 轮 |

成功的发送按行返回 `application/x-ndjson`。首行 `{conversation, turn}`，其后是若干 `{delta}`，画图时另有 `{drawing: true}`（开始画）和 `{picture}`（画好并已保存），结束行 `{state, error, sources: [{title, url}]}`。生成中为 running，收到停止请求为 stopping，结束后为 done / interrupted / failed。连接丢失应从历史核对。首帧未确认时，重发未改动的草稿沿用原请求编号。当前或历史上下文中的图片缺失返回 404，指出文件名，保留草稿且不扣次数。相同编号或本人并发返回 409，旧模式次数超额、站点忙或文档预览正忙返回 429，模型未配置返回 503。 统一模式下，网关返回 429 会通过流的结束行提示限流或额度不足。

统一模式下 `usage` 仅统计网页请求 `{requests, completed}`，金额以网关汇总为准。旧模式的`usage` 为空或 `{requests, completed, unmetered, input_tokens, cached_tokens, output_tokens}`。次数包括已受理但失败或中断的请求。缓存已包含在输入中。缺少输入或输出统计的次数计入 unmetered，合计只加已知值。

## 工作台 `/api/dashboard/`（主代理，集成阶段实现）

`GET /api/dashboard/` →

```json
{
  "my": {
    "draft_experiments": [ExperimentBrief],
    "draft_runs": [RunBrief],           // 本人的处理记录草稿
    "draft_purchases": [Purchase],      // 本人从没提交过的采购草稿（被退回的在 returned_purchases）
    "reimbursements_without_invoice": [Reimbursement],  // 本人待提交、还没有发票的报销
    "current_week_report": WeeklyReportBrief | null,
    "report_owed": false,              // 本人要交周报，本周还没交（旧草稿不算交）
    "upcoming_bookings": [Booking],     // 本人进行中和将来的预约，按开始时间
    "unreported_bookings": [Booking],   // 本人最近 14 天内结束、还没登记使用结果的"使用"类预约
    "returned_purchases": [Purchase],   // 本人被退回、还没重新提交的采购申请
    "tasks": [WorkbenchTask],           // 本人当前负责且未完成的项目任务，最多 20 条，截止日期早的在前
    "action_items": [MyActionItem],     // 本人未完成的组会行动项，截止日期近的在前，没有截止日期的在最后
    "borrowed_specimens": [BorrowedSpecimenReminder],  // 本人未还，到期日早的在前，无到期日在最后
    "borrowed_specimens_count": 0      // 真实总数，不限于预览
  },
  "supervisor": {                      // 仅导师、管理员、终审人，否则为 null
    "week_start": "2026-11-16",
    "missing_reports": [UserBrief],      // 只给导师，其余为 []
    "pending_reviews": [WeeklyReportBrief],  // 只给导师
    "purchases_to_review": [Purchase]  // 管理员：待初审；终审人：待终审（都不含自己的）
  },
  "overdue_tasks": 0,                  // 仅导师、管理员：本组项目里截止日期已过、还没完成的任务数
  "manager": {                         // 仅有管理员标签的人，否则为 null
    "pending_signups": [UserBrief],           // 待审核的注册申请
    "to_purchase": [Purchase],                // 本组已批准、还没采购
    "to_receive": [Purchase],                 // 本组已采购、还没到货
    "equipment_to_check": [EquipmentBrief],   // 状态为"待检查"的设备
    "low_stock": [Consumable],                // 库存低于安全库存的耗材
    "overdue_loans": [BorrowedSpecimenReminder + {borrower: UserBrief}],
    "overdue_loans_count": 0,
    "calibration_due": [EquipmentBrief + {calibration_due}],
    "calibration_due_count": 0
  }
}
```

每个直接位于 `my`、`supervisor`、`manager` 中的列表最多预览 20 条。每个列表同层都返回一个以列表名加 `_count` 命名的整数，表示当前权限和筛选条件下的完整总数。上例只列出其中三个。比如 `my.upcoming_bookings_count` 含全部进行中和将来的本人预约，`manager.low_stock_count` 按耗材品类计，`manager.expiring_batches_count` 按批次计。无结果返回空列表和总数 0。

`supervisor.week_start` 是已到截止日的最近一周，周六换周。未交名单 `supervisor.missing_reports` 同样限制为 20 人，完整名单从周报模块按 `week_start` 查。非导师的财务人员仍只收到空名单和总数 0。整个区块无权查看时仍返回 `null`。前端兼容旧服务端未给出总数的列表。
`BorrowedSpecimenReminder = {loan_id, specimen: SpecimenBrief, borrowed_at, due_date: date | null, overdue}`；不含缺陷参数。
逾期是到期日小于应用所在时区的当日且未归还。校准提醒包含到期日在当日后 30 天以内及已过期的非停用设备。

---

## 站内通知 `/api/notifications/`

只允许登录并已完成首次改密码的组内成员访问。查询只包括本人在当前组收到的、且仍符合必要角色的通知；其他账号的通知一律 404。无组运维账号不能访问。通知中的链接不改变原业务权限。

`SiteNotification = {id, title, body, link, created_at, read_at: datetime | null}`。标题为简要动作，不包含审批意见、设备故障描述、盲测参数等业务内容。

除了采购、退回、行动项等原有的，这些事也发通知（issue #48 N6），都在原来的事务里写，回滚就不发：

- 任务指派给你（指派给自己不发；改别的字段不重复发），正文是项目和任务名。
- 你被排进组会议程（新加进来的汇报人；自己排自己不发）。
- 学生交周报，或替换导师已经看过的，发给本组导师。
- 导师写了周报评语，发给学生。
- 报销被别人标为已到账或退回待提交，发给报销人。
- 管理员取消了你的设备预约。
- 耗材因一次领用、调整跌破安全库存时发给管理员；之后还在线下不再发，补货回到线上后再跌破才再发。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/notifications/?unread=1&module=` | 可分页；默认 20、最多 100；最新在前；省略 unread 返回全部。`module` 按链接分组：`projects` 项目、`research` 科研记录（实验、处理、数据集）、`reports` 周报组会、`lab` 设备耗材（设备、预约、试件、耗材）、`money` 采购经费、`members` 成员；不认识的值返回空列表 |
| GET | `/api/notifications/unread-count/` | `{count}` |
| POST | `/api/notifications/{id}/read/` | 幂等，返回更新后的通知 |
| POST | `/api/notifications/read-all/?module=…` | 标记当前用户在该模块所有页的未读通知，返回 `{updated}`。模块与列表相同。省略参数表示全部模块，传空值、重复或未知的模块均更新 0 条。全站角标仍计所有可见模块 |

---

## 成员 `/api/members/`（Agent A）

`Member`（本组成员可见的公开字段）：`{id, name, role, is_manager, is_approver, identity, enrollment_year, member_status, tags, research_direction, is_active, avatar_url}`（`avatar_url` 是同组可读取的头像地址，无头像为 `null`，换图后地址随之更新。`identity`：`teacher` 教师 / `postdoc` 博士后 / `phd` 博士生 / `master` 硕士生 / `undergraduate` 本科生 / `assistant` 科研助理，可为空串，要和 `role` 相符：`teacher` 只属于 `advisor`，`phd`、`master`、`undergraduate` 只属于 `student`，另两种都可以；成员和系统管理的写接口在请求带了 `role` 或 `identity` 而两者不符时返回 400，错误在 `identity` 上；`member_status`：`active` 在籍 / `graduated` 已毕业 / `disabled` 已停用，只有在籍能登录；`tags`：本组自由填写的词条，最多 10 个、每个 20 字）
`MemberDetail`（本组管理员/导师可见，本人看自己也返回）：在 `Member` 基础上增加 `{username, email, phone, wechat, must_change_password}`

查看者是管理员且目标是本组普通学生时，`MemberDetail` 另返回只读字段 `two_factor_enabled`。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/members/?search=&role=&identity=&flag=&tag=&year=&status=&is_active=` | 本组全员 | 只返回本组成员；可排序：`name`、`enrollment_year`；`flag`：`manager` / `approver`；不认识的筛选值返回空列表；`search` 匹配姓名、研究方向，管理员/导师另外匹配学号（学生看不到学号，也不能用搜索试探） |
| GET | `/api/members/{id}/` | 本组全员 | 外组成员 404 |
| GET | `/api/members/{id}/avatar/` | 本组全员 | 同组成员的头像图片，每次请求核对课题组。无头像、外组成员和待审核账号返回 404。只能在个人信息里更换本人的头像 |
| POST | `/api/members/` | 管理员 | `{username, name, identity?, enrollment_year?, tags?, email?, phone?, wechat?, research_direction?, password}` → 201 `MemberDetail`；新账号是学生、在籍（`role` 和两个标签只读，传了也忽略）；学号 / 工号已被任何账号使用 → 409 `conflict`（"这个学号 / 工号已经有账号在用"）；课题组强制为操作者所在组；`must_change_password=true`；密码按 Django 规则校验 |
| PATCH | `/api/members/{id}/` | 管理员 | 可改 `username, name, identity, enrollment_year, member_status, tags, phone, wechat, research_direction, is_active`（本组没有标签的学生、其他和自己；`role`、`is_manager`、`is_approver` 只读）；`username` 是登录名，用来改正注册时填错的学号，格式同新建，已被使用 → 409 `conflict`，改后用新登录名登录，记录不受影响；不可改课题组；管理员不能停用自己，停用会撤销该成员的网页会话 |
| POST | `/api/members/{id}/reset-password/` | 管理员 | `{password}` → 204，并置 `must_change_password=true` |
| POST | `/api/members/{id}/disable-two-factor/` | 管理员 | 仅本组普通学生。`{identity_checked: true, password, code?}` 验证操作人本人，已启用二次验证时需动态码或恢复码。成功 204，退出目标账号全部网页会话，记录操作并通知其已验证邮箱 |
| POST | `/api/members/{id}/manager/` | 终审人 | `{is_manager: bool}` → `MemberDetail`；本组任何成员（运维账号 404） |
| GET | `/api/members/export/?<同列表筛选>` | 导师、管理员 | 花名册 `.xlsx`（姓名、学号 / 工号、基础角色、管理员、终审人、身份、入学年份、状态、词条、邮箱、电话、研究方向），与列表筛选一致 |
| GET | `/api/members/signup/` | 管理员 | 返回本组的 `{code, version}`。码为空串表示关闭，版本只供比较本组链接状态 |
| POST | `/api/members/signup/` | 管理员 | `{open, version_seen}` → `{code, version}`。开启会生成新码并使旧码失效，关闭会清空码。带上读取时的版本，状态已变化返回 409 `signup_link_changed`，重新读取后再确认。兼容省略版本的旧客户端，省略时按原规则更新 |
| GET | `/api/members/pending/` | 管理员 | 本组待审核的申请 `[{id, username, name, email, date_joined}]`，不分页 |
| POST | `/api/members/approve/` | 管理员 | `{ids}`（1–100 个）→ `{count}`；只处理本组待审核的账号，其他编号忽略；通过后 `is_active=true`、`pending=false` |
| POST | `/api/members/reject/` | 管理员 | `{ids}` → `{count}`；锁住仍待审核的那几行再删除（从未登录过，没有数据），同时被别人通过的不删；同一学号可以重新申请 |

待审核的申请不是成员：成员列表、详情、修改都看不到它们（404），选人的地方也不接受。

不提供删除（离组用 `is_active=false`）。管理员只能修改、停用、重置**没有标签的学生和其他**账号（以及修改自己的资料），不能改任何人的基础角色和标签；导师、带标签的账号由运维在"系统管理 → 账号"里管理（终审人只能开关管理员标签），运维账号只在 `/admin/` 管理；对它们 PATCH / 重置密码返回 404。

管理命令：`python manage.py import_members <file.csv> --group <课题组名>`。CSV 列：`username,name,role,email,phone,research_direction`（UTF-8，可带 BOM；`role` 是 `student`、`advisor` 或 `other`，旧的 `manager` 按"学生 + 管理员"导入）。为每个新用户生成随机初始密码，`must_change_password=true`；已存在的用户名跳过并报告；结果（用户名, 初始密码）输出到 stdout 或 `--output` 指定的 CSV。

## 项目 `/api/projects/`（Agent A）

`Project = {id, name, leader: UserBrief, members: [UserBrief], stage, status, description, latest_log: ProjectLog | null, overdue_tasks, created_at, updated_at}`
`status`: `active` | `closed`；`overdue_tasks`：未完成、截止日期早于今天的任务数（与工作台同一口径；新建的响应里没有）
`ProjectLog = {id, date, content, author: UserBrief, created_at}`
`ProjectFile = {id, name, size, uploaded_by: UserBrief, url, created_at}`；`url` 为 `/api/project-files/{id}/file/`

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/projects/?status=&search=&mine=1&leader=&overdue=1` | 本组全员 | `mine=1` 只看自己是负责人或成员的项目；`leader` 负责人编号（不是数字时为空列表）；`overdue=1` 只看有逾期任务的项目 |
| POST | `/api/projects/` | 管理员/导师 | `{name, leader_id, member_ids, stage, status, description}`；负责人和成员必须是本组在籍成员；负责人自动计入成员；同组项目名唯一（409 `conflict`） |
| GET | `/api/projects/{id}/` | 本组全员 | |
| PATCH | `/api/projects/{id}/` | 管理员/导师/项目负责人 | 同 POST 字段；**只有管理员/导师能改 `leader_id`**，负责人提交 `leader_id` 变更 → 403 |
| GET | `/api/projects/{id}/logs/` | 本组全员 | 分页，按日期倒序 |
| POST | `/api/projects/{id}/logs/` | 管理员/导师/项目负责人/项目成员 | `{date, content}`，`author` 为当前用户；不在项目里的学生 403 |
| PATCH / DELETE | `/api/project-logs/{id}/` | 记录人/项目负责人/管理员/导师 | `{date?, content?}`；其他人 403，外组 404 |
| GET | `/api/projects/{id}/files/` | 本组全员 | 项目文件 / 阶段资料 `[ProjectFile]`，上传早的在前 |
| POST | `/api/projects/{id}/files/` | 管理员/导师/项目负责人/项目成员 | `multipart/form-data`：`file` → 201 `ProjectFile`；任意类型，单个不超过上传上限；不在项目里的学生 403 |
| GET | `/api/project-files/{id}/file/` | 本组全员 | 下载（PDF、图片在页面里打开） |
| DELETE | `/api/project-files/{id}/` | 上传人/项目负责人/管理员/导师 | 连同存储里的文件 |

不提供删除（结束用 `status=closed`）。

---

### 项目任务与里程碑

列表分页；截止日期早的在前，空日期最后，相同日期按编号。对象归属原项目，外组请求均 404。

| 方法 | 路径 | 权限和字段 |
|---|---|---|
| GET | `/api/projects/{id}/tasks/?status=&assignee=&milestone=` | 本组全员；可按状态、负责人编号、里程碑编号筛选 |
| POST | `/api/projects/{id}/tasks/` | 本项目现任成员、项目负责人、管理员或导师；`{title, description?, assignee_id?, status?, milestone_id?, due_date?}` |
| PATCH | `/api/tasks/{id}/` | 同 POST；只提交需要修改的字段，移动卡片使用 `{status}` |
| DELETE | `/api/tasks/{id}/` | 创建者、项目负责人、管理员或导师；同时删除任务修改历史 |
| GET | `/api/projects/{id}/milestones/` | 本组全员；含 `task_total` 和 `task_done` |
| POST | `/api/projects/{id}/milestones/` | 项目负责人、管理员或导师；`{title, due_date?, done?}` |
| PATCH / DELETE | `/api/milestones/{id}/` | 同 POST；删除后关联任务保留并解除关联 |

任务状态为 `todo`（待办，默认）、`doing`（进行中）或 `done`（完成）。负责人、里程碑、截止日期可为 `null`。任何操作者只能新分配本项目在籍成员（含项目负责人）；历史负责人离开项目、停用或转组后仍保留原姓名，返回 `assignee: {id, name, current: false}`。可以清除或改派；未提交 `assignee_id` 不影响原指派。不可关联同组另一项目的里程碑。任务返回 `milestone: {id, title} | null`、`created_by`（用户 ID）、最多 20 条近期修改记录 `history: [{actor, changes: {field: {before, after}}, created_at}]`；删除里程碑触发的解除关联也记入历史。里程碑的 `done_at` 是独立的人工完成时间，不会随计数自动改变。

工作台 `my.tasks` 返回 `{id, title, due_date, status, project: {id, name}}`，不含已离开项目、停用或转组后的旧指派。


## 数据集与文件（Agent C）

数据集是一条记录的一组文件：实验的原始数据（`Experiment.dataset`），处理记录的脚本文件和结果文件（`script_dataset` / `output_dataset`），都随记录创建，页面上不再单独新建数据集；早期单独登记的数据集在升级时并入记录（`research/migrations/0007`）。

`Dataset = {id, code, project: {id,name} | null, owner: UserBrief, name, kind, description, file_count, total_size, version, created_at, updated_at}`
`kind`: `raw` 原始数据 | `script` 脚本 | `result` 处理结果 | `other`
`DataFile = {id, dataset_id, name, size, sha256, uploaded_by: UserBrief, uploaded_at, download_url, preview_url, preview_kind, locked}`（`download_url` = `/api/files/{id}/download/`，`preview_url` = `/api/files/{id}/preview/`，`preview_kind`: `image` | `pdf` | `text` | `other`；`locked`：文件在某条已提交记录固定的版本里，不能再删，只在数据集的文件列表里给出，其余为 `false`）

下表的"数据范围"：本人 + 本组导师；数据集所属的实验或处理记录关联了项目并已提交时，该项目的当前成员（含负责人）也可读（`datasets/queries.py`）。本人和导师读全部文件；项目成员只读他看得到的已提交记录固定的版本里的文件，其余文件（提交后追加的、通过另一条草稿传进共用文件夹的）和没共享给他的版本码都是 404。`file_count`、`total_size`、`version` 也是看的人读得到的那些文件的数字，所以项目成员和本人看到的可能不同。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/datasets/?project=&kind=&owner=&search=` | 数据范围 | 可排序：`updated_at`（不再按 `total_size` 排：项目成员看到的大小是他读得到的文件的，和数据库里的合计不一样） |
| POST | `/api/datasets/` | 登录成员 | `{project_id（可空）, name, kind, description}`；`owner` = 当前用户；项目必须在本组。关闭项目时可以省略 `project_id` 或传 `null`，指定项目返回 403 `module_disabled` |
| GET | `/api/datasets/{id}/` | 数据范围 | |
| PATCH | `/api/datasets/{id}/` | 本人 | 只可改 `name, description` |
| DELETE | `/api/datasets/{id}/` | 本人 | 仅当没有文件、不是任何记录自己的文件、也未被实验/处理记录/周报引用；否则 409 `invalid_state`。记录自己的文件随记录删除 |
| GET | `/api/datasets/{id}/files/?version=` | 数据范围 | 不分页，按文件名排序；带 `version`（完整版本码）时只列该版本的文件，未知版本 404 |
| POST | `/api/datasets/{id}/files/` | 本人 | `multipart/form-data`：一个或多个 `file` 字段；可选 `sha256`（仅单文件时，客户端算好的校验值）；可选 `path`（仅单文件时，拖入的文件夹里的相对路径，如 `采集/ch1/data.csv`，作为文件名保存）。→ 201 `[DataFile]` |
| GET | `/api/datasets/{id}/download-zip/?version=` | 数据范围 | 整包下载 ZIP（支持可选 `version` 快照），带路径的文件放在对应文件夹里；空数据集 409 `empty_dataset`，总大小超限（默认 200 MB）413 `too_large_for_zip`，底层文件缺失 404 |
| GET | `/api/datasets/{id}/references/` | 数据范围 | 引用这批文件的可见记录：`{experiments: [ExperimentBrief], runs: [RunBrief & {roles}], reports: [{id, week_start, status, owner}]}`。`experiments` 含持有它的那条实验；引用这条实验的处理记录（`roles` 含 `input`）和周报也列出 |
| GET | `/api/files/{id}/` | 数据范围 | `DataFile` |
| DELETE | `/api/files/{id}/` | 本人 | 删掉传错的文件 → 204。文件在已提交记录固定的版本里 → 409 `invalid_state`；记录退回草稿后可以删 |
| GET | `/api/files/{id}/download/` | 数据范围 | 流式下载，`Content-Disposition: attachment`（文件名取路径的最后一段，用 RFC 5987 编码） |
| GET | `/api/files/{id}/preview/?raw=1` | 数据范围 | 安全在线预览：文本/CSV/代码返回 JSON（最多前 256 KB / 200 行，自动识别 UTF-8 / GB18030）；白名单图片（不含 SVG）与 PDF 带 `?raw=1` 内联返回并附 `nosniff` / CSP / `Cache-Control: private`；不支持类型带 `?raw=1` 返回 415 |

上传规则（前端每个文件单独发一个请求，以便显示单文件进度；接口仍支持一次多文件）：
- 同一数据集内已有同名文件、或同一请求内重名 → 409 `file_exists`，**整个请求不保存任何文件**。
- 提供了 `sha256` 且与服务器计算值不一致 → 400 `validation_error`（`errors.sha256`），不保存。
- 单文件超过 `MAX_UPLOAD_SIZE` → 413 `file_too_large`。
- 文件不能修改或覆盖。没被已提交记录固定的文件，本人可以删除，删除时一并去掉含它的、已没有记录固定的旧快照。
- 版本码 `version`（64 位十六进制，界面显示前 12 位）：数据集内所有文件按文件名排序，逐行拼接 `<文件 sha256>  <文件名>` 后再算 SHA256。文件相同则版本码相同。数据集可以一直追加文件；实验和处理记录**提交时**为引用的每个数据集记下当时的版本码和文件清单（退回草稿时清空，再次提交时重新记录）。改交压缩包以前的周报也记过，仍然有效。非草稿记录固定的版本里的文件不能删除。
- 文件名：不带 `path` 时只取 basename；带 `path` 时去掉空段、`.` 和 `..` 后用 `/` 连接，超过 255 字符或含 NUL 时 400。

## 实验与原始数据 `/api/experiments/`（Agent B）

实验和处理记录的 PATCH、POST 提交共用 `project_id_seen`。网页保存时发打开草稿时的项目 ID，提交时发上一次成功保存的项目 ID，无项目显式发 `null`。该字段仅核对原共享范围，不改关联。两次操作分别在记录行锁内核对，项目变化返回 409 `stale_project`，类型错误返回 400。保留旧客户端兼容，项目功能关闭时提交必须提供该字段，否则返回 409。

一条记录是一次采集：背景（项目、设备、试件、参数、步骤、现场照片）加这次的原始数据文件。

`Experiment = {id, code, project: {id,name} | null, owner: UserBrief, title, date, equipment_item: EquipmentBrief | null, equipment, specimen, specimen_items: [SpecimenBrief], params: object, steps, anomalies, dataset: DatasetBrief, datasets: [DatasetBrief], photos: [ExperimentPhoto], file_count, status, submitted_at, created_at, updated_at}`
- `dataset`：这条记录自己的原始数据，创建记录时一起建好；文件用上面的数据集接口上传、列出、删除。`file_count` 是它的文件里看的人读得到的个数（本人和导师是全部）。
- `datasets`：早期关联的数据集，只读展示（`dataset_ids` 仍可写，页面不再使用）。
- `DatasetBrief = {id, code, name, kind}`；内嵌在实验、处理记录、旧周报里的数据集另有 `version`（提交时记下的版本码，草稿和旧记录为 `null`）和 `changed`（看的人读得到提交之后追加的文件；项目成员读不到的追加不算）。
- `ExperimentPhoto = {id, name, size, uploaded_by: UserBrief, url, created_at}`（`url` = `/api/experiment-photos/{id}/file/`，图片内联打开，带 `sandbox` CSP）。

`status`: `draft` | `submitted`

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/experiments/?project=&status=&owner=&equipment_item=&specimen=&search=` | 科研记录范围 | 本人的，本组导师看全组；另加自己是当前成员或负责人的项目里**已提交**的记录（`core.permissions.scope_research`）。`equipment_item` / `specimen`：用了这台设备 / 这件台账试件的记录。可排序：`date`、`updated_at` |
| POST | `/api/experiments/` | 登录成员 | `{project_id（可空）, title, date, equipment_item_id, equipment, specimen, specimen_item_ids, params, steps, anomalies}` → 草稿，同时建好 `dataset` |
| GET | `/api/experiments/{id}/` | 科研记录范围 | |
| PATCH | `/api/experiments/{id}/` | 本人，且为草稿 | 已提交时 409 `invalid_state`；改项目时它的原始数据跟着改 |
| DELETE | `/api/experiments/{id}/` | 本人，且为草稿 | 原始数据文件和照片一起删除。被处理记录或周报引用、原始数据还被别的记录引用、或有文件被已提交记录固定时 409 `invalid_state` |
| POST | `/api/experiments/{id}/submit/` | 本人 | 草稿 → 已提交；校验必填：`title, date`；固定 `dataset` 和 `datasets` 的版本；返回 `Experiment` |
| POST | `/api/experiments/{id}/return/` | 本组导师 | `{reason}`（必填）→ 已提交 → 草稿；返回 `Experiment`。给本人发站内通知"实验记录被退回"，正文是记录名称和原因（处理记录同样，"数据处理记录被退回"） |
| GET | `/api/experiments/{id}/history/` | 科研记录范围 | `[HistoryEntry]` |
| POST | `/api/experiments/{id}/photos/` | 本人，且为草稿 | `multipart/form-data` 的 `file`：JPG、JPEG、PNG、WebP、GIF，不超过 20 MB → 201 `ExperimentPhoto`；已提交 409 `invalid_state` |
| GET | `/api/experiment-photos/{id}/file/` | 能看到这条实验的人 | 照片 |
| DELETE | `/api/experiment-photos/{id}/` | 实验的本人，且为草稿 | 已提交 409 `invalid_state` |

新建页可带 `?project=<id>&equipment=<id>&date=YYYY-MM-DD` 预填（例如登记完设备使用后"去记本次实验"）。

校验：`project_id` 可空，填了必须是本组项目；`equipment_item_id`（可为 `null`）必须是本组台账里的设备；`specimen_item_ids` 必须是本组的台账试件（`SpecimenBrief = {id, code, name, status}`，不带缺陷参数）；`dataset_ids` 必须是**记录所有者本人**的数据集；`params` 必须是 JSON 对象。`equipment` 是自由文本的"设备说明"，`specimen` 是"试件说明"。

## 数据处理 `/api/runs/`（Agent B）

`ProcessingRun = {id, code, project: {id,name} | null, owner: UserBrief, title, experiments: [CitedExperiment], inputs: [DatasetBrief], script_dataset: DatasetBrief, script_repo, script_commit, script_path, method, method_version, params: object, environment, output_dataset: DatasetBrief, conclusion, status, submitted_at, created_at, updated_at}`
- `experiments`：引用的原始数据，`CitedExperiment = {id, code, title, status, owner: UserBrief, dataset_id, datasets: DatasetBrief[], version, changed}`（`version` / `changed` 指那条实验的原始数据，提交时固定；`datasets` 是那条实验早期关联的数据集，各带这条处理记录固定的 `version` / `changed`）。
- `inputs`：早期引用的输入数据集，只读展示（`input_ids` 仍可写，页面不再使用）。
- `script_dataset` / `output_dataset`：这条记录的脚本文件和结果文件，创建时一起建好，在本页上传。
- `method`：软件/方法说明（用 Origin、Excel、仪器软件处理时写清楚做了什么）。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/runs/?project=&status=&owner=&search=` | 科研记录范围 | 同实验。可排序：`updated_at` |
| POST | `/api/runs/` | 登录成员 | `{project_id（可空）, title, experiment_ids, script_dataset_id（可选，复制记录时传原记录的，共用已上传的脚本）, script_repo, script_commit, script_path, method, method_version, params, environment, conclusion}` → 草稿，缺的脚本、结果数据集一起建好 |
| GET / PATCH / DELETE | `/api/runs/{id}/` | 同实验 | PATCH 不能把 `script_dataset_id` / `output_dataset_id` 设为 `null`。DELETE 时只被这条记录用的脚本、结果文件一起删除，和复制出来的记录共用的保留 |
| POST | `/api/runs/{id}/submit/` | 本人 | 可复现性校验：至少引用 1 条原始数据（`experiments` 或早期的 `inputs`），引用的实验都还看得到（被退回的队友记录不行）；算法三选一：上传了脚本文件、`script_repo`+`script_commit`、或 `method`；上传了结果文件或写了 `conclusion`。`environment` 选填。不满足 → 400，`errors` 的键为 `experiments`、`script`（git 只填了一半时为 `script_repo` / `script_commit`）、`results`。创建/修改时的校验错误用写入字段名（`experiment_ids` 等） |
| POST | `/api/runs/{id}/return/` | 本组导师 | `{reason}` |
| GET | `/api/runs/{id}/history/` | 科研记录范围 | |

校验：`experiment_ids` 必须是请求人看得到的实验（自己的，或项目里共享给自己的已提交记录），其他 id 与不存在的一样返回 400；引用的数据集必须属于记录所有者；`script_dataset` 的 `kind` 必须是 `script`，`output_dataset` 的 `kind` 必须是 `result`。

## 周报 `/api/reports/`

每人每周交一个压缩包，传完即已提交（[笔记](../.agents/notes/implemented/feature/2026-12-24-weekly-report-package.md)）。`week_start` 是周一，周六截止。学生不能再写文字、关联记录或传附图，旧周报里的这些内容只读。

`WeeklyReport = {id, owner: UserBrief, week_start, status, submitted_at, package: ReportPackage | null, feedback: [Feedback], goals, done, findings, next_plan, experiments: [ExperimentBrief], datasets: [DatasetBrief], runs: [RunBrief], files: [ReportFile], created_at, updated_at}`
`ReportPackage = {id, name, size, uploaded_at, kept_until, available, direction, number, notes: [string], ppt, preview, pages, topics: [string]}`。读单份周报时另有 `files: [{name, size}]`，最多 1000 条
`ReportFile = {id, name, size, uploaded_by: UserBrief, url, created_at}`；`url` 为 `/api/report-files/{id}/file/`
`WeeklyReportBrief = {id, owner: UserBrief, week_start, status, submitted_at}`
`ExperimentBrief = {id, code, title, status}`；`RunBrief = {id, code, title, status}`
`Feedback = {id, author: UserBrief, content, created_at}`。旧的「已阅」可能没有文字
`Reporter = {id, name, role, identity, required}`

- `status`: `draft`（只有旧草稿） | `submitted` | `reviewed`。`submitted_at` 是第一次提交的时间，替换压缩包不变，晚于周六即为迟交。
- `preview`: `waiting` 等待转换 | `ready` 可以翻看 | `failed` 无法预览 | `none` 没有 PPT。
- `available` 表示压缩包还在，`kept_until` 是最后一天。`ppt` 是能单独下载时的文件名，否则为空。
- `number`（第几周）和 `direction` 取自包内文件夹名和压缩包文件名，只作显示。`topics` 取自 PPT 首页。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/reports/?owner=&week_start=&status=&search=` | 个人数据范围 | `search` 匹配学生姓名、压缩包文件名和旧周报正文；可排序：`week_start`、`submitted_at` |
| GET | `/api/reports/{id}/` | 个人数据范围 | |
| POST | `/api/reports/package/` | 登录成员，导师 403 | `multipart/form-data`：`file`、`week_start`（周一，不能是还没开始的周）→ 201 `WeeklyReport`。同一周再传即替换，重新变成 `submitted`。以前的周随时可以补交 |
| GET | `/api/reports/owed/?owner=` | 登录成员 | `{required, weeks: [date], template}`：是否要交、哪几周没交（新的在前）、本组模板的文件名（没有时为空）。只有导师能用 `owner` 查本组别人，其他人 404 |
| GET | `/api/reports/digest/?week_start=` | 本组导师 | `{week_start, reports: [WeeklyReport], missing: [UserBrief], unread: [{week_start, count}]}`，不含草稿。`unread` 是每一周还有几份没看。缺省为已到截止日的最近一周 |
| POST | `/api/reports/{id}/read/` | 本组导师 | `{package}`：看到的压缩包 `id`，没有压缩包时为 `null`。记为已阅。学生刚替换过返回 409 `replaced` |
| POST | `/api/reports/{id}/feedback/` | 本组导师 | `{content, package}`，`content` 必填。保存评语并通知学生，平台启用邮件时另发一封，已阅后还能再写。`package` 同 `read/`，和现在的压缩包一致时才记为已阅 |
| POST | `/api/reports/remind-missing/` | 本组导师 | `{week_start?}`（缺省同 `digest`）：给该周未交的人发站内通知“请提交 <周六> 的周报”，平台启用邮件时再密送一封；同一人、同一周一天只提醒一次 → `{reminded, already}` |
| GET / PATCH | `/api/reports/reporters/` | 本组导师 | 本组在籍的学生和「其他」→ `[Reporter]`。`PATCH` 只交改动过的 `[{id, required}]`，返回完整名单。勾上的人从当周算起 |
| GET / POST | `/api/reports/template/` | 读：登录成员；写：supervisor | 下载或更换本组的周报模板。`POST` 为 `multipart/form-data` 的 `file`，至多 50 MB → `{template}`。没有模板时 404 |
| GET | `/api/report-packages/{id}/pages/{n}/` | 个人数据范围 | JPEG。`0` 是卡片上的图，页码从 1 到 `pages` |
| GET | `/api/report-packages/{id}/package/`、`/ppt/` | 个人数据范围 | 下载压缩包、其中的 PPT。满 15 天删除后 404 |
| GET | `/api/report-files/{id}/file/` | 个人数据范围 | 旧周报的附件 |

压缩包收 zip、7z 和 rar，按文件内容认，至多 1 GB，超过 413。格式不对、有密码、不完整、是分卷中的一个或文件太多时 400，原因在 `file` 字段。没有 PPT、没有 `01_周报` 文件夹、PPT 与别的周相同或文件超过 1000 个时照收，提示写在 `notes`。读 7z 和 rar 需要文档预览容器，它没有运行或一直在读别的压缩包时 503 `preview_unavailable`，zip 不受影响。

草稿不能批阅，409 `invalid_state`。自己的周报自己不能批阅，403。状态变化与评语写入在同一事务中。

---

## 设备 `/api/equipment/`（第二期）

`EquipmentBrief = {id, code, name, status}`
`Equipment = {id, code, name, model, category, location, custodian: UserBrief | null, status, in_use, purchase_date, calibration_due, notes, purchase: PurchaseRef | null, created_at, updated_at}`
`status`: `available` 可用 | `needs_check` 待检查 | `repair` 维修 | `retired` 停用；`in_use`（只读）：当前时间落在某个未取消的预约里

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/equipment/?status=&search=&calibration_within=30&category=&location=&custodian=&idle=1` | 本组全员 | `search` 匹配编号、名称、型号、类别、存放位置；`idle=1` 现在没有进行中的预约；可排序：`code`、`calibration_due`；`calibration_within` 为 0 至 3650 的整数，包含已过期、不含停用和无到期日，按到期日再按 ID 排序；无效值 400 |
| POST | `/api/equipment/` | 管理员 | `{code, name, model, category, location, custodian_id, status, purchase_date, calibration_due, notes, purchase_id}`；`code` 组内唯一（409 `conflict`）；保管人必须是本组在籍成员；`purchase_id` 只能选本组已到货的采购申请 |
| GET | `/api/equipment/{id}/` | 本组全员 | `Equipment` 加 `recent_usage: [Booking]`：已开始、未取消的"使用"类预约，最近 20 条，含使用登记 |
| PATCH | `/api/equipment/{id}/` | 管理员 | 同 POST 字段，只提交要改的字段；没提交的字段保留数据库里的最新值（在行锁下重读，不会把并发的"待检查"写回成旧值）。提交 `status` 时必须同时提交 `status_seen`（打开编辑框时看到的状态，缺了 400）；锁下的当前状态既不是 `status_seen` 也不是新状态时 → 409 `stale_status` |
| GET | `/api/equipment/{id}/history/` | 本组全员 | `[HistoryEntry]`；登记异常引起的状态变化，`reason` 写明登记人和说明 |

不提供删除（报废用 `status=retired`）。

## 预约与使用登记 `/api/bookings/`（第二期）

`Booking = {id, equipment: EquipmentBrief, user: UserBrief, project: {id,name} | null, kind, start_at, end_at, purpose, cancelled_at, planned_end_at, report: UsageReport | null, created_at}`（`planned_end_at`：提前结束过的预约原定的结束时间，`end_at` 是实际结束；没有提前结束为 `null`）
`kind`: `use` 使用 | `maintenance` 维护
`UsageReport = {condition, description, photo_url, reported_at}`；`condition`: `normal` | `abnormal`；`photo_url` 为 `/api/bookings/{id}/photo/` 或 `null`

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/bookings/?from=&to=&equipment=&mine=1` | 本组全员 | **不分页**。`from`、`to` 必填（ISO 8601），范围大于 0 且不超过 62 天；返回与 `[from, to)` 重叠的未取消预约，按开始时间排序 |
| GET | `/api/bookings/all/?mine=1&pending=1&reportable=1&equipment=&project=&from=&to=` | 本组全员 | 预约页的列表视图：未取消的预约，分页，开始时间新的在前，不受 62 天限制。`pending=1` 待登记：已结束、14 天内、还没有使用登记的使用预约（和工作台"待登记使用"一样）；`reportable=1` 还包括已经开始、正在进行的；`from`、`to` 按北京时间的开始日期（`YYYY-MM-DD`，含）筛选，格式不对 400 |
| POST | `/api/bookings/` | 本组全员 | `{equipment_id, kind, start_at, end_at, project_id?, purpose?}` → 201 `Booking`。规则见下 |
| GET | `/api/bookings/{id}/` | 本组全员 | |
| POST | `/api/bookings/{id}/cancel/` | 本人（尚未开始）或管理员 | → `Booking`；已取消、已登记使用结果 → 409 `invalid_state`；本人取消已开始的预约 → 409；取消别人的 → 403 |
| POST | `/api/bookings/{id}/end-now/` | 预约人或管理员 | 提前结束正在进行的使用预约 → `Booking`：`end_at` 改成现在（整分钟，至少比开始晚 1 分钟，不会比原来晚），原来的结束时间记在 `planned_end_at`，之后的时间别人马上能约。维护预约、已取消、还没开始、已经结束或已经提前结束过 → 409 `invalid_state`；别人的 → 403 |
| POST | `/api/bookings/{id}/report/` | 预约人 | `multipart/form-data`：`condition`、`description`、可选 `photo` → 201 `Booking`。规则见下 |
| GET | `/api/bookings/{id}/photo/` | 本组全员 | 照片原图（`Content-Disposition: inline`），没有照片 → 404 |

新建预约：
- `end_at` 必须晚于 `start_at`（400，`errors.end_at`）；`start_at` 最多比当前早 5 分钟（400，`errors.start_at`）。
- `kind=use` 一次最长 7 天，超过 400（`errors.end_at`）；`kind=maintenance` 不限时长。
- `kind=maintenance` 只有管理员能建（403），不受设备状态限制。
- `kind=use` 只能约状态为 `available` 的设备，否则 409 `invalid_state`。
- 与同一设备未取消的预约时段重叠 → 409 `conflict`。由数据库排他约束保证，并发提交也只有一个成功。`[)` 区间：结束时刻等于下一个的开始时刻不算重叠。
- 不提供修改，改时间就取消后重约。

使用登记：
- 只能登记 `kind=use`、未取消、已经开始的预约，每个预约一次；不满足 → 409 `invalid_state`。
- `condition=abnormal` 时 `description` 必填（400）。照片只收 `.jpg .jpeg .png .webp`，不超过 10 MB（400，`errors.photo`）。
- 登记异常时，设备如果是 `available` 就改为 `needs_check`（记入修改历史）；此后不能新建"使用"类预约，已有预约保留，由管理员决定是否取消。
- 启用了邮件（系统管理）时，提交成功后给本组有邮箱的在籍管理员发邮件；发送失败只记日志和"最近一次发送失败"，不影响登记。

## 耗材 `/api/consumables/`（第二期）

`Consumable = {id, name, spec, unit, category, location, safety_stock, stock, stock_version, low, notes, created_at, updated_at}`；`stock`（只读）为全部流水之和，`low` = `stock < safety_stock`
`StockTxn = {id, kind, quantity, handler: UserBrief, project: {id,name} | null, purchase: PurchaseRef | null, note, created_at}`
`kind`: `in` 入库 | `out` 领用 | `return` 退回 | `adjust` 盘点调整；`quantity` 带符号（领用为负）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/consumables/?search=&low=1&category=&location=` | 本组全员 | `search` 匹配名称、规格、分类、存放位置；`low=1` 只列低于安全库存的；可排序：`name`、`stock`、`nearest_expiry_on`（还有库存的批次里最早的有效期） |
| POST | `/api/consumables/` | 管理员 | `{name, spec, unit, category?, location, safety_stock, notes}`（`category` 分类，自由填写）；(name, spec) 组内唯一（409 `conflict`） |
| GET | `/api/consumables/{id}/` | 本组全员 | |
| PATCH | `/api/consumables/{id}/` | 管理员 | 同 POST 字段 |
| GET | `/api/consumables/{id}/txns/` | 本组全员 | 分页，最新在前 |
| GET | `/api/stock-txns/?consumable=&kind=&handler=&project=&from=&to=` | 本组全员 | 全组所有耗材的流水（总账），分页，最新在前；每条是 `StockTxn` 加 `consumable: {id, name, spec, unit}`。导师、管理员看全组，其他人只看自己经手的。`from`、`to` 按日期（`YYYY-MM-DD`，含，本地时间），格式不对 400；`kind` 不认识返回空列表 |
| GET | `/api/stock-txns/export/?<同上>` | 本组全员 | 同样范围和筛选的 `.xlsx`（时间、耗材、规格、类型、批号、数量、单位、经手人、项目、采购申请、备注） |
| POST | `/api/consumables/{id}/txns/` | 见说明 | `{kind, quantity, project_id?, purchase_id?, note?}`（`purchase_id` 只用于入库，只能选本组已到货的采购申请，其他类型带了 400） → 201 `StockTxn`。`in`、`adjust` 只限管理员（403）；`out`、`return` 本组全员，经手人为当前用户。`in`/`out`/`return` 的 `quantity` 传正整数，`adjust` 传实际与账面之差（不能为 0）。结果库存小于 0 → 400（`errors.quantity`："库存不足：当前 N 单位"） |

不提供删除；流水不可修改，记错用一笔盘点调整纠正。Django admin 的流水内联也只读，禁止新增/编辑/删除，写流水统一通过上述加锁 API。

`stock_version`（只读）为该耗材最新流水 id，空账本为 0；与 `stock` 在同一查询中读取。`adjust` 必须另传 `stock_version_seen`（打开盘点时看到的版本，非负整数）；缺少/非法返回 400。锁内版本已变则返回 409 `stale_stock`，即使库存先减后增回到原值也拒绝，且不新增流水。客户端必须刷新并重新核对，不能自动重发旧差额。普通 `in/out/return` 无版本要求。旧客户端缺少版本的盘点将安全失败，前后端须同步更新。

---

## 试样与标准件 `/api/specimens/`

`Specimen = {id, code, name, kind, material, dimensions, location, custodian: UserBrief | null, status, defects_public, defects: [Defect] | null, current_loan: Loan | null, latest_return_photo?: {loan_id, url, location, note, returned_at, returned_by} | null, notes, created_at, updated_at}`
`kind`: `standard` 标准试块 | `reference` 对比试块 | `sample` 试样 | `other` 其他；`status`: `available` 可用 | `damaged` 损坏 | `retired` 停用。"借出"不是状态，看 `current_loan`。`latest_return_photo` 仅详情/修改响应返回。
`Defect = {id, kind, size_mm, depth_mm, position, note}`，`kind`: `fbh` 平底孔 | `sdh` 横通孔 | `notch` 刻槽 | `crack` 裂纹 | `delamination` 分层 | `other`；`size_mm`、`depth_mm` 是两位小数的字符串或 `null`
`Loan = {id, borrower: UserBrief, project: {id,name} | null, purpose, due_date, borrowed_at, returned_at, returned_by: UserBrief | null, return_note, return_location, return_photo_url: string | null}`

**缺陷参数可能是盲测的真值**：`defects_public` 为 `false` 时，学生拿到的 `defects` 是 `null`（不是空列表，也不给个数）；管理员和导师总能看到。搜索不匹配缺陷字段。修改历史只记"修改了缺陷参数"，不记数值。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/specimens/?search=&kind=&status=&on_loan=1&mine=1&overdue=1&material=&location=&defects_public=` | 本组全员 | `search` 匹配编号、名称、材料、存放位置；`defects_public` 为 `1` / `0`；可排序：`code`；`on_loan=1` 借出未还的；`mine=1` 我借出未还的；`overdue=1` 借用已逾期（按应用时区）且未归还；可叠加 |
| POST | `/api/specimens/` | 管理员 | `{code, name, kind, material, dimensions, location, custodian_id, status, defects_public, notes, defects: [{kind, size_mm, depth_mm, position, note}]}`；编号组内唯一（409） |
| GET | `/api/specimens/{id}/` | 本组全员 | |
| PATCH | `/api/specimens/{id}/` | 管理员 | 同 POST 字段；带 `defects` 时整份替换 |
| GET | `/api/specimens/{id}/history/` | 本组全员 | `[HistoryEntry]` |
| GET | `/api/specimens/{id}/loans/` | 本组全员 | 分页，最新在前 |
| GET | `/api/specimen-loans/?project=&specimen=&open=1` | 本组全员 | 本组所有试件的借用，分页，借出时间新的在前；每条多一个 `specimen: {id, code, name}`（不含缺陷参数）；`open=1` 只看没还的。项目详情的"资产"用它 |
| POST | `/api/specimens/{id}/borrow/` | 本组全员 | `{project_id?, purpose?, due_date?}` → 201 `Loan`，借用人是当前用户。状态不是"可用" → 409 `not_available`；已借出 → 409 `on_loan`（同一试件同时只有一条未归还的借用，数据库约束） |
| POST | `/api/specimens/{id}/return/` | 借用人或管理员 | JSON 或 `multipart/form-data`：`{loan_id_seen, note?, return_location?, photo?}` → `Loan`；`loan_id_seen` 为打开归还弹窗时的借用 id（必填正整数）；`photo` 可选（JPG/PNG/WebP，≤ 10 MB）；填了 `return_location` 时同步更新试件的 `location`；当前借用不同 → 409 `stale_loan`；没借出 → 409 `not_on_loan`；别人借的 → 403 |
| GET | `/api/specimens/{id}/loans/{loan_id}/photo/` | 本组全员 | 内联返回该条归还照片；无照片或外组 → 404 |

不提供删除；不再使用的改为"停用"。

---

## 采购与报销（第三期）

金额一律是两位小数的字符串（`"1200.00"`，人民币元），由后端用 `Decimal` 计算，前端只做显示。

### 经费来源 `/api/funds/`

`FundBrief = {id, code, name, active}`；`Fund = FundBrief + {owner: UserBrief | null, notes, created_at, updated_at}`

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/funds/?active=1&search=&owner=` | 本组全员 | 填单时要选，所以组内公开；`search` 匹配经费号、名称 |
| POST | `/api/funds/` | 管理员 | `{code, name, owner_id?, active, notes}`；`code` 组内唯一（409 `conflict`） |
| PATCH | `/api/funds/{id}/` | 管理员 | 同 POST 字段 |

不提供删除：停用（`active=false`）后不能在新的采购、报销里选择，旧单据照常显示。

### 采购申请 `/api/purchases/`

`PurchaseRef = {id, code}`（设备、入库流水里内嵌这个，组内公开，不暴露申请人和用途）
`PurchaseBrief = PurchaseRef + {owner: UserBrief, purpose, status}`
`Purchase = PurchaseBrief + {fund: FundBrief | null, items: [PurchaseItem], total, returned, submitted_at, created_at, updated_at}`
`PurchaseDetail = Purchase + {approvals: [Approval], attachments: [Attachment], linked_equipment: [{id, code, name}], linked_stock: [{id, consumable, quantity, created_at}]}`
`PurchaseItem = {id, name, spec, quantity, unit_price, subtotal, link}`（`subtotal`、`total` 只读，现算）。`quantity` 为 1～1 000 000；明细合计超过 9 999 999 999.99 元时 400，错误在 `errors.items`（字符串列表）
`Approval = {id, stage, reviewer: UserBrief, verdict, comment, total, created_at}`；`stage`: `initial` 初审 | `final` 终审；`verdict`: `approve` 通过 | `return` 退回修改；`total` 是审批人当时看到的合计
`status`: `draft` 草稿 | `pending_initial` 待初审 | `pending_final` 待终审 | `approved` 已批准 | `purchased` 已采购 | `arrived` 已到货
`returned`（只读）：草稿，并且最近一次提交是被退回的（撤回不算）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/purchases/?status=&mine=1&todo=1&returned=1&search=&fund=&owner=` | 个人数据范围 | 本人 + 本组管理员、终审人；`todo=1` 只列等当前用户审批的（管理员：待初审；终审人：待终审；都不含自己的）；`returned=1` 只列被退回、还没重新提交的，`returned=0` 只列没被退回的（工作台"采购草稿"的全部）；`search` 匹配用途、品名、申请人或编号；可排序：`submitted_at`、`total_amount`（合计） |
| POST | `/api/purchases/` | 本组全员 | `{purpose, fund_id?, items?: [{name, spec?, quantity, unit_price, link?}]}` → 201 `PurchaseDetail`（草稿）。`fund_id` 只能选本组可用的经费 |
| GET | `/api/purchases/export/?<同列表>` | 个人数据范围 | 与列表同样的范围、筛选、搜索和排序的 `.xlsx`（编号、申请人、经费号、经费名称、用途、明细、合计、状态、提交时间） |
| GET | `/api/purchases/{id}/` | 个人数据范围 | `PurchaseDetail` |
| PATCH | `/api/purchases/{id}/` | 见说明 | 草稿：本人。已批准、已采购：本人或管理员。审批中 → 409 `invalid_state`（先撤回）；已到货 → 409。`items` 整体替换。已批准后品名、数量或单价有变化 → 回到待初审（管理员的申请回到待终审），审批记录保留，修改历史的 `reason` 写明改前改后；改后的整单要通过和提交时一样的检查（至少 1 条明细、合计大于 0 等），否则 400，这次修改不生效 |
| DELETE | `/api/purchases/{id}/` | 本人 | 只能删从未提交过的草稿，否则 409；有报销关联这张草稿时 409 `in_use` |
| POST | `/api/purchases/{id}/submit/` | 本人 | 草稿 → 待初审；管理员本人的申请 → 待终审。用途、经费来源、至少 1 条明细、合计大于 0，缺了 400；经费已停用 400 |
| POST | `/api/purchases/{id}/withdraw/` | 本人 | 审批中 → 草稿 |
| POST | `/api/purchases/{id}/review/` | 见说明 | `{verdict, comment, status_seen, total_seen, submitted_seen}`。初审只能管理员、终审只能终审人，都不能审自己的（403）；组里有别的终审人时，做过这次初审的人不能终审（403）。退回必须写意见（400）。`submitted_seen` 必填，为详情的 `submitted_at`（缺失、null 或格式错误 → 400）；锁下的状态、合计或提交时间与 `status_seen`、`total_seen`、`submitted_seen` 不同 → 409 `stale`；状态不需要审批 → 409 `invalid_state`。初审通过 → 待终审（终审人本人的申请、组里没有别的终审人时直接已批准）；终审通过 → 已批准；退回 → 草稿 |
| POST | `/api/purchases/{id}/purchased/` | 管理员 | 已批准 → 已采购，否则 409 |
| POST | `/api/purchases/{id}/arrived/` | 管理员 | 已采购 → 已到货，否则 409 |
| POST | `/api/purchases/{id}/attachments/` | 本人或管理员 | `multipart/form-data`：`file`、`kind`（`quote` 报价单 \| `invoice` 发票 \| `other`）→ 201 `Attachment` |
| GET | `/api/purchases/{id}/history/` | 个人数据范围 | `[HistoryEntry]`；审批、撤回、改明细都写 `reason` |

每一步状态变化都先锁住这张单再检查状态。启用了邮件时，提交后通知本组管理员，初审通过后通知导师，退回、终审通过、到货后通知申请人；发送失败只记日志。

### 附件 `/api/attachments/`

`Attachment = {id, kind, name, size, uploaded_by: UserBrief, url, created_at}`；`url` 为 `/api/attachments/{id}/file/`

- 只收 `.pdf .jpg .jpeg .png`，单个不超过 20 MB（400，`errors.file`）。存储名由服务器生成，`name` 保留原文件名。
- `GET /api/attachments/{id}/file/`：能看到所属采购申请或报销的人可以下载（inline），否则 404。这个和组会附件、知识库、成果全文等下载接口一样：`Cache-Control: private`；PDF 和图片在浏览器里直接打开，带 `Content-Security-Policy`（PDF `default-src 'none'; frame-ancestors 'self'`，图片 `default-src 'none'; sandbox`），其他类型一律作为附件下载。
- `DELETE /api/attachments/{id}/`：上传人或管理员。采购申请：草稿可删；待初审、待终审 409；之后只能删最近一次审批之后上传的附件，否则 409（"审批人已经看过这份附件"）。报销：只有待提交可删，否则 409。

### 报销 `/api/reimbursements/`

`Reimbursement = {id, code, owner: UserBrief, fund: FundBrief, purchase: PurchaseBrief | null, category, amount, occurred_on, description, status, submitted_at, paid_at, attachments: [Attachment], created_at, updated_at}`
`category`: `equipment` 设备 | `consumable` 耗材 | `travel` 差旅 | `ai_tool` AI 工具 | `other` 其他
`status`: `pending` 待提交 | `submitted` 已交财务 | `paid` 已到账

网页在修改单据、单笔和批量流转时都带上打开单据或加载列表时的版本，服务端锁行后再核对。为兼容旧客户端，省略 `updated_at_seen` 时沿用原校验。附件增删不改变报销字段版本，交财务仍须有发票。

列表、统计、导出共用这些过滤参数：`status`、`category`、`fund`、`owner`、`month`（`YYYY-MM`）、`from` / `to`（`YYYY-MM-DD`，按发生日期）、`no_invoice=1`（还没有发票类附件）。非法值 400。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/reimbursements/?…` | 个人数据范围 | 分页；另有 `search`（说明、报销人姓名或编号），统计和导出也认它；可排序：`occurred_on`、`amount` |
| POST | `/api/reimbursements/` | 本组全员 | `{fund_id, category, amount, occurred_on, description?, purchase_id?}`；`amount` 大于 0；`purchase_id` 只能是报销人自己的采购申请 |
| GET | `/api/reimbursements/{id}/` | 个人数据范围 | |
| PATCH / DELETE | `/api/reimbursements/{id}/` | 本人或管理员 | 只有待提交可以改、删，否则 409。PATCH 可以带 `updated_at_seen`（页面打开时的 `updated_at` 原文），不一致返回 409 `stale`。使用返回的 `updated_at` 做下一步操作 |
| POST | `/api/reimbursements/batch-advance/` | 本人或管理员 | `{ids: [1–100 个], status: submitted \| paid}`，可以另带 `updated_at_seen` 对象，键为每个 ID 的十进制字符串，值为各自的 `updated_at`。提供时键必须和去重后的 IDs 完全对应，缺项、多项或时间格式错误返回 400。版本不符的单据列入 `failed`。几笔一起交财务或标到账（标到账只限管理员，否则 403）。每笔单独锁行、单独检查（发票、状态、是不是自己的），做不了的不影响其他笔 → `{done: [id], failed: [{id, code, reason}]}`；看不到的那笔 `reason` 是"不存在或无权查看" |
| POST | `/api/reimbursements/{id}/advance/` | 本人或管理员 | `{status}`，可以另带 `updated_at_seen`，不一致时返回 409 `stale`，需要重新核对。待提交 → 已交财务（必须已有发票类附件，400 `errors.attachments`）→ 已到账；已交财务 → 待提交只限管理员（403），修改历史记下退回人。其他变化 409 |
| POST | `/api/reimbursements/{id}/attachments/` | 本人或管理员 | 同采购申请；只有待提交可以上传，否则 409 `invalid_state` |
| GET | `/api/reimbursements/{id}/history/` | 个人数据范围 | |
| GET | `/api/reimbursements/stats/?by=&…` | 管理员、终审人 | `by`: `fund` \| `category`（默认）\| `owner` \| `month`。→ `{by, rows: [{key, label, count, total}], count, total}`，合计由数据库按同样条件求和 |
| GET | `/api/reimbursements/export/?by=&…` | 管理员、终审人 | `.xlsx`：工作表"汇总"（按 `by` 分组，最后一行合计）和"明细" |
| POST | `/api/reimbursements/remind-finance/` | 管理员 | 给课题组的财务邮箱发一封"已交财务、尚未到账"的清单 → `{sent, to}`（`sent=0` 表示没有待到账的报销，没有发）。没设财务邮箱或平台没启用邮件 → 409 `not_configured`；SMTP 失败 → 502 `mail_failed` |
| GET / PATCH | `/api/reimbursements/finance-email/` | 管理员 | 本组的财务邮箱 `{finance_email}`；PATCH 同样的结构，空字符串表示不设 |

每周提醒由管理命令 `python manage.py send_finance_reminder` 发送，见 README"生产式部署"。

---

## 知识库、组会、成果（第四期）

三块都是组内公开数据：本组全员可看，外组 404。上传文件的存储名由服务器生成，`name` 保留原文件名；下载时 PDF 和图片 inline，其他类型 attachment。

### 知识库 `/api/docs/`

`DocVersion = {id, number, name, size, sha256, note, uploaded_by: UserBrief, url, created_at}`；`url` 为 `/api/docs/{id}/versions/{number}/file/`
`Doc = {id, title, category, equipment: EquipmentBrief | null, tags: [string], description, author: UserBrief, latest: DocVersion | null, created_at, updated_at}`；`DocDetail = Doc + {versions: [DocVersion]}`（新版本在前）
`category`: `sdk` 设备 SDK | `manual` 使用手册 | `experience` 调试经验 | `procedure` 操作规范 | `template` 代码模板

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/docs/?search=&category=&equipment=&tag=` | 本组全员 | 分页 `Doc`；`search` 按子串匹配标题、说明、标签、设备编号和设备名；可排序：`updated_at` |
| POST | `/api/docs/` | 本组全员 | `{title, category, equipment_id?, tags?, description?}` → 201 `DocDetail`；标签最多 10 个，每个不超过 30 字 |
| GET | `/api/docs/{id}/` | 本组全员 | `DocDetail` |
| PATCH | `/api/docs/{id}/` | 作者或管理员 | 接受 POST 字段的子集，未提交的元数据保持不变。无权限返回 403 |
| DELETE | `/api/docs/{id}/` | 管理员 | 连同所有版本的文件一起删 |
| POST | `/api/docs/{id}/versions/` | 作者或管理员 | `multipart/form-data`：`file`、`note?` → 201 `DocVersion`。任意类型，单个不超过上传上限（2 GB）。旧版本保留，版本号逐一递增；同时上传撞号 409 |
| GET | `/api/docs/{id}/versions/{number}/file/` | 本组全员 | 下载这一版 |
| GET | `/api/docs/{id}/history/` | 本组全员 | `[HistoryEntry]`；上传新版本不算字段修改，不写历史 |

### 组会 `/api/meetings/`

`AgendaItem = {id, presenter: UserBrief, topic}`；`ActionItem = {id, owner: UserBrief, content, due_date, done_at, carried_to: {id, date} | null}`（`due_date` 可空；`carried_to`：新组会带入了这一条，它算完成）；`MyActionItem = ActionItem + {meeting: {id, date, title}}`
`MeetingFile = {id, name, size, uploaded_by: UserBrief, url, created_at}`；`url` 为 `/api/meeting-files/{id}/file/`
`Meeting = {id, date, time, location, title, recorder: UserBrief | null, minutes, agenda: [AgendaItem], actions: [ActionItem], files: [MeetingFile], created_by: UserBrief, created_at, updated_at}`；`time` 为 `HH:MM` 或 `null`，`location` 是地点或会议号

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/meetings/?search=&before=` | 本组全员 | 分页，日期新的在前；`search` 匹配标题、纪要、议程的汇报内容和汇报人姓名；`before=YYYY-MM-DD` 只列这一天及以前的（新建组会带入事项时取它之前的最后一场），格式不对 400 |
| POST | `/api/meetings/` | 导师或管理员 | `{date, time?, location?, title?, recorder_id?, minutes?, agenda?: [{presenter_id, topic}], actions?: [{owner_id, content, due_date?, carried_from?}]}` → 201；`recorder_id` 是本组成员（含已离组的，不含待审核）；`carried_from` 是更早组会里一条未完成的行动项（本组），保存后它记为完成、`carried_to` 指向这场，负责人不再收到"新的行动项"通知；新的那条记住它从哪条带入。不是本组的、已不存在、已完成或已转入别处的 → 409 `invalid_state`；同一条带入两次、或来源组会的日期晚于这场 → 400 |
| GET | `/api/meetings/{id}/` | 本组全员 | |
| PATCH | `/api/meetings/{id}/` | 导师或管理员；本场记录人只能改 `minutes`、`actions` | 记录人带了别的字段 403；`agenda` 整体替换；`actions` 按 `id` 更新已有项、没有 `id` 的新增、没列出的删除，已有项的 `done_at` 保留；`id` 不属于这次组会、已有项带 `carried_from` → 400；改 `date` 后早于带入来源的组会、或晚于转入去的组会 → 400。删掉的是带入的那条时，原来那条恢复成未完成；删掉的那条已经转入后面的组会 → 409 `invalid_state` |
| DELETE | `/api/meetings/{id}/` | 管理员 | 连同附件文件一起删；带入这场的事项，原来那条恢复成未完成；有事项已转入后面的组会 → 409 `invalid_state` |
| POST | `/api/meetings/{id}/files/` | 议程里的汇报人、导师或管理员 | `multipart/form-data`：`file` → 201 `MeetingFile`；任意类型，单个不超过上传上限 |
| GET | `/api/meeting-files/{id}/file/` | 本组全员 | 下载 |
| DELETE | `/api/meeting-files/{id}/` | 上传人、导师或管理员 | |
| GET | `/api/action-items/?open=1&overdue=1&owner=` | 本组全员 | 本组所有组会的行动项 `MyActionItem`，分页；`open=1` 未完成、`open=0` 已完成（含已转入新组会的）；`overdue=1` 未完成且截止日期已过；按截止日期（没有的在后）、组会日期倒序 |
| POST | `/api/action-items/{id}/done/` | 负责人、导师或管理员 | `{done}` → `ActionItem`；`done=true` 记下完成时间，`false` 清空 |
| GET | `/api/meetings/{id}/history/` | 本组全员 | |

### 成果 `/api/achievements/`

`Achievement = {id, type, title, authors, members: [UserBrief], venue, date, status, link, fulltext_name, fulltext_url, notes, created_by: UserBrief, created_at, updated_at}`；写入时用 `member_ids`。`authors` 是按署名顺序的文本（含外单位），`members` 是署名里的本组成员。
`type` 与可用的 `status`：`paper` 论文（`submitted` 投稿中 \| `accepted` 已录用 \| `published` 已发表）、`patent` 专利（`filed` 申请中 \| `granted` 已授权）、`award` 获奖（`awarded`）、`software` 软著（`registered`）。类型与状态不匹配 400。

列表和导出共用过滤参数：`type`、`status`（可逗号分隔多个，如 `accepted,published`）、`year`（按 `date` 的年份）、`member`、`search`（标题、作者、出处）、`has_fulltext`（`1` 有全文 / `0` 没有）。非法值 400。可排序：`date`。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/achievements/?…` | 本组全员 | 分页，日期新的在前 |
| POST | `/api/achievements/` | 本组全员 | 同 `Achievement` 的可写字段 → 201 |
| PATCH | `/api/achievements/{id}/` | 登记人、署名的本组成员或管理员 | 否则 403 |
| DELETE | `/api/achievements/{id}/` | 管理员 | 连同全文一起删 |
| GET / POST / DELETE | `/api/achievements/{id}/fulltext/` | 读：本组全员；写：同 PATCH | POST `multipart/form-data` 的 `file`：只收 PDF，单个不超过 50 MB；替换时旧文件在提交后删除。没有全文时 GET 404 |
| GET | `/api/achievements/export/?…` | 本组全员 | 默认下载 `.xlsx`。加 `files=1` 返回 `成果清单与全文-<日期>.zip`，清单“全文”列指向 `全文/<序号>-<标题>.pdf`。筛选结果中可用 PDF 合计超过 200 MB 时返回 413 `too_large_for_zip`（Django 设置 `ACHIEVEMENT_ZIP_MAX_BYTES` 可调），不限制单独下载的 Excel。清点时已缺失的标记“文件缺失”，打包时才消失的返回 404，可重试 |
| GET | `/api/achievements/{id}/history/` | 本组全员 | |

---

## 本地 Codex

`Me` 增加只读字段 `codex_enabled`。只向试点组开放，默认关闭。除电脑认领、撤销自身授权和鉴权子请求外，使用本站会话、改密检查与 CSRF 保护。正式站须用 HTTPS。仅开放网页时，仍可使用成员概览和额度接口。

| 方法 | 路径 | 约定 |
|---|---|---|
| GET | `/api/codex/usage/` | 网页或本地入口已开、本人已获授权。只接受 day（YYYY-MM-DD，网关时区的一天，不填为近 30 天）、model（网关完整模型名）和 page（1 起，每页 20）。只列网关实际转发的调用，含上游失败，不含网关直接拒绝的请求。返回 quota、models、count、tokens、cost、unpriced、trend、results。trend 只在给出 day 时有，含 labels 和逐时的 points（calls、cost、tokens），与合计同受 model 筛选，覆盖全部页，当天只到当前小时。未给 day、无记录或分时数据无法核对时为 null。results 每项含 time、model、ok、first（首响）、text（首段文字）、duration（均为毫秒）、input、output、cache_read、cache_write、cost、effort、web、fast。只有网关的 tier_sent 等于 priority 时 fast 为真，金额按网关账单原值显示。缓存与普通输入分列。未知费用或未测延迟为空。身份不能从参数指定，网关归属无法核实时拒绝返回 |
| GET | `/api/codex/activity/` | 本人近一年的用量，条件同上，不接受参数。返回 `{to, days, hours, models, unpriced}`。to 是网关时区的今天。days 是从 52 周前的周一到 to 有用量的日子 `[{date, tokens, cost}]`。hours 是今天 0 点到当前小时，每小时一项。models 是近 30 天各模型的 `[{model, tokens, cost}]`，读不到或对不上时为 null。unpriced 是这段时间里网关没有价格、费用计为零的调用数。首次使用前为空记录。每日或今天的用量与网关总量对不上时返回 503 |
| GET | `/api/codex/overview/` | `{available, windows, handoff, members}`。管理员或导师可看本组在册成员，其余人仅看本人。行含 id、name、active、revision、quota、enabled、issued、needs_refresh、usage、sync_pending、operator_required、missing、reset_at。仅本人另有 suffix、issued_at。usage 为空或 today / month / total 三项，各含 calls 和 cost（估算美元，缺失为 null）。重建后仅统计 reset_at 之后的用量 |
| PATCH | `/api/codex/members/{id}/` | 管理员或导师设本组成员 `{revision, quota: {period, amount}, recover?}`，或 `{revision, enabled:false}` 暂停并撤销密钥。revision 原样回传，新授权为 null。两种请求可附 `batch`（批量操作共用 UUID，仅关联同一操作人、本组、同类操作的日志）。冲突返回 409 `grant_changed`。批量操作逐项提交，各自独立生效。响应 `{synced}`，false 表示本站已暂停。首次保存正额度先创建只读调用方。恢复后若有用量归属待核对，全站返回 operator_required，正额度保存返回 409。单人 operator_required 表示恢复备份或创建、停用、更新授权的结果不明，须由运维先离线核对网关。网关必须先读回上一笔未确认的额度，期间可暂停，保存正额度会返回 409。只有网关确认原记录缺失时才能显式传 recover 为 true 并指定正额度，重建将断开旧用量关联 |
| POST | `/api/codex/members/{id}/reset/` | 本组管理员或导师重置一人当前周或月的已用金额。提交 `{revision, window, batch?}`，分别原样回传 overview 中的 revision 和 reset_window。批量重置逐人请求，使用同一 UUID 关联本次操作日志。授权、本期起止或已用金额有变化时返回 409，网关不支持时返回 503。返回 `{synced:true}` 表示已确认，`{synced:false}` 表示结果待核对，保留原访问权限，禁止自动重试。不接受成员列表、密钥或新上限 |
| POST | `/api/codex/key/` | 本人领取。已有密钥时须提交 `{replace:true}`，未确认返回 409。201 返回 `{key}`，后续 GET 不再显示完整密钥。换钥保留网关用量，失败时需先核对额度和账号组。签发前在事务内重新核对模块和授权 |
| DELETE | `/api/codex/key/` | 本人立即撤销本地密钥，返回 `{synced:true}`。网页和成员预算保留 |
| GET | `/api/codex/assistant/` | 本地入口已开放的成员下载后端镜像自带的通用 PhaseCodex.exe，不含站点信息和凭据，不发放密钥。程序缺失、为空或超过 4 MiB 时返回 404 |
| POST | `/codex/v1/responses` | 由 Nginx 接收，Bearer 个人密钥。内部鉴权子请求校验凭证及当前组。有效为 204，凭证失效或没有本地权限为 401。异机转发每个进程限 4 条并发，已满时返回 429 和 `Retry-After: 2`，不访问网关。指定账号组时，转发前还要向网关核对调用方、模型、额度及账号组。缺少提供商、与签发范围不符或无法核实时返回 403，所有模型都暂停转发，恢复后可重试。只转发授权后的 Responses 请求，不开放管理接口 |
| POST | `/codex/v1/images/generations`、`/codex/v1/images/edits`、`/codex/v1/alpha/search` | Codex 画图、改图和联网搜索。不带密钥返回 401，助手据此判断站点是否支持。鉴权、额度、账号组、32 MiB 上限和异机并发与上一行相同，返回网关的 JSON。`/codex/v1/` 下的其他地址一律 404 |
| GET | `/codex/v1/responses` | 同机 HTTPS 入口。带 `X-Phase-Probe: responses-v1` 的无凭据检查在站点支持时返回 204 和 `X-Phase-Transport: responses-v1`，不调用网关。WebSocket 升级使用 Bearer 个人密钥，接受单条不超过 32 MiB 的文本消息。站点不支持时升级返回 426，Codex 在本次会话改用 POST |

`quota` 为空或 `{period, amount, used, reset, since?}`。`period` 为 `week` 或 `month`。`amount` 是 0.01 到 99999999.99 美元，最多两位小数。`used` 为本期估算金额，`reset` 是下次刷新时间，不可用时为 null。手动重置当期另有 `since`，表示这次开始重新计量的时间。重置只改变进度，保留历史账单、原上限、下次重置时间和重建日期 `reset_at`。

仅管理员或导师的 overview 可能返回 `reset_window: {start, end, used}`。起止时间含时区，金额为美元。单个周或月费用窗口已确认且有消费时才提供。若重置请求可能已生效，原计量窗口显示 `reset_pending: true`，不提供重置入口。刷新后以网关当前计量起点为准。

本组已开放 AI 且成员在籍、审核通过，无本组授权记录时默认启用每月 10 美元。概览显示 `enabled: true`、`revision: null`，个人用量为零。查询不创建调用方。已存在的授权记录始终优先，停用或恢复待核对时不会重新开通。管理员可在首次使用前提交空版本号调整或停用。首次使用后再修改需带最新版本号。

网页读取对话模型、提问、上传附件或设备首次领取密钥时按需创建同一个网关调用方。设备刷新仅更换随机的 Phase 密钥。网关内部凭证加密保存，管理、领用、统计接口不返回。Phase 不写网关模型名单。

网页概览和本地成员记录的 `first_use` 默认为空字符串。`retry` 允许成员重试开通，先核对原调用方和每月 10 美元上限。`review` 需运维先核对该成员。开通结果未确认时可返回 `first_use_pending` 或 `first_use_review`。其他额度或凭证写入结果不明时仍阻止重领，需运维离线核对。

同机 POST 由 Nginx 只把凭证交给 Django 检查，通过仅供内部子请求使用的 `/_internal/codex/check/` 取得上游授权，正文直接转到私网 Magpie。只有子请求能使用 `X-Phase-Authorization` 响应头，公开 API 不交换凭证。选择异机后，Nginx 按鉴权响应中的固定内部路由转给 `POST /api/codex/relay/`。后者重新校验个人密钥和账号组，按保存的地址验证公网 IP 与 TLS，流式发送和返回，不记录正文。仅允许 HTTPS、长度不超过 32 MiB 的请求。内部路径均禁止外部直接调用。同一站点切换网关地址或账号组后，原密钥不再通过新策略检查。

仅同机的 WebSocket 由内部中继连接私网 Magpie 的固定 Responses 入口。握手和每条客户端消息均重新检查授权。无效密钥拒绝握手，已连接时撤销授权以 1008 关闭。站点不跟随网关重定向，不缓存、拼接或重放历史。禁用或使用异机网关时该 GET 入口不提供支持标志。

### MCP 服务

成员让自己电脑上的 Codex、Claude Code、Cursor 等 AI 客户端以本人身份使用 Phase（笔记：[工具](../.agents/notes/implemented/feature/2026-12-24-agent-access.md)、[授权](../.agents/notes/implemented/feature/2026-12-24-agent-oauth.md)）。功能键 `agent`。网页会话的接口在功能未开放时和对运维账号返回 404 `module_disabled`，没改初始密码时返回 403 `password_change_required`。功能关闭后 `/api/mcp` 返回 401。只接受 HTTPS，开发环境除外。

网页会话访问，相对路径在 `/api/agent/` 下：

| 方法 | 相对路径 | 约定 |
|---|---|---|
| GET | `connections/` | 本人授权过的客户端 `[{id, client, system, created_at, seen_at}]` |
| DELETE | `connections/{id}/` | 断开，204。它的访问令牌、续期令牌和文件令牌同时失效。别人的 404 |
| GET | `authorize/?<客户端给浏览器的参数>` | 授权页用。返回 `{client}`，即客户端的名字。参数不对 400 |
| GET | `skills/` | 组内 skill `[{id, name, description, version, files, updated_at, author}]`，`files` 是其他文件的个数 |
| POST | `skills/` | 管理员。`multipart`：`name`（`phase-` 开头，小写字母、数字和连字符，至多 64 字）、`description`（至多 1024 字）、`text`（说明书，至多 20 万字）、可选 `file`（其他文件的 zip，至多 512 个、解开 50 MB）。201 返回详情。组里已有同名 409 `name_taken` |
| GET、DELETE | `skills/{id}/` | 详情：上面的字段，另有 `text`、`files: [{name, size}]`、`versions: [{number, description, created_at, author}]`。删除限管理员，连同全部版本 |
| POST | `skills/{id}/versions/` | 管理员。`description`、`text`、可选 `file` 发布新版本，没有 `file` 时沿用上一版的其他文件。或 `{restore: 版本号}`，把那一版再发一次 |
| POST | `authorize/?<同上>` | `{allow}`，只有 `true` 算同意。返回 `{redirect}`，浏览器要去的地址（`register/` 收下的那种），带 `code` 或 `error=access_denied`，以及 `state` 和 `iss` |

客户端访问，不带 Cookie。授权按 MCP 规范 2025-11-25，错误是 OAuth 的格式 `{error, error_description?}`：

| 方法 | 路径 | 约定 |
|---|---|---|
| GET | `/.well-known/oauth-protected-resource`，后面可带 `/api/mcp` | 资源地址和授权服务器 |
| GET | `/.well-known/oauth-authorization-server` | 各接口的地址。只支持授权码、PKCE `S256` 和不带密钥的客户端。授权页是 `/authorize` |
| POST | `/api/agent/register/` | JSON `{client_name, redirect_uris}`。返回地址只收 `http://` 加 `127.0.0.1`、`localhost` 或 `[::1]`，端口不限，以及 `cursor://anysphere.cursor-mcp/oauth/callback`。其他地址去掉，剩下的要有 1 至 5 个，否则 400 `invalid_redirect_uri`。201 返回 `client_id` 和收下的 `redirect_uris`。不写数据库 |
| POST | `/api/agent/token/` | 表单。`grant_type=authorization_code` 带 `code, client_id, redirect_uri, code_verifier`，授权码 60 秒内用一次。`grant_type=refresh_token` 带 `refresh_token, client_id`。返回 `{access_token, token_type, expires_in, refresh_token}`，访问令牌 1 小时，续期令牌每次换新。失败 400 `invalid_grant` |
| POST | `/api/agent/revoke/` | 表单 `token`，两种令牌都行，整次授权随之失效。总是 200 |
| POST | `/api/mcp`，末尾可带 `/` | MCP，`Authorization: Bearer <访问令牌>`。每次一条 JSON-RPC 消息，回一个 JSON，无会话。支持 `2025-11-25` 和 `2025-06-18` 的 `initialize`、`ping`、`tools/list`、`tools/call`。令牌失效 401，`WWW-Authenticate` 指出说明文件，带 `Origin` 头 403，GET 和 DELETE 405 |
| GET | `/api/agent/files/week/` | 文件令牌。返回 curl 配置，逐个下载这一周的压缩包 |
| GET | `/api/agent/files/packages/{id}/`、`files/template/` | 文件令牌。压缩包、周报模板的原件 |
| GET | `/api/agent/files/skill/` | 文件令牌。组内 skill 某一版的全部文件，`.tar.gz` |
| POST | `/api/agent/files/weekly-report/` | 文件令牌，`multipart` 的 `week_start` 和 `file`。成功返回纯文本「已提交」。周次和令牌不一致 400，这一周的压缩包在签发后变过 409 `replaced` |

文件令牌由工具签发，放在同一个 `Authorization` 头里，2 小时有效，只对签发时写明的文件和周次有用。

工具列表按功能开关和成员角色生成，写在 `backend/agent_access/tools/`。工具转调本文件里的现有接口，权限、校验、通知和修改历史与网页相同，只返回写明的字段。每人每分钟 60 次调用，其中写入最多 10 次。操作没有成功时返回 `isError: true` 和原来的提示。`initialize` 的 `instructions` 带有[组内 skill](../.agents/notes/implemented/feature/2026-12-29-group-skills.md) 的名单。

### 本人设备和远程连接

`handoff` 表示当前课题组开放远程。以下相对路径均在 `/api/codex/handoffs/` 下。本人还需具备本地入口，无须持有个人模型密钥或金额额度。只有助手的 `claim/` 改用独立 Bearer 凭证。详见[远程连接](codex-handoff.md)。

| 方法 | 相对路径 | 约定 |
|---|---|---|
| POST | 根路径 | `{label, owner, challenge}`。名称 1 至 32 字，owner 为当前用户整数编号，challenge 为助手一次性凭证的 SHA-256 小写十六进制摘要。201 返回 `{id}`。重复授权或账号变化返回 409 |
| POST | `claim/` | 助手以一次性凭证认领，两分钟内有效。等待时 202，首次成功返回 `{id, member, label, token, key}`。token 用于设备连接，key 仅保护此设备消息 |
| DELETE | `claim/` | 助手以设备 token 撤销自身授权，204 |
| GET | 根路径 | 本人已连通过的设备 `[{id, label, seen_at, online}]`，离线仍可见 |
| PATCH | `{id}/` | `{label}` 修改设备名，成功返回该设备 |
| DELETE | `{id}/` | 本人撤销，204。不能取消已交给电脑执行的操作 |
| POST | `{id}/connect/` | 本人获取 `{ticket, key}`。ticket 绑定当前登录会话与设备，一次有效，30 秒过期 |

WSS 路径为 `/ws/codex/{id}/`，首帧须在 5 秒内发送。4403 表示授权无效，4404 表示设备离线。

- 无 Cookie 和 Origin 的电脑端发 `{desktop: token}`，收到 `{ready:true}`。同源且已登录的浏览器发 `{ticket}`，收到 `{ready:true, viewer}`。每个浏览器连接有独立、随机的 22 字符标识。
- 浏览器发 `{command}`，中继补上 `viewer` 再转发。电脑发 `{viewer, snapshot}`，中继只向对应窗口发 `{snapshot}`。窗口断开后中继通知电脑 `{left: viewer}`，不缓存历史或重放指令。
- 本机账号变化或本机订阅断开时，助手保留设备连接，向对应窗口发送内容为 `{kind: "reconnect", retry}` 的加密快照并拒绝旧窗口指令。同一账号收到 `account/updated` 且原因为 `workspaceRoutingReady` 时保留本机订阅。其他账号通知立即清空原内容，首次立即续接，连续自动续接至少间隔 4 秒。本机连接异常时 `retry` 为真，网页等 4 秒再试。站点连接用过 10 秒以上才断开的，网页立即重试一次，之后每 4 秒一次。重连用新票据，只恢复列表和原选择，不重发操作。站点撤权仍按 4403 处理。
- 双方使用 AES-256-GCM，附加认证数据为 `设备UUID/viewer/command` 或 `设备UUID/viewer/snapshot`。按随机 12 字节 IV、密文、16 字节认证标签拼接后转无填充 Base64URL。单帧上限 96 KiB，大页分段独立加密，按序重组，单条消息最多 4 MiB。
- 电脑用 `list`、`more` 分页返回列表或搜索结果。列表按最近一次活动排序。`more` 带 `project` 时补取这个项目较早的对话，不影响翻页位置。`open`、`earlier` 按对话读取消息。操作绑定窗口、当前选择、状态版本和 20 秒有效期，审批另核对请求编号及内容。电脑不接收网页指定的任意路径或 App Server 方法。
- `pin`、`unpin`、`archive`、`delete` 成功后，助手在返回的 `catalog` 中用 `managed` 带回本次请求编号。其他列表的 `managed` 为空串。归档或删除获本机确认后才向正在查看的窗口发布 `unavailable`。读取本机连续失败三次，或对话在电脑上归档、删除时，也发布 `unavailable`。超时或断线只核对列表，不重发操作。
- 允许读取原件时，轮次可带 `files: [{id, name}]`。标识只在当前电脑的任务内有效，name 是用于展示的相对路径。浏览器点击后发 `file`，带选择编号、文件标识 `file`、字节位置 `offset` 和上一批返回的 `version`。助手每批重新核对，单个文件上限 20 MiB。加密快照 `{kind: "file", request, selection, offset, total, version, more, data}` 的 data 是至多 48000 字节的 Base64，每批最多 4 帧，more 表示本批还有后续帧。接收方按序核对版本及总长度，未收齐再请求下一批。关闭、切换和断线均不重发。
- 桌面版的输出引用由电脑在回答中转换为 `{role: "attachment", text, ref?}`。`ref` 只能引用同一轮 `files` 的标识。未完成、未授权或超出范围时只返回名称和 `note`。网页不根据名称匹配其他文件。
- 本机可提供 DOCX、XLSX 等工作目录内的原件。工作簿不产生文本补丁。缩略图、工作表和缩放状态只在浏览器中生成，不增加中继消息。
- 原件描述的 `refs` 列出本轮回答中指向该文件的本地链接（最多 16 条），点击后只按文件编号读取。原件描述可带 `change: {id, added, removed}`。在同一 `file` 请求中另带 `change` 编号和 `offset: 0` 只返回已记录的改动，一帧，`version` 为改动编号。助手只保留本任务最近 64 份不超过 24000 字节的文本补丁，失效则报错。操作步骤可带状态 `status`、毫秒数 `durationMs` 和退出码 `exitCode`。引用作为问题正文的一部分发送，不改变授权或正文长度上限。
- 远程消息中 `role: "step"` 的 `activity` 可以是 `command`、`image`、`file`、`search` 或 `tool`。`detail` 是本机提取的操作摘要。进行中的命令由 `item/started` 补足，在本轮历史返回对应条目后去重。图片与文件操作的 `ref` 只能指向本轮已允许的原件。审批请求另行核对，不复用摘要。
- 网页连续 10 秒没有收到消息且没有等待中的指令时可发 `ping`，电脑用同一编号回 `error`。8 秒内没有任何消息就重连。旧助手不认识这条指令，同样回 `error`。
- 轮次可带 `error`，是助手写好的失败原因，不含 Codex 的原文。`role: "step"` 且带 `omitted` 的条目代替一轮中间省略的若干项。
- `task.retrying` 为 `network` 或 `service`，表示任务仍在运行，但 Codex 连不上模型服务。`task.occupied` 为真表示对话在另一个 Codex 进程里打开，只作提示，能否接续以发送结果为准。`task.approval.child` 为真表示请求来自这条对话的子任务。
- `task.question` 是 Codex 的提问 `{id, title, text, items: [{id, header, text, options}]}`，状态为 `attention`。网页发 `answer`，带 `approval` 编号和 `answers: {问题编号: 文字}`，每个问题都要有回答。`decline` 表示跳过或拒绝。`items` 为空时只能拒绝。
- `task.maxText` 是这个助手接受的最长正文，缺省为 800。轮次的 `ms` 是处理用时。`view` 消息的 `now` 是电脑当前时间，用来推算已运行多久。
- 网页在 `open`、`new`、`list`、`more` 里带 `patches: true` 时，电脑可以只发变化。`view` 带 `patch: {id, from, items, at?, grown?, turn?}` 时 `task.latest` 为空，网页取已有的同一轮，保留前 `from` 项，把 `grown` 接到第 `from` 项长度为 `at` 的文字后面，再接上 `items`。`turn` 是有变化时的其他字段。编号、位置或长度对不上就重新 `open`。
- `catalog` 带 `partial: true` 时只含有变化的行，按编号合并。`removed` 是不再显示的编号，`unpinned` 是取消置顶的编号，`whole` 表示合并后就是完整的列表，没有 `space` 表示项目没有变化。
- 列表的 `space` 含这台电脑的项目、默认文件夹标识和创建能力。全局 `new` 使用设备默认位置。项目内新建另传 `project`，助手在选择和首次发送时核对项目和目录。`createProject` 用本次请求编号作为幂等键，可传名称、目录标识和作为来源的历史对话编号。验证归属并从 Codex 回读成功后，列表的 `created` 返回请求编号和项目标识。设备断开不重发。
- `space.projects` 按本地桌面顺序返回 `key, name`，新版助手另带 `pinned`、`order` 和首个工作目录 `path`（未绑定时为空串）。置顶的项目和对话共用 `order`，按桌面版的顺序混排。`space.fill` 为真时支持按项目补取。列表行带 `older` 表示它是提前补取的，和前后对话之间还有没加载的记录。路径只供展示和复制，选择仍用本机核对的 `key`。首次列表可补充置顶和项目中的旧对话，沿用当前账号可见范围和原分页游标，网页按电脑及对话编号去重。
- `task.access` 返回当前权限 `current`、可选项 `options` 和限制原因 `reason`。新对话首次 `start` 可带 `access`，已有空闲对话用 `access` 操作。值限 `read`、`ask`、`review`、`full`，最后一项还需 `confirmed: true`。助手检查本地授权、内置权限清单、策略和沙箱，核对实际结果。网页不能传审批策略或写入目录。缺少权限选择时新任务按只读启动，既有任务保留原设置。
- 支持选模型的助手随首屏及清单变化发送 `models`，每项包含 id、name、efforts、defaultEffort、fast 和 isDefault。快照的 `task.settings` 给出当前 model、effort 和 serviceTier。未加载的历史可能暂缺 serviceTier。只展示电脑返回的可见模型，不转发原始配置。
- 已有对话用 `settings` 改下一轮的模型、强度和 Fast。正式发送 `start` 带相同字段，`serviceTier` 只允许 `"priority"` 或 `null`。助手按本机模型清单复核。没有可用清单时不覆盖模型，发送普通档。旧记录首次接续才读到 Fast 时，若用户没有明确切换过档位（`tierChosen`），先返回真实状态让用户核对。运行中的补充指令不带这些参数。

## 系统管理 `/api/system/`

### AI 服务

仅限已改初始密码的超级用户，生产站要求 HTTPS。写请求需要 CSRF。配置和检测使用与功能管理共用的整数 `revision`，过期返回 409 `ai_changed`。成员操作使用该成员的授权版本。响应不缓存，不返回密钥、原始错误或对话。

| 方法 | 相对路径 | 行为 |
|---|---|---|
| GET | `ai/` | 返回 `revision, managed, local_url, options, has_web_key, has_admin_key, groups, enabled, intervals, documents`。尚未按当前格式保存时 `managed=false`。课题组 id 为字符串 |
| GET | `ai/dashboard/` | 全站总览，不接受参数。格式同 `/api/codex/dashboard/`，每人另含字符串 `group_id`。只统计当前成员和当前组授权能核对的调用方，前端按组筛选和汇总 |
| GET | `ai/overview/` | 跨组成员列表，不接受参数。格式同 `/api/codex/overview/`，每人另含 `group_id`、`group_open`。不含无组、待审核或运维账号，不含个人密钥后缀和签发时间。未开放的组只读 |
| PATCH | `ai/groups/{group_id}/members/{id}/` | 沿用组内修改个人额度和停用的请求与响应，不允许 `recover: true`。按成员当前组、功能开关和授权版本核验。错组或入口已关闭返回 404，授权已变化返回 409 |
| POST | `ai/groups/{group_id}/members/{id}/reset/` | 同上核对组和成员。请求含 `revision, window, batch?`，沿用组内本期重置与账单规则。两种写入均逐人记录实际运维账号和目标组，同一批次的日志按组分开 |
| GET | `ai/first-use/` | 首次开通待核对列表，每项为 `{id, member, group, stage, label, revision}`。阶段为 `create`、`limit` 或 `key`。不请求网关 |
| POST | `ai/first-use/{id}/` | 运维提交 `{revision, confirmed: true}`，确认旧请求已结束且没有重复记录。仅核对所选授权，成功记录操作并返回 `{ok: true}`，不写网关或签发密钥。已处理返回 404，版本或授权冲突返回 409 |
| PUT | `ai/` | 提交连接表单，保存后响应同 GET。地址或检测密钥变化会清除旧检测记录。更换检测密钥、网关或移除正在检测的模型会取消定时检测 |
| POST | `ai/check/` | 同一表单，仅用草稿查询目录。返回 `web` 和 `admin`，各含 `status, latency_ms, models, pools`。账号组只含 id 和显示名。3 秒内重复检查返回 429 |
| GET | `ai/probes/` | 返回 `revision, configured, model, interval, as_of, next_at, late, samples, manual`。configured 表示已配调用凭证及模型，interval 为 0 时未开启。samples 是所选模型最近 24 小时的定时结果，manual 是最近一次手动结果或 null。每条包含 `model, started_at, status, latency_ms`。逾期一分钟以上时 late 为真 |
| POST | `ai/probes/` | 提交 `{revision, model, confirm: true}` 手动试问已保存的模型。返回单次结果和 `scheduled: false`。30 秒内重复试问返回 429 |
| PUT | `ai/probes/` | 同上加 `interval`，分钟数取 5、15、30、60。停止只需 `{revision, interval: 0}`。响应同 `GET ai/` |
| GET | `ai/model-checks/` | 未配置时只有 `configured: false`。否则返回 `revision, library, accounts, checks`。library 是 ModelTrace 版本时间，未就绪为 null。accounts 每项为 `id, name, on, models`，读不到网关时为 null。checks 是每个账号和模型最近 5 次，含 `id, account, model, started_at, status, answered, error, verdict, top`。加 `?checks=1` 只返回 checks，不访问网关 |
| POST | `ai/model-checks/` | 提交 `{revision, account, model, confirm: true}` 开始核验，返回 201 和 checks，之后轮询进度。已有核验在进行时返回 409 |

提交 `revision, url, web_key, admin_key, groups, search, handoff_groups, pool`。两端共用课题组和成员预算。admin_key 用于授权和查询，web_key 仅供可选检测。两种密钥使用不同值，空字符串保留同地址的原值，null 清除。地址限固定同机地址或公网 HTTPS，可省略协议和 /v1。课题组为去重数组，空组列表不开放，远程连接必须是开放课题组的子集。账号组可填单个编号、名称或空字符串。连接变化或传 `sync_catalog: true` 时自动读取管理目录，用于检测和统计。`options` 不返回密钥。定时检测需要单独确认。

检测结果只使用固定状态码。`ok` 表示成功，`unset`、`pool`、`empty` 表示目录或范围配置问题，`unauthorized`、`limited`、`certificate`、`timeout`、`unreachable`、`not_found`、`rejected`、`upstream`、`invalid` 表示连接或请求失败，`incomplete` 和 `no_text` 表示流未完成或没有返回文字。失败结果也随 HTTP 200 返回，区别于运维接口本身的参数错误、鉴权失败和限流。

### 功能管理

仅限已改初始密码的超级用户。`GET /api/system/modules/` 返回 `{revision, enabled, defaults, compact_default, modules: [{key, label, configured}]}`。`enabled` 为保存的全站选择，`null` 表示沿用 `defaults`，空数组表示关闭全部业务。`compact_default` 表示部署原本使用精简菜单。`configured` 仅描述部署配置是否齐备，不发送凭证、地址或对话内容。

`PUT /api/system/modules/` 需要 CSRF，提交 `{revision, enabled}`，响应同 GET。版本过旧返回 409 `modules_changed`，应重新加载再编辑。重复、未知功能和只开手机接续未开本地 Codex 返回 400。保存是全量替换。关闭手机接续清除临时配对。已有密钥在关闭期间暂停，原用量保留。

功能名为 `ai`、`codex`、`handoff`、`agent`、`reports`、`meetings`、`projects`、`research`、`equipment`、`specimens`、`inventory`、`procurement`、`knowledge`、`achievements`、`workbench`、`notifications`、`members`。运维与个人账号不在此列表中。

### 其他运维接口

- `GET /storage-status/`：仅运维，返回 `{primary: "local" | "nas", nas_ready: boolean | null, disk_free, disk_low, gateway, backup, drill, attention}`。`disk_free`：上传暂存目录和附件目录所在磁盘中较小的剩余字节数（读不到为 `null`）；`disk_low`：低于 10 GB，此时上传被拒绝。`primary`、`nas_ready` 只读取当前后端所见的专用目录身份；不写文件、不暴露路径或凭据，也不表示备份成功。其他账号 403。NAS 文件操作不能完成时，可返回 503 `storage_unavailable`。
  - `backup: {last_ok, last_failure, overdue, failing}`：最近一次成功和失败的备份，每条是 `{finished_at, ok, snapshot, detail}` 或 `null`。`overdue`：从没成功过，或最近成功超过 26 小时；`failing`：最近一次失败比最近一次成功新。
  - `drill: {last, overdue}`：最近一次恢复演练；`overdue`：最近一次通过的演练（没有时取第一次成功备份）超过 35 天。
  - `gateway` 未采样为 null，采样无效为 `{state: "invalid"}`，正常返回 `{state, at, ledger_bytes, free_bytes, total_bytes, days_left}`。state 为 ok、low 或 stale。days_left 为最近一周的估算整天数，无可靠增速为 null。低于 20% 或预计不足 30 天为 low，超过 26 小时未采样为 stale。除 ok 和未接入外均需处理。
  - `attention`：网关容量需处理、备份逾期或失败、演练逾期或最近一次失败、NAS 不可用、剩余空间不足，任一成立；运维侧栏的"存储与备份"后面标"需处理"。
  - 记录由服务器上的 `scripts/backup.sh`、`scripts/restore-drill.sh` 调用 `manage.py record_ops_run` 写入，每类保留最近 200 条。


只有运维账号（Django 超级用户，通常不属于任何课题组）可用；未改初始密码时 403 `password_change_required`，其他账号 403。

`MailSettings = {mail_enabled, mail_host, mail_port, mail_security, mail_username, mail_from, password_set, last_mail_error, last_mail_error_at}`
`mail_security`: `ssl` | `starttls` | `none`。授权码 `mail_password` 只写，最多 200 个字符。响应只返回 `password_set`，授权码未设置或无法解密时为 `false`。解密失败时测试邮件返回 502 `mail_failed`，不连接 SMTP。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/system/mail/` | `MailSettings` |
| PUT | `/api/system/mail/` | 整张表单；`mail_password` 省略或为空表示不改。启用时必须有 `mail_host`；账号不是邮箱地址时必须有 `mail_from`（没启用时也一样，因为测试邮件会用它）；有账号时必须已有或同时提交授权码。保存后立即生效 |
| GET | `/api/system/mail/history/` | `[HistoryEntry]`，不含授权码；改了授权码的那次 `reason` 为"修改了授权码" |
| POST | `/api/system/mail/test/` | `{to}` → `{to}`。用已保存的设置发一封测试邮件，邮件没启用时也发。没填 SMTP 服务器 409 `not_configured`；SMTP 失败 502 `mail_failed`，`message` 是服务器给的原因加上要检查什么，如"发送失败：535 Error: authentication failed。账号或授权码不对……" |
| GET / PUT | `/api/system/notice/` | 公告横幅 `{text, detail, at}`；PUT 收 `{text, detail?}`。`text` 一行、最多 120 字（换行合成空格），`detail` 纯文字、最多 2000 字。`text` 为空即撤下，`detail`、`at` 一并清空。内容变了才换新的 `at`（发布时间），所有登录的人从 `Me.notice` 读到它；改动记进操作日志（`notice`） |
| GET | `/api/system/version/?refresh=1` | `{current, latest, url, error, checked_at, update_available, agent}`。`current` 是正在运行的镜像版本（环境变量 `APP_VERSION`，从源码构建时为 `local`）；`latest`、`url` 是 GitHub 上最新的正式发布（`UPDATE_REPO`），还没有发布过或连不上 GitHub 时 `latest` 为 null，连不上时 `error` 说明原因。结果缓存 1 小时，失败时缓存 10 分钟；带 `refresh=1` 时重新查。`update_available`：两者都是 `vX.Y.Z` 且最新的更大。`agent`：服务器上的 `scripts/update-agent.sh` 90 秒内报过到，页面才显示"立即更新" |
| POST | `/api/system/update/` | `{target}` → 202 `{target, requested_at}`（秒）。`target` 必须就是 `latest` 且比 `current` 新，否则 409 `not_latest`；助手没在运行时 409 `no_agent`；上一个请求还没被接走时 409 `updating`。接口只在 `run/update/request/` 里放一个以版本号命名的空文件，更新由服务器上的助手运行 `scripts/update.sh`。进度在不需要登录的 `/update-status.json`（Nginx 提供的静态文件，更新时 backend 停着）：`{state: running\|done\|failed, step: 0–3, target, started}`，不含日志 |
| GET / POST | `/api/system/groups/` | 课题组 `{id, name, finance_email, member_count, created_at}`（`member_count`：在籍成员）；名称重复 400 |
| PATCH | `/api/system/groups/{id}/` | `{name?, finance_email?}`；不能删除 |
| 同组内 | `/api/system/groups/{id}/skills/`、`…/skills/{skill}/`、`…/skills/{skill}/versions/` | 该课题组的组内 skill，请求和响应同 `/api/agent/skills/`，不受「MCP 服务」开关影响。skill 不属于这个组 404 |
| GET | `/api/system/accounts/?search=&group=&role=&is_active=` | 所有课题组的成员账号，分页，不含运维账号 |
| POST | `/api/system/accounts/` | `{username, name, role, group_id, password, is_manager?, is_approver?, identity?, enrollment_year?, tags?, email?, phone?, wechat?, research_direction?}` → 201，`must_change_password=true`；用户名重复 409 |
| PATCH | `/api/system/accounts/{id}/` | `{username?, name?, role?, is_manager?, is_approver?, identity?, enrollment_year?, member_status?, tags?, phone?, wechat?, research_direction?, is_active?}`；`username`（登录名）可以改正，已被任何账号使用 → 409 `conflict`；课题组创建后不能改；运维账号 404 |
| POST | `/api/system/accounts/{id}/disable-two-factor/` | 仅运维。请求、通知和日志与成员代关接口一致，覆盖各课题组的成员、导师和管理员。禁止对自己、后台账号或超级用户操作，后台账号须在服务器核实后用命令处理 |
| POST | `/api/system/accounts/{id}/reset-password/` | `{password}` → 204，对方下次登录需改密码 |

`Account = {id, username, name, role, is_manager, is_approver, identity, enrollment_year, member_status, tags, group: {id, name} | null, email, phone, wechat, research_direction, is_active, must_change_password, pending, last_login, two_factor_enabled, is_staff}`（`pending`：学生自助注册、等待本组管理员审核；只能是未启用的学生，数据库约束保证。运维启用它即视为通过，改成别的角色则不再待审核）

邮件的发送失败（业务通知和测试邮件都算）记为 `last_mail_error` / `last_mail_error_at`，格式同上（原因 + 要检查什么，见 `docs/mail-setup.md`），之后发送成功一次就清空。

---

## 历史记录 `HistoryEntry`

由 `core.history.serialize_history(obj)` 生成，最新在前。外键字段（项目、保管人、台账设备等）的 `old` / `new` 是对象的名称，成员显示姓名；对象已删除时退回为 id。

```json
{"id": 12, "date": "2026-11-16T10:32:00+08:00", "type": "changed", "user": {"id": 3, "name": "陈同学"},
 "reason": "", "changes": [{"field": "status", "old": "draft", "new": "submitted"}]}
```

退回操作的 `reason` 通过 `obj._change_reason = reason` 写入历史记录，在 `HistoryEntry.reason` 中可见。

内嵌对象的序列化器放在对象所属模块的 `serializers.py`：`UserBrief` 在 `accounts`，`ProjectBrief` 在 `projects`，`DatasetBrief` 在 `datasets`，`EquipmentBrief` 在 `equipment`，`ExperimentBrief`、`RunBrief` 在 `research`，`WeeklyReportBrief` 在 `reports`。各 app 直接引用，不要各自重复定义；能引用哪些模块见 `docs/architecture.md` 的分层表。

`type`: `created` | `changed` | `deleted`

### 设备使用统计

- `GET /api/equipment/usage-stats/?from=YYYY-MM-DD&to=YYYY-MM-DD&by=equipment|user|project|month`：本组管理员或导师；范围按上海时区左闭右开，最长 366 天。统计未取消使用类预约与区间的交集。
- 返回 `[{key: {id, label}, booked_hours, reported_hours, bookings, abnormal}]`。已登记预约小时指有使用登记的预约时长，不是实测机时。跨月时按月分摊小时，预约数和异常数仅计入窗口内第一个相交月。设备分组含零预约；成员和项目维度只显示当前本组标识，转组成员或外组项目的预约仍计入，分别合并为未归属成员或未关联项目。
- `GET /api/equipment/usage-stats/export/`：相同参数、权限和聚合口径，下载 Excel。

### 存储用量

- `GET /api/system/storage/` 仅运维。返回 `{disk, groups, month_keys, projection}`。组内有 `id, name, known_bytes, unknown_files, modules, months`；月份为北京时间的 `YYYY-MM`，总字节统计仅含仍在账、大小已知的文件；按月统计还要求上传时间已知。设备照片更换按当前文件上传时间计，旧照片不以登记日期补造上传时间。
- `disk.kind` 为 `local` 或 `non_local`；本地且取值成功时 `disk.filesystem` 含总量、已用、可用字节，其他场景为 `null`。文件系统统计不等于平台文件合计。
- `projection` 可空；最近 3 个完整月份均有已知大小的文件时包含 `basis_months` 和 `annual_retained_known_bytes`，是对当前仍有记录的文件的同口径粗估，不是磁盘净增长或寿命。
- `GET /api/storage-usage/` 本组管理员与导师。仅原始数据，返回 `{by_member, by_project}`，每行 `id, label, known_bytes, unknown_files`。不能归属本组身份的记录不返回外组标识。

### 操作日志

`GET /api/system/events/` 仅运维。按操作时间倒序，标准分页，最近 730 天。可选参数 `actor`、`target`（姓名包含，或精确的内部编号，可带 #）、`group`（课题组编号）、`action`、`outcome` 和 `from`、`to`（北京时间 YYYY-MM-DD，含首尾日）。返回分页数据和字典 `actions, outcomes` 及课题组列表 `groups`。结果为 applied、pending、conflict 或 failed。

每行含 `id, at, actor_id, actor, group_id, group, target_id, target, action, outcome, changes, batch`。changes 按字段给出 `field, old, new`，凭证或地址仅标明发生变动。站级操作无课题组，无目标成员时 target_id 为空。批次在分页前折叠，返回符合筛选的最近一项和整批的 `totals`。额度批次附 `batch_label`，按已生效和待同步记录区分批量启用、停用或调整额度。混合操作或全部失败时保留通用标签。单传 `batch` 可分页查整批。只记录操作时的结果，后续重试另计。

### 登录记录

`GET /api/system/logins/` 仅运维。可选 `username`（现有账号的精确登录名）、`outcome=success|failed|throttled`、`from`（含）和 `to`（不含，ISO 8601），使用标准分页。每行为 `{id, at, outcome, account: {id, username} | null, ip: string | null}`。
`audit_enabled` 表示新采集是否开启。`top_failed_24h` 不受列表筛选影响，仅列已知账号的认证失败次数前五。限流记录每分钟最多一行，不含账号或地址，也不代表拒绝次数。

### 成果统计

- `GET /api/achievements/stats/` 本组成员；可选 `year_from`、`year_to`（均含）、`status`（默认 `formal`，亦可指定 `all` 或逗号分隔的状态）。原成果列表与导出也接受 `status=formal`，依类型分别选已录用及已发表论文、已授权专利、获奖及已登记软著。
- 返回 `{status, by_year, by_member, total}`。分组分别附 `year`、`user:{id,name}`；计数列为 `paper,patent,award,software,total`。只展示有符合条件成果的年；本组成员每项各计一次，组总计按成果去重，不要求存在组内作者。
- `GET /api/achievements/stats/export/` 参数、权限与聚合口径同上，下载两页 Excel，不附全文；按成员页包含成员 ID 列，用于区分同名成员。

### 全站搜索

`GET /api/search/?q=关键字`：须为已改密、已分组的登录账号。去掉首尾空白后须为 2 至 100 个字符，否则返回 400。返回非空模块组的数组，每组为 `{module, label, items:[{id,title,subtitle,link}]}`；每组最多 5 条，按 ID 倒序。沿用各模块可见范围；不搜索试件缺陷、报告正文或附件。周报按 ISO 日期文本或学生姓名匹配，副标题是姓名；组会还匹配纪要和议程，副标题是日期。另有成员（姓名、研究方向，导师和管理员还能按学号）、经费来源、报销（个人范围）、任务、里程碑、行动项、数据文件（个人范围，链接到所在数据集）。搜一个完整编号（`EX-`、`RUN-`、`DS-`、`PR-`、`RB-`）只出那一条。响应禁止缓存。

### 填写提示 `/api/suggestions/`

`GET /api/suggestions/<field>/?search=`：本组在这个自由文本字段里已经用过的写法，用得多的在前，最多 20 个，原样返回（不合并大小写、全角半角）。`search` 按子串过滤，含 NUL 400。只认这些字段，其余 404：`equipment.category`、`equipment.location`、`specimen.material`、`specimen.location`、`consumable.category`、`consumable.location`、`consumable.unit`、`member.research_direction`、`achievement.venue`、`doc.tags`。只是提示，保存时照样接受新写法。

### 耗材按批次管理

仅本组管理员可 `POST /api/consumables/{id}/batch-mode/`，提交 `{tracks_batches,stock_version_seen,opening_batch?}`。非零库存启用时提供 `opening_batch:{batch_no,expires_on?}`，平台等额转拨而非增加库存；非零批次禁止关闭，错过版本返回 `409 stale_stock`。普通新增和元数据编辑不通过此接口，不改变模式。所有原有和新建耗材默认关闭。

耗材响应增加 `tracks_batches`、`nearest_expiry` 和按有效期升序（无日期最后）的 `batches:[{id,batch_no,expires_on,stock,can_issue}]`。保留零库存批次以便退回。开启后，入库传 `batch_no` 和可选 `expires_on`；领用、退回、盘点传本耗材的 `batch_id`。有效期当天可领，过期不能领，但允许退回、管理员盘点及普通入库记录。盘点提交**所选批次**的有符号差额及耗材总账版本；历史流水可能含只读的 `allocation`、`batch_mode`，客户端不能提交。列表 `expiring_within` 接受 0–365：有效期不晚于今天加这么多天、仍有库存的批次，含已过期的，忽略零库存批次；管理员工作台返回本组最多 20 个 30 天内到期或已过期、仍有库存的批次，按有效期升序。
