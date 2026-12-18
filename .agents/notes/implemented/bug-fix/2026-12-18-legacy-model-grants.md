# Agent Note: 升级后按成员核对 Magpie 里的旧模型清单

Status: implemented

## Problem

[#139](https://github.com/cacdcaecawae/lab-management-platform/issues/139) 记录了从 v0.4.0 升级的成员只能看到旧清单中的模型。[模型权限交给 Magpie](../../implemented/feature/2026-12-18-ai-gateway-catalog.md)后，旧清单仍在网关的调用方上。

## Decision

在发版说明和[运维文档](../../../../docs/ai-service.md#核对旧模型清单)中写明补救步骤。运维核对成员当前组的调用方 ID、名称和模型清单，确认应当放开后只修改该调用方，再让成员检查网页模型列表。

## Alternatives considered

保存站点设置时统一放开会覆盖运维手动设置的权限。旧版遇到相同的清单会跳过写入，清单相同也不能判定来源。已经重新保存设置的站点也可能没有旧清单可比。

## Consequences

已升级的站点无需等下一版。运维需逐人核对，误放开会让成员能用更多模型。不确定用途时保留当前权限。

## Verification

在隔离实例接入 Magpie v0.1.6651 和模拟上游。为一个成员设置旧清单，运行文档里的 Django 查询和 Magpie 命令。网页从 1 个可选模型恢复为 3 个，按原清单回退后又变成 1 个。再次放开后，成员的额度和另一个调用方的限制仍与操作前一致。未使用生产数据或真实模型。
