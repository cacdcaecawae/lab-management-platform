# Agent Note: 下拉框清空后，把字段真正清掉

Status: implemented

## Problem

Element Plus 的下拉框点"×"清空时，给出的值是 `undefined`。请求体转成 JSON 时会丢掉值为 `undefined` 的字段，所以 PATCH 里根本没有这个字段，服务端保留原值。页面保存后重新读取，清掉的选项又回来了。

受影响的四处：组会的"记录人"（[P4](../feature/2026-11-25-projects-reports-meetings-polish.md) 新增）、知识库文档的"关联设备"、成员页和运维账号页的"身份"。设备、试件、经费、报销的表单在组装请求时已经把 `undefined` 换成 `null`，任务看板用的是 `:value-on-clear="null"`，这些不受影响。

## Decision

在这四个下拉框上写明清空后的值：外键用 `:value-on-clear="null"`，"身份"是可为空的字符串，用 `value-on-clear=""`。和任务看板的写法一致。

组会页加一个测试：导师在页面上点"×"清空记录人再保存，请求体里必须有 `recorder_id: null`。去掉这个属性后测试失败。

实验页的"台账设备"有同样的问题，和"项目可不选"一起在科研记录合并的改动里处理，避免两边改同一个文件。

## Alternatives considered

- 全局设置 Element Plus 的 `valueOnClear: null`：一行就能覆盖所有下拉框，以后新加的也不会再犯。但约 40 个列表筛选和"身份"这类字符串字段也会跟着变，页面测试用的是不带这个设置的 Element Plus，测不到。
- 在请求层把 `undefined` 统一换成 `null`：很多可选字段是故意不发的（例如 `updated_at_seen`、复制处理记录时的 `script_dataset_id`），会变成一批 400。

## Consequences

- 这四个字段现在可以清空。
- 以后新加"可清空、可为空"的下拉框，仍要记得写 `value-on-clear` 或在组装请求时换成 `null`。
- 只有组会页有自动化测试，另外三处是同一个属性，靠浏览器走查确认。
