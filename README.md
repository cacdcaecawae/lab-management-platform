<div align="center">

<img src="frontend/src/assets/phase-icon.png" width="104" alt="Phase 标志">

# Phase

**科研资料存得住，课题组日常管得清。**

课题组自己部署的科研管理平台。<br>
实验记录、原始数据、设备预约、周报组会、采购报销放在一处，还能给每个人分配 AI 额度。

[![许可证 MIT](https://img.shields.io/badge/许可证-MIT-0071e3)](LICENSE)
[![最新版本](https://img.shields.io/github/v/release/cacdcaecawae/lab-management-platform?label=最新版本&color=7c4dcc)](https://github.com/cacdcaecawae/lab-management-platform/releases/latest)
[![自动检查](https://img.shields.io/github/actions/workflow/status/cacdcaecawae/lab-management-platform/ci.yml?branch=main&label=自动检查)](https://github.com/cacdcaecawae/lab-management-platform/actions/workflows/ci.yml)
<br>
![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178c6?logo=typescript&logoColor=white)
![Django 5.2](https://img.shields.io/badge/Django-5.2_LTS-0c4b33?logo=django&logoColor=white)
![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169e1?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ed?logo=docker&logoColor=white)

[功能](#功能) · [一键安装](#一键安装) · [部署与运维](docs/deployment.md) · [更新记录](https://github.com/cacdcaecawae/lab-management-platform/releases) · [反馈问题](https://github.com/cacdcaecawae/lab-management-platform/issues)

<img src="docs/images/hero.webp" alt="电脑上的工作台和手机上的 Phase AI">

<sub>截图里的人名和数据都是虚构的。</sub>

</div>

## 功能

<table>
<tr>
<td width="50%" valign="top">
<img src="docs/images/dataset.webp" alt="原始数据页，列出文件大小、SHA256 和引用它的实验">
<h3>实验与原始数据</h3>
原始文件连同 SHA256 一起留存，实验、数据和处理结果互相引用，能一路查回源头。记录提交后锁定，要改先请导师退回。
</td>
<td width="50%" valign="top">
<img src="docs/images/project.webp" alt="项目页的任务看板，分待办、进行中和完成">
<h3>项目与任务</h3>
进展、任务看板、里程碑和项目文件放在一页。分给你的任务会出现在自己的工作台上。
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/images/bookings.webp" alt="设备预约的周视图，不同设备用不同颜色">
<h3>设备预约</h3>
全组设备共用一张日历，同一时段不会约重。用完登记使用情况，校准到期的设备一键筛出。
</td>
<td width="50%" valign="top">
<img src="docs/images/purchase.webp" alt="采购申请详情，下面是初审和终审记录">
<h3>采购与报销</h3>
申请、初审、终审、到货到报销，每一步都有记录。按经费和类别统计，可以导出表格。
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/images/ai.webp" alt="Phase AI 对话，回答里带表格">
<h3>Phase AI</h3>
在网页上提问，可以附 Word、PDF 和图片，回答能下载成 Word。对话只有本人能看。
</td>
<td width="50%" valign="top">
<img src="docs/images/usage.webp" alt="AI 管理总览，有用量趋势、模型占比和成员排名">
<h3>AI 额度与用量</h3>
导师或管理员按人设置每周或每月的金额上限，用量、费用和模型占比一眼看清。
</td>
</tr>
</table>

### 离开实验室，接着用电脑上的 Codex

<img src="docs/images/codex.webp" alt="电脑和手机上的远程 Codex，右侧预览生成的图表">

从「本地 Codex」下载 [Windows 助手](clients/phase-codex/README.md)（[Mac 助手](docs/codex-mac.md)在签名和公证后提供），按提示授权后，就能在手机或另一台电脑的网页里继续本机对话，提问、审批操作、预览图片、PDF、Word 和表格。[远程连接说明](docs/codex-handoff.md)

### 其他模块

| 模块 | 能做什么 |
|---|---|
| 周报与组会 | 学生每周交一个压缩包，导师在线翻看其中的 PPT 并写评语；组会有议程、纪要和行动项 |
| 耗材与试样 | 出入库、安全库存提醒；试样和标准件的借用与归还 |
| 知识库 | 规程、手册和模板，每次上传都保留旧版本 |
| 成果归档 | 论文、专利、软件著作权和获奖，按年统计 |
| MCP 服务 | 让自己电脑上的 Codex、Claude Code、Cursor 等 AI 工具查待办、约设备、交周报 |
| 成员与账号 | 自助注册加审核、二次验证、按角色区分权限 |
| 系统管理 | 功能开关、存储与备份、邮件、网页一键更新、操作日志 |

AI 和 Codex 默认关闭，需要自己准备模型服务，见[接入说明](docs/ai-service.md)。其余功能装好就能用，也可以[分批开放](docs/deployment.md#分批开放功能)。

## 一键安装

需要一台装好 Docker（带 compose 插件）、git 和 curl 的 Linux 电脑，Windows 在 WSL 里运行：

```bash
curl -fsSL https://raw.githubusercontent.com/cacdcaecawae/lab-management-platform/main/scripts/install.sh | bash
```

装好后打开 <http://localhost:8090>，用终端里打印的账号 `ops` 和一次性密码登录。

默认只有这台电脑能打开，而且是 HTTP。让别的电脑访问、改端口或安装目录，见[安装参数](docs/deployment.md#一键安装)；放到公网前，先配好[正式域名 HTTPS](docs/deployment.md#正式域名-https可选)。只想在 Windows 上试一试，见[本机试用](docs/deployment.md#本机试用和服务器上同一套)。

## 部署与运维

完整说明在 [docs/deployment.md](docs/deployment.md)：

| 要做的事 | 看哪里 |
|---|---|
| 第一次登录后建课题组、开账号 | [首次使用](docs/deployment.md#首次使用) |
| 手动部署、更新、回退 | [服务器部署](docs/deployment.md#服务器部署单机) |
| 每天加密备份、恢复、换新机器 | [备份与恢复](docs/deployment.md#备份与恢复) |
| 域名和证书，同机放其他网站 | [正式域名 HTTPS](docs/deployment.md#正式域名-https可选)、[同一台服务器上的其他站点](docs/deployment.md#同一台服务器上的其他站点可选) |
| 附件存到 NAS | [NAS 作为附件主存储](docs/deployment.md#nas-作为附件主存储可选) |
| 发通知邮件 | [学校邮箱怎么配](docs/mail-setup.md) |
| 接入模型服务和 Codex | [AI 服务](docs/ai-service.md)、[本地 Codex](docs/deployment.md#本地-codex)、[Phase AI](docs/deployment.md#phase-ai)、[MCP 服务](docs/deployment.md#mcp-服务可选) |
| 二次验证、登录记录和操作日志 | [账号与安全](docs/deployment.md#账号与安全) |

## 本地开发

前置：Docker、Python 3.12、Node.js 22.18+。

```bash
cp .env.example .env              # 按需修改
docker compose up -d db           # 只启动 PostgreSQL

# 后端
cd backend
python -m pip install -r requirements-dev.txt
python manage.py migrate
python manage.py createsuperuser  # 运维账号：登录网页后进入"系统管理"
python manage.py runserver        # http://127.0.0.1:8000

# 前端（另开终端）
cd frontend
npm ci
npm run dev                       # http://localhost:5173 ，/api 与 /admin 代理到 8000
```

### 测试

```bash
cd backend && python -m pytest       # 需要 PostgreSQL 在运行
cd frontend && npm test && npm run build
```

浏览器里的端到端验证（隔离实例，给 AI 代理用）：见 `.claude/skills/verify-lab/SKILL.md`。

### 目录

```
backend/    Django 项目：config/ 配置，core/ 公共底座，其余每个目录是一个业务模块
frontend/   Vue 3 网页：src/modules/<模块>/ 按业务分目录，登录、注册等公共页面在 src/views/
clients/    Windows 和 Mac 配置助手
infra/      Nginx、Dockerfile、生产 Compose 和服务器 .env 模板
docs/       部署、架构、数据库、接口约定、开发计划、邮件配置，images/ 是本页的截图
scripts/    一键安装、更新、备份、恢复、本机试用，check.sh 是完整检查
.github/    推送和 PR 时跑完整检查，推送 vX.Y.Z 标签时发版
.agents/    技术决策笔记
.claude/    给 AI 代理用的 Skill
```

### 设计文档

[系统架构](docs/architecture.md) · [数据库与模型](docs/database-design.md) · [API 约定](docs/api-contract.md) · [界面规范](DESIGN.md) · [开发计划](docs/development-plan.md) · [待开发清单](docs/backlog.md)

技术决策记在 `.agents/notes/`，写法见 [AGENTS.md](AGENTS.md)。

## 反馈

问题和建议发到 [Issues](https://github.com/cacdcaecawae/lab-management-platform/issues)。发现安全漏洞请不要公开，按[安全问题报告](SECURITY.md)私下告诉维护者。

## 许可证

[MIT](LICENSE)。`.claude/skills/write-notes-like-deepseek/` 改编自 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（MIT），见该目录下的 LICENSE。
