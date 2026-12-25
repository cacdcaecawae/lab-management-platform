# 从入组到课题组日常工作的一轮复查

2026-12-14 在本机隔离实例用合成记录走查。先挑与待审改动有关的行，再按下文换人、换窗口复核。各分支都基于 `ff4395a`，打开其中一个分支时，其他分支的入口可能还不存在。

## Sub-features

| 先审什么 | 相关分支 | 最容易漏看的结果 |
|---|---|---|
| 报销附件和交接 | [#69](https://github.com/cacdcaecawae/lab-management-platform/pull/69) [#70](https://github.com/cacdcaecawae/lab-management-platform/pull/70) | 批量上传的每个文件都在原单，确认时的金额仍是看到的那一版 |
| 注册、登录、周报可见范围 | [#80](https://github.com/cacdcaecawae/lab-management-platform/pull/80) [#81](https://github.com/cacdcaecawae/lab-management-platform/pull/81) [#82](https://github.com/cacdcaecawae/lab-management-platform/pull/82) | 旧窗口不覆盖新链接，改密或断网恢复后回原页，学生管理员看不到他人的周报 |
| 列表、统计、知识库 | [#74](https://github.com/cacdcaecawae/lab-management-platform/pull/74) [#76](https://github.com/cacdcaecawae/lab-management-platform/pull/76) [#75](https://github.com/cacdcaecawae/lab-management-platform/pull/75) | 查询失败时不能继续操作旧勾选、下载旧结果，上传新版本不丢文字 |
| 设备预约、耗材、打印 | [#66](https://github.com/cacdcaecawae/lab-management-platform/pull/66) [#72](https://github.com/cacdcaecawae/lab-management-platform/pull/72) [#73](https://github.com/cacdcaecawae/lab-management-platform/pull/73) [#83](https://github.com/cacdcaecawae/lab-management-platform/pull/83) | 超过 100 条仍能选对，来源和数量一致，打印文件不多空白页 |
| 工作台、期限和通知 | [#79](https://github.com/cacdcaecawae/lab-management-platform/pull/79) [#77](https://github.com/cacdcaecawae/lab-management-platform/pull/77) [#64](https://github.com/cacdcaecawae/lab-management-platform/pull/64) | 总数和预览范围分开，逾期口径一致，按模块已读不清别的模块 |
| 电脑、平板与手机 | [#67](https://github.com/cacdcaecawae/lab-management-platform/pull/67) [#68](https://github.com/cacdcaecawae/lab-management-platform/pull/68) [#71](https://github.com/cacdcaecawae/lab-management-platform/pull/71) [#78](https://github.com/cacdcaecawae/lab-management-platform/pull/78) [#85](https://github.com/cacdcaecawae/lab-management-platform/pull/85) | 窄屏能看筛选、页码、日期、文件后缀和操作，宽屏保留多列 |
| 运维查询 | [#84](https://github.com/cacdcaecawae/lab-management-platform/pull/84) | 查询失败、时间不合法和确实没有记录能区分 |

[#65](https://github.com/cacdcaecawae/lab-management-platform/pull/65) 只有组内 AI 方案，尚无可操作页面，不需要开通服务或使用付费账号。

## How to get to it (user POV)

按[隔离验证说明](./README.md)准备环境。本人、同项目另一名学生、学生管理员、导师、其他课题组和运维分别用独立浏览器上下文。先用学生身份建材料，再从工作台、通知、项目“资产”和列表反向查找。运维使用系统管理菜单。

每组场景可以独立准备数据。需要切换账号的步骤保留原记录。电脑和平板先看 1440、820 像素，再用 390、320 像素复查手机卡片和弹窗。用合成文件，关闭对外邮件投递。

## Driving it with chrome-devtools MCP

### 先查交接是否正确

1. **采购和报销**。建经费并上传报价，走退回、重提、两级审批、改价重审、收货，分别进入入库和报销。准备两位报销人的单据，给第一单选两份发票，延迟首份时尝试关闭、换单。逐份核对单号、所属人和内容。另开窗口改金额，旧确认应提示变化并刷新。混合选有票、缺票和已变更的三笔，取消时无写入，确认时只有有效的一笔成功。核对导出合计。
2. **账号和入口**。两个管理员窗口同时打开注册链接，先更换，再从旧窗口关闭。确认刷新后看到当前状态。待审学生被拒后重新申请，旧批次不应审核新申请。首次改密分别模拟保存前断网和保存后丢失响应，核对本人状态后回到带查询和锚点的原页。退出后用新密码重登。
3. **出错后再操作**。选中设备再换搜索词，在加载时中断网络。应清掉失效的打印选择。报销批量操作、设备统计、成果统计也要核对筛选变化后不能沿用旧行或旧导出。普通错误原页重试，末页失效时只回第一页一次。知识库修改说明，上传新版本后先别保存，核对文字仍在、离开有提醒，再下载旧版核对内容。

### 走一条完整的科研记录

- **基线流程**。依次按[数据集](./datasets.md)、[实验记录](./experiments.md)、[周报](./reports.md)操作。上传同名文件应被拒绝。提交实验后再给数据集增加文件，原快照仍只有第一份。导师空理由不能退回，填写原因退回、作者重提后固定新版。数据处理不填输出先尝试提交，再关联输入、脚本和结果，退回、重提，查历史和三个版本。
- （2026-12-14 的旧流程，周报已改为[交压缩包](./reports.md)，不再引用记录。）用“写本周周报”带上这些引用。导师要求补充时先试空评语，再填写反馈。学生修订后重提，导师标已阅。重开同一周仍是同一条记录。实测有两次反馈、七条历史。未交名单同日连点两次，首次提醒三人，第二次没有新增通知。换两位作者分别建未共享的草稿，交叉核对搜索和详情的范围。学生管理员没有导师的查看权限。
- **仅在同时带有 [#59](https://github.com/cacdcaecawae/lab-management-platform/pull/59) 和 [#60](https://github.com/cacdcaecawae/lab-management-platform/pull/60) 应用改动的临时副本复查**。甲的实验草稿对队友乙不可见，关联项目并提交后乙可以查看和引用。乙用软件说明与结论提交处理记录，项目“资产”能回到两人的记录。“一键带入本周记录”给甲带入一条实验，给乙带入一条处理。两人互相打不开周报。甲在手机宽度上传两份周报附件，撤回、重提后导师仍能下载原件，已阅后不再显示撤回入口。项目资料另由队友下载核对。

### 从工作台回到实物和记录

- **任务与组会**。从工作台打开逾期任务，标为完成后看里程碑从 0/1 到 1/1。连续两次带入此前行动项，只有一条。勾完后应移出未完成和逾期列表。分别模拟上海、悉尼和蒂华纳时区，在当地日期与北京时间不一致时，对照工作台、组会、借用和耗材有效期。选定通知模块批量标记已读，其他模块仍有未读。
- **预约与试件**。从第 103 台设备进入预约，切换日历和列表再刷新。两人同时抢同一时段，只有一次成功。提前结束、登记异常和照片，检查管理员待检查提醒。两人同时借同一试件也只成功一次。还回后换人借，旧窗口不能代替新借用人归还。复查盲测隐藏和公开后的区别。
- **耗材与数字**。从同一到货单分两次入库，结束关联再普通入库。查申请人的到货记录和流水。核对超量拒绝、批次到期、归还和并发盘点。低库存从 20 项增至 23 项后，工作台显示真实总数，列表第二页有 3 项。另核对 22 人未交和 21 个预约。未交名单要能看到总人数，预约列出前 20 个时应注明预览范围。
- **成果、统计和标签**。用五份成果分别验证正式和全部，核对全文压缩包与原文件。按设备、人员、月份和项目检查工作簿，跨年预约分摊时长，同名成员分开计。台账与详情都进入打印预览，设备选 1、3、24、25、48、96 张时，A4 文件分别为 1、1、1、2、2、4 页。另测耗材和试件，合计 13 页、199 个二维码逐一核对目标链接。
- **运维与成员**。建组、试重复组名、建导师和学生，验证停用后原会话、重新启用、重置密码、毕业和恢复，导出筛选花名册。保存个人信息并换头像。核对上传占用在成员、项目、课题组和月份下的数字及外组范围。检查版本页、邮件表单校验和未保存提醒。登录记录在隔离实例分别验证采集关闭与开启，第二页断网重试、空结果、倒置时间和迟到响应。

## Gotchas

- 查看页面和卡片内部两处边界。滚到底部检查最后一个操作能否露出。平板宽表可在表内横滑，确认能滑到完整的单元格。筛选和长名称用有数据的页面核对。
- 页面操作后换身份、读回数据库或比对下载内容。证据放在本机忽略目录 `backend/var/verify-evidence/`，本次包括 `2026-12-14-exp-return`、`reports-check`、`combined-bills`、`cross-run`、`detail-files` 等同日目录。不要发布登录状态、原文件或截图。
- 当前网页才会发送注册和报销的版本标记。旧网页仍按旧规则请求。已经发出的上传可能完成，历史文件归属需要业务人员另行核对。
- 本轮用隔离 Chromium 模拟屏宽。现场仍需测实体手机与相机、打印机裁边、学校邮件、NAS 和恢复演练、大文件弱网、真实数据规模。待审流程或权限变化后重新走对应场景。
