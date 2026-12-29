# Agent Note: 管理员和导师按成员查看 AI 流量和设置个人密钥额度

Status: implemented

## Problem

[网页用量](../../implemented/feature/2026-12-16-phase-ai-chat.md)和[本地密钥](../../implemented/feature/2026-12-16-codex-access.md)分在两页。导师想知道组里谁在使用、花费多少，给个人按周或按月分配预算。旧页面把明细铺在一行，网页只按月限请求，本地只按月限 token。

## Decision

沿用原路由，改为「AI 管理」。参考 Sub2API 的[流量页](https://github.com/Wei-Shaw/sub2api/blob/main/frontend/src/views/admin/UsageView.vue)和[密钥页](https://github.com/Wei-Shaw/sub2api/blob/main/frontend/src/views/user/KeysView.vue)，用 Phase 现有组件实现「AI 流量」「成员密钥」「模型」。旧模式保留「网页权限」。只显示对应组已经开放的功能。依照[现有角色分工](../../implemented/architecture/2026-11-23-roles-and-identity.md)，本组管理员与导师均可管理本组的 AI 权限、额度并看统计。成员仍在个人页领取和刷新密钥。管理权限不包含个人对话、文件、密钥内容或手机接续。常规页面只保留数据和操作，撤销凭证等后果在操作时确认。

Magpie 统计用量并执行[美元估算上限](https://github.com/yetone/magpie/blob/v0.1.6632/docs/reference.md)，按网关自然周或自然月刷新。调整额度沿用原调用方。界面显示币种、周期、已用和上限。沿用原本地密钥停用和未确认写入的保护，新授权只设置金额和周期。旧模式保留原有月度规则，切换步骤见[统一额度](2026-12-17-one-ai-budget.md)。

## Alternatives considered

- 在本机轮询后扣款会滞后于网关，定时清空还会损失历史。直接使用网关原生限额与实际返回的统计。
- 旧部署的网页权限和次数没有统一的估算价格，保留独立统计。切换后直接读取网关共用金额，网页计数不重复相加。

## Consequences

[运维跨组管理](./2026-12-29-ops-ai-usage.md)有独立入口，组内管理员和导师仍只操作本组授权。

成员列表中的额度、周期和刷新时间沿用[用量看板的展示规则](./2026-12-20-ai-dashboard-colors.md)。

- 管理员标签增加本组 AI 额度管理权限，包含设置本人额度。仅有终审人标签的学生不获得管理入口。
- 金额按美分存储，展示的用量保留小数。未定价的请求可能不计费，已开始的请求可能使统计超过上限。需要严格控制费用时在供应商侧另设上限。
- 授权沿用原数据库列名以兼容恢复脚本。回退迁移时旧版不支持的授权会暂停并作废凭证，需核对后重新授权。未确认的写入核对数值、单位和周期，旧页面不能覆盖新额度。
- 模型配置和检测由[AI 服务](2026-12-17-ai-service.md)管理。组内可以在站点开放的模型中选择本组范围和默认模型。

## Verification

用隔离 PostgreSQL 验证升级、回退、授权、延迟写入和重建。以真实 Magpie 和模拟模型检查每周美元额度耗尽、调整后继续请求，以及停用后的拒绝。浏览器检查月份切换、两窗口冲突、单独开放网页或本地、两项全关和手机布局。步骤见[网页](../../../../.claude/skills/verify-lab/features/ai.md)与[密钥](../../../../.claude/skills/verify-lab/features/codex.md)。没有使用真实付费服务。
