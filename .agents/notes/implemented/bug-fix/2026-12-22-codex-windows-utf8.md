# Agent Note: 接受 Windows 管道开头的 UTF-8 字节顺序标记

Status: implemented

## Problem

Windows 助手通过[设备连接程序](../../implemented/feature/2026-12-18-codex-device-bridge.md)把站点与设备配置写到标准输入。代码页为 65001 时，实测第一行 JSON 之前可能多出一个 UTF-8 字节顺序标记，授权和已有设备启动都会在读取配置时退出。

## Decision

只在标准输入的第一行去掉至多一个开头的 UTF-8 字节顺序标记。JSON 中的实际内容、后续各行、站点、目录、设备与授权范围仍按原规则核对。

## Alternatives considered

让用户修改终端编码影响其他应用，GUI 启动时也无法依赖。清除整段输入里的不可见字符会改变正常数据。

## Consequences

修复同时覆盖首次授权和已有设备读配置。电脑需要使用更新过的助手，无需修改系统编码。

## Verification

先用 Windows 助手自测和 Node 子进程复现，再确认有标记和无标记都能进入授权，双标记与非 HTTPS 仍失败。在 Windows 代码页 936 和 65001 各编译一次并执行隔离自测，桌面自带 Node 通过脚本启动、验证和取消。核对生成程序中的脚本与源码相同。未修改真实设备配置，未重启桌面。
