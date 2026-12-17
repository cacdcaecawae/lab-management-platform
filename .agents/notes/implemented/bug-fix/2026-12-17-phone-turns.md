# Agent Note: 手机接续在首轮、回退和确认期间保持正确状态

Status: implemented

## Problem

[手机接续](../feature/2026-12-16-codex-handoff.md)使用独立的 App Server。在 Codex 0.134.0 上，两端能配对，电脑能收到回答，连接程序随后在恢复对话时被拒绝。桌面版自带的较新版本还存在回退显示问题。回退全部轮次后，手机保留已经删除的文字。发出补充后继续打字，回执不能清掉已发送的前缀，下一次会重复发送。

## Decision

在本机握手时声明使用[实验接口](https://learn.chatgpt.com/docs/app-server#experimental-api-opt-in)，否则 0.134.0 会在 `thread/resume.excludeTurns` 拒绝恢复对话。仍然只允许原有的手机操作。已读过轮次后发现列表变空，清空转发的问答、轮次标识和对应审批，更新操作版本并等候下次提问。保留回执和手机上的未发送内容。发送期间及等待确认时锁定这段文字，收到结果或超时后才能继续编辑。

## Alternatives considered

要求升级能减少兼容代码，但 0.134.0 已能处理这些请求，只缺一项握手声明。为下一条补充单开一个输入框会增加两个草稿之间的切换和失败恢复规则。

## Consequences

Windows 在 0.134.0、0.177.4、0.178.0-alpha.5 和 0.178.0 上，Linux 在 0.178.0 上，都用同一台 App Server 的两个客户端读完两轮模拟问答。支持回退的两个 0.178 版本还核对了回退后的空历史。浏览器实测确认后清空、拒绝和超时后保留、跨轮前询问。见[接续检查清单](../../../../.claude/skills/verify-lab/features/codex-handoff.md)。

学生须重新下载连接程序。断网时手机要等恢复同步才能清空旧画面。未实测 macOS，页面说明命令行和桌面应用的环境变量可能不同。App Server 的 WebSocket 传输和实验字段仍会变化，升级需复测。
