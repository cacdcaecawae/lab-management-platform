# 数据库与模型设计

PostgreSQL。模型定义即权威来源（`backend/*/models.py`），本文说明关系和约束。第一期全部模型由主代理在基线中定义，0001 迁移随基线提交；第二期新增 `equipment`、`inventory` 两个 app。

## 关系图

```
ResearchGroup 1─* User
ResearchGroup 1─* Project ─* ProjectLog
Project *─* User (members)      Project *─1 User (leader)

User 1─* Dataset *─1 Project (可空)   Dataset 1─* DataFile
User 1─* Experiment *─1 Project (可空) Experiment 1─1 Dataset (dataset，自己的原始数据)   Experiment 1─* ExperimentPhoto
                                      Experiment *─* Dataset (datasets，早期关联)
User 1─* ProcessingRun *─1 Project (可空) ProcessingRun *─* Experiment (experiments，引用的原始数据)
                                      ProcessingRun *─* Dataset (inputs，早期引用)
                                      ProcessingRun *─1 Dataset (script_dataset, kind=script)
                                      ProcessingRun *─1 Dataset (output_dataset, kind=result)
User 1─* WeeklyReport ─* ReportFeedback
WeeklyReport *─* Experiment / Dataset / ProcessingRun

ResearchGroup 1─* Equipment ─* Booking ─1 UsageReport      （第二期）
Booking *─1 User (user)   Booking *─1 Project (可空)
Experiment *─1 Equipment (equipment_item，可空)
ResearchGroup 1─* Consumable ─* StockTxn *─1 User (handler)   StockTxn *─1 Project (可空)
```

## 表

| 模型 | App | 关键字段 | 约束 / 说明 |
|---|---|---|---|
| `ResearchGroup` 课题组 | accounts | name | name 唯一 |
| `ModuleSettings` 全站功能 | core | enabled, revision, changed_by, changed_at | 只读写主键 1。缺行或 enabled 为 null 时沿用部署，空数组表示关闭全部业务功能。保存时锁行并校验版本，保留最后修改人和时间 |
| `CodexGrant` AI 授权 | codex_access | group, member, quota_amount, quota_period, pending_amount, first_use, changed_by, changed_at, identity, caller, sealed_key, digest, policy, suffix, issued_at, sync_pending, reset_at | 每人每组一条。按周或月存美分，未设周期的旧数值不作金额使用。额度和待确认额度沿用 monthly_tokens、unconfirmed_tokens 两个物理列。0 或待同步时暂停。first_use 只记录首次自动开通的阶段，开通成功、人工设置和恢复备份时清空。网关身份沿用，记录丢失后由管理员或导师确认重建并记录时间。设备密钥只存摘要，另存密钥末四位。sealed_key 为空值时尚未开通或等待确认，空串表示尚未启用网关，非空为绑定身份和网关的密文 |
| `Handoff` 本人设备 | codex_access | id, member, group, label, requested_at, challenge, credential, sealed_key, seen_at, online | 申请与设备凭证只存唯一摘要。设备消息密钥按成员、组和设备加密。首次上线才出现在本人列表。无任务正文或操作队列。撤销与恢复备份时删除 |
| `DeviceTicket` 网页连接票据 | codex_access | device, digest, expires_at | 摘要绑定登录会话，30 秒有效，兑换后删除，设备撤销时级联删除 |
| `Skill`、`SkillVersion` 组内 skill | agent_access | group, name（组内唯一）；skill, number, description, text, files（清单）, file（`.tar.gz`）, size, author, created_at | 每次改动一个版本，编号最大的在用 |
| `AgentKey` MCP 服务 | agent_access | id（随机 UUID）, member, group, client, system, registration, stamp, turn, old_until, created_at, seen_at, expires_at | 一次授权一行，不存令牌。registration 是客户端编号的摘要，stamp 是授权时账号状态的摘要，对不上就失效。turn 是续期的次数，上一次的续期令牌用到 old_until 为止。90 天没用过期。断开、账号状态变化和恢复备份时删除 |
| `User` 成员 | accounts | username（学号/工号）, name, group, role, phone, research_direction, must_change_password | 继承 `AbstractUser`；`AUTH_USER_MODEL = accounts.User` |
| `Project` 项目 | projects | group, name, leader, members, stage, status, description | (group, name) 唯一 |
| `ProjectLog` 项目进展 | projects | project, date, content, author | 只增 |
| `Dataset` 数据集 | datasets | owner, project（可空）, name, kind, description | 一条记录的一组文件，随记录创建；有修改历史 |
| `DataFile` 数据文件 | datasets | dataset, name（拖入文件夹时是相对路径）, file, size, sha256, uploaded_by | (dataset, name) 唯一；存储路径 `datasets/<id>/<uuid>`；无修改接口；没被已提交记录固定的本人可删 |
| `DatasetSnapshot` 数据集版本 | datasets | dataset, digest（版本码）, files | (dataset, digest) 唯一；记录提交时生成，文件清单相同则复用 |
| `Experiment` 实验与原始数据 | research | owner, project（可空）, title, date, equipment_item（台账设备，可空）, equipment（设备说明，文本）, specimen（试件说明）, specimen_items, params(JSON), steps, anomalies, dataset（自己的原始数据）, datasets（早期关联）, status, submitted_at | 有修改历史 |
| `ExperimentPhoto` 实验照片 | research | experiment, file, name, size, uploaded_by | 存储路径 `experiment-photos/<uuid>.<扩展名>`；草稿时增删 |
| `ProcessingRun` 数据处理 | research | owner, project（可空）, title, experiments, inputs（早期）, script_dataset / script_repo + script_commit + script_path / method（软件/方法说明）, method_version, params(JSON), environment, output_dataset, conclusion, status | 有修改历史 |
| `WeeklyReport` 周报 | reports | owner, week_start（周一）, status, submitted_at（第一次提交）；goals, done, findings, next_plan, experiments/datasets/runs 只有旧周报有 | (owner, week_start) 唯一；有修改历史 |
| `ReportPackage` 周报压缩包 | reports | report（一对一）, file, name, size, uploaded_at, files（文件清单）, ppt, deck（取出的 PPT）, preview, slides（页面图片）, pages, topics | 替换时换成新的一行；`file`、`deck` 存 `packages/reports/`，15 天后删除，不进备份 |
| `ReportTemplate` 周报模板 | reports | group（一对一）, file, name, size | 每组一份 |
| `ReportFeedback` 周报评语 | reports | report, author, content | 只增 |
| `Equipment` 设备 | equipment | group, code, name, model, category, location, custodian, status, purchase_date, calibration_due, notes | (group, code) 唯一；status 只有 可用 / 待检查 / 维修 / 停用，"使用中"按预约推算不入库；有修改历史；不删除 |
| `Booking` 设备预约 | equipment | equipment, user, project, kind（使用 / 维护）, start_at, end_at, purpose, cancelled_at | end_at > start_at；排他约束 `no_overlapping_bookings`：同一设备、未取消的 `tstzrange(start_at, end_at)`（`[)` 区间）不重叠，需要 `btree_gist` 扩展；取消只记 cancelled_at |
| `UsageReport` 使用登记 | equipment | booking（一对一）, condition（正常 / 异常）, description, photo, reported_at | 每个预约最多一条；照片存 `usage-photos/<uuid>.<扩展名>` |
| `Consumable` 耗材 | inventory | group, name, spec, unit, location, safety_stock, notes | (group, name, spec) 唯一；库存不入库，等于流水 quantity 之和 |
| `StockTxn` 出入库流水 | inventory | consumable, kind（入库 / 领用 / 退回 / 盘点调整）, quantity（带符号整数）, handler, project, note, created_at | quantity ≠ 0；只增不改 |
| `Access` AI 权限 | assistant | group, member, enabled, monthly_requests, changed_by, changed_at | (group, member) 唯一。零表示不另限网页请求次数，换组不带走授权 |
| `Usage` 网页用量 | assistant | access, request_id, model, state, created_at, input_tokens, cached_tokens, output_tokens | (access, request_id) 唯一。未知用量为空，缓存属于输入。无正文，删除会话后保留 |
| `Conversation` 对话 | assistant | access, title, updated_at | 以最近发问时间计算保留期 |
| `Turn` 问答 | assistant | conversation, usage, question, effort, answer, sources | 一次请求一轮，删除会话时级联删除 |
| `Attachment` 附件 | assistant | access, turn, created_at, name, size, original, preview, pages, text, truncated | 发送前 turn 为空。文件存储路径随机，删行提交后清理原件和预览 |

## 约定

- **外键删除策略**：指向用户、项目、数据集的外键一律 `PROTECT`。成员离组用 `is_active=False`，项目结束用 `status=closed`，科研数据不随人或项目删除。
- **修改历史**：`django-simple-history`（`HistoricalRecords`）记录每次保存的字段快照和操作者（`HistoryRequestMiddleware` 自动取当前用户）。多对多关联的变化不进入历史快照（限制，见 [修改历史](../.agents/notes/implemented/architecture/2026-11-16-change-history.md)）。
- **数据版本**：实验、处理记录的 `data_versions` 存 `{数据集 id: 版本码}`，提交时写入（旧周报也有，不再新增），算法见 `datasets/versions.py`。处理记录引用实验时固定的是那条实验的原始数据和它早期关联的数据集；固定的是提交人读得到的文件（自己的数据集是全部，队友的是已共享的那些）。非草稿记录固定的版本里的文件不能删除（`versions.locked_file_ids`）。项目成员按这些固定的版本读文件（`queries.shared_versions`），接口给他的文件数、大小、当前版本码和"提交后有新增"也按这些文件算。
- **编号**：`code` 不入库，由 `created_at` 年份 + 主键生成（`EX-2026-0018`、`DS-…`、`RUN-…`）。
- **数据范围**：个人数据通过 `owner__group_id` 判断所属课题组，不在每张表冗余 group 字段。
- **实验记录的设备**：`equipment_item` 是指向台账的可空外键，`equipment` 文本保留为"设备说明"，用于台账外的设备和第一期的旧记录；没有做数据迁移。见 [第二期设备与耗材](../.agents/notes/implemented/feature/2026-11-17-phase2-equipment-and-consumables.md)。
- **并发**：预约冲突靠排他约束（撞约束返回 409）；建预约和登记异常都先对 `Equipment` 行加锁；领用和盘点先对 `Consumable` 行加锁再汇总库存。

## 迁移规则

- 0001 迁移由主代理生成。子代理若修改本 app 模型，只生成本 app 的新迁移，不改别的 app，不改已提交的迁移。
- 合并后主代理执行 `makemigrations --check --dry-run`，确认没有遗漏或冲突的迁移。
