# Agent Note: 远程对话按本机策略选择审批和文件访问权限

Status: implemented

## Problem

[早期设备方案](../../implemented/feature/2026-12-18-codex-device-bridge.md)让从网页发起的新对话始终只读。[已有对话](../../implemented/feature/2026-12-19-codex-history.md)可能有不同的本机权限。只看输入框能否提问无法判断能否写文件。测试发现 Windows 沙箱没有就绪时，设置通知曾报告工作区可写，但新建会话的实际返回是只读。

## Decision

- 在已确认的[项目与新对话界面](../../implemented/feature/2026-12-20-remote-new-projects.md)中按对话选择「请求批准」「帮我批准」「完全访问」。保留只读入口，未知或自定义状态如实显示。网页仅提交选项，本机限于内置权限配置，核对目录、策略、Windows 沙箱和当前对话版本。已开始的轮次及审批不接受权限修改。完全访问需要本人明确确认电脑和范围。
- 新对话只在首条问题发出时创建，先核对电脑返回的权限。全局高权限设置不会直接给新建的远程任务完全访问。切换项目、电脑或对话不带走临时选择。接续时沿用本机状态，修改用 `thread/settings/update`，读回生效结果。模型和 Fast 独立同步。
- 扩大授权需要电脑端同意。新绑定在确认框里写明范围。旧授权不自动升级，登录 Windows 时仍沿用原授权。手动开启远程时可在电脑上确认，拒绝后仍可按原范围连接。授权保存在本机已有加密记录内，不改站点角色、全局配置或密钥。

## Alternatives considered

网页直接发送完整沙箱策略会允许请求方声明任意写入目录。只改全局配置会波及其他对话。只显示选择结果会在组织策略拒绝或沙箱降级时误导用户。

## Consequences

仅在本人已绑定的设备上可用。完全访问允许当前系统用户范围内的文件操作和网络访问，可能不再需要逐项批准。设备授权与网站登录均需妥善保护。此决定修订[远程设置](../../implemented/feature/2026-12-20-codex-remote-fast.md)的可选范围。

## Verification

[助手测试](../../../../scripts/tests/phase-handoff.test.mjs)覆盖授权、过期请求、电脑策略变化和实际权限降级。[页面测试](../../../../frontend/src/modules/codex/MyDevices.test.ts)覆盖确认、取消和回读。[Windows 测试](../../../../clients/phase-codex/Tests.cs)覆盖旧授权登录和本机保存。隔离的 Windows Codex 与模拟模型联调，Chrome 和第二个本机客户端双向修改权限，核实只有发送问题才产生模型请求。未操作个人桌面窗口，完全访问下没有执行命令。
