# Agent Note: 远程对话按 ChatGPT 项目分组，可置顶、归档和删除

Status: implemented

## Problem

[远程浏览历史](../../implemented/feature/2026-12-19-codex-history.md)按对话所在目录分组。ChatGPT 桌面版的「新聊天」把每条对话放进 `Documents\Codex\日期\名称` 下的单独目录，网页因此多出 new-chat、dai、test 这类「文件夹」，和桌面版侧栏只有几个项目对不上。网页也不能置顶、归档或删除对话，整理历史只能回到电脑。

## Decision

[新对话与项目选择](2026-12-20-remote-new-projects.md)已增加 App Server 项目编号和空项目。下文的目录归属用于补充仅在桌面侧栏保存的项目。

- 助手只读打开 ChatGPT 的 `.codex-global-state.sqlite`，只取项目的名称、目录、顺序、置顶和对话归属，以及侧栏保存的排列。对话目录正好是某个项目的目录即属于该项目，否则不属于任何项目，见[列表和桌面版一致](2026-12-23-remote-list-like-desktop.md)。读不到时沿用上次结果，不改变 ChatGPT 的任何文件。对话列表仍从 App Server 读取。
- 网页按「置顶 / 进行中 / 最近」排列。分组时依次显示置顶、各项目文件夹和不属于项目的「对话」。旧助手不发送项目，网页退回按目录分组。
- 置顶现在使用 [App Server 的置顶分区](2026-12-23-remote-list-like-desktop.md)，和桌面版相通。旧版 Codex 没有分区时，由助手记在本机的 `%LOCALAPPDATA%\Phase\Remote\pins.json`，只存对话编号，最多 50 条。在 ChatGPT 里归档或删除的对话不再显示，到 50 条时先清掉这些再计数；取消置顶不要求对话还在。站点不保存对话编号。置顶的旧对话也排在第一页。
- 归档和删除调用 Codex 自带的 `thread/archive` 和 `thread/delete`。助手先核对对话仍属当前账号、可见且未在运行，再释放本机对这条对话的占用。核对和释放期间本机账号变了，就不再归档或删除。网页删除前确认，并先离开正在看的对话。
- 新助手在列表里声明支持这些操作，网页只对声明过的电脑显示「⋯」菜单。

## Alternatives considered

- 改写 ChatGPT 窗口状态里的置顶，可以与桌面版同步，但这份数据由运行中的 ChatGPT 自己维护，同时写入可能被覆盖或损坏它。
- 置顶存在站点账号下或浏览器里：前者要为每条对话编号建表，后者在手机和电脑之间不一致。
- 按对话的 `projectId` 分组：当前桌面版返回的对话都没有这个字段。

## Consequences

ChatGPT 换了项目的存储方式后，网页不再显示项目，退回到「最近」和「对话」，其余功能不受影响。删除无法恢复，电脑上的 ChatGPT 里也会一起删除。需要更新站点和 Windows 助手，助手无需重新授权。

## Verification

[助手测试](../../../../scripts/tests/phase-handoff.test.mjs)覆盖目录与项目完全相同才归类、置顶排在第一页、运行中拒绝归档和删除、账号切换后不删除、失效的置顶不占名额、只读读取项目名单和置顶文件。[列表测试](../../../../frontend/src/modules/codex/ThreadList.test.ts)和[设备页测试](../../../../frontend/src/modules/codex/MyDevices.test.ts)覆盖分组、旧助手无菜单、删除前确认和先离开当前对话。用桌面包自带的 Node.js 24.24 只读打开本机 ChatGPT 26.1212 的状态文件，读出全部项目。用假数据在预览页核对电脑和手机宽度。未对真实对话执行归档和删除。
