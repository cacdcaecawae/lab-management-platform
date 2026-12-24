# Phase

Phase 是课题组内部使用的科研管理平台：成员与项目、实验记录、原始数据与处理记录、周报与反馈、设备预约与耗材、采购审批与报销统计、知识库、组会、成果归档，以及运维用的系统管理。设计文档见 `docs/`，技术决策见 `.agents/notes/`（写法见 `AGENTS.md`）。

技术栈：Vue 3 + TypeScript + Element Plus ｜ Django 5.2 LTS + DRF ｜ PostgreSQL ｜ Docker Compose。

许可证：[MIT](LICENSE)。`.claude/skills/write-notes-like-deepseek/` 改编自 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（MIT），见该目录下的 LICENSE。

## 一键安装

在装好 Docker（带 compose 插件）、git 和 curl 的电脑上，一条命令装好 GitHub 上最新发布的正式版本：

```bash
curl -fsSL https://raw.githubusercontent.com/cacdcaecawae/lab-management-platform/main/scripts/install.sh | bash
```

- 支持 Linux。Windows 在 WSL 里运行（Docker Desktop 打开 WSL 集成）。暂不支持 Mac：装好以后的更新和每日备份脚本在 Mac 上还不能运行。
- 需要访问 `api.github.com` 并拉取发布镜像。安装会自动启动[文档预览](#文档预览)，无需另装 Office。即使暂未开放 AI，也请为转换镜像多留约 1 GiB 磁盘。
- 脚本依次：下载仓库并切到最新发布的版本 → 生成 `.env`（随机密钥和密码，只有本人能读，按 HTTP 配好）→ 拉取这个版本的镜像 → 在安装目录旁边建备份仓库 → 启动，核对运行的镜像和监听地址 → 新建运维账号 `ops`，打印一次性密码，第一次登录必须改。
- 端口、版本、数据库用户名等都以生成的 `.env` 和 Compose 文件里的默认值为准，终端里导出的同名变量（例如 `HTTP_PORT`、`APP_VERSION`、`POSTGRES_USER`）不起作用。
- 默认装在当前目录的 `lab-management-platform/`，只有这台电脑能打开 <http://localhost:8090>。参数加在 `bash -s --` 后面：

  ```bash
  curl -fsSL https://raw.githubusercontent.com/cacdcaecawae/lab-management-platform/main/scripts/install.sh | bash -s -- --host 192.168.1.20 --port 80 --dir /srv/lab-management-platform
  ```

  `--host` 让别的电脑用这个 IP 或域名访问，`--port` 改端口，`--dir` 改安装目录。已经 clone 了仓库的，在仓库里运行 `bash scripts/install.sh`，就装在这份仓库里；国内打不开 `raw.githubusercontent.com` 时也这样装。
- 装好后是 HTTP，只在内网或 VPN 里用；放到公网前，先按下文"正式域名 HTTPS"配好证书。
- 备份和网站在同一块硬盘上：换到第二块硬盘或 NAS 见下文"备份与恢复"。安装时已把每天备份和更新助手写进当前用户的 crontab（`crontab -l` 查看）。
- 更新可在「系统管理 → 版本」点「立即更新」，或进入安装目录运行 `bash scripts/update.sh <新版本号>`。第一次升级到自带预览的版本，先看[服务器部署](#服务器部署单机)。使用自己的镜像仓库时，请同步后端、文档预览、前端的发布标签，安装前执行 `export IMAGE_PREFIX=<镜像仓库前缀>`，脚本会写入 `.env` 供更新使用。PostgreSQL 和 restic 从 Docker Hub 拉取。
- 若提示安装器与最新正式版本不匹配，请按提示进入已下载的正式版目录，运行 `bash scripts/install.sh` 并沿用原端口和主机名。
- Docker 上已经有 Compose 项目 `infra` 的数据卷或容器（同名的数据卷带不带标签都算，也可能属于别的应用，脚本不会动它们）、查不出有没有、目录已经装过、备份目录已存在、这台电脑的 Docker 上另一个安装正在进行（不论在哪个目录）时，脚本直接停下，不覆盖任何东西。安装被强行中断后，如果提示有另一个安装正在进行，确认没有在运行，再 `docker network rm lab-platform-install`。

## 本机试用（和服务器上同一套）

前置：装好 Docker Desktop 并启动。在仓库根目录打开 PowerShell：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\trial.ps1 up      # 构建并启动，第一次要几分钟
powershell -ExecutionPolicy Bypass -File scripts\trial.ps1 admin   # 新建运维账号：依次输入用户名、邮箱（可直接回车）、密码两遍
```

- 平台：<http://localhost:8090>；本机收件箱：<http://localhost:8025>，平台发出的每封邮件都能在这里看到。
- 第一次使用：
  1. 用运维账号登录，先改密码，之后进入"系统管理"。
  2. "邮件"页：SMTP 服务器填 `mailpit`，端口 `1025`，加密方式选"不加密"，账号填一个邮箱地址（例如 `lab@example.edu`，作为发件人），授权码随便填。点"保存"，再点"发送测试邮件"，到本机收件箱里查看；收到后打开"启用邮件"再保存。
  3. "课题组"页新建课题组；"账号"页开通导师（勾上"终审人"的才做采购终审）和管理员（任何人都可以加"管理员"标签）。要收通知的人记得填邮箱。
  4. 管理员登录（首次登录要改密码），在"成员"里新建学生；学生登录后试用各项功能。
- 换成学校邮箱：按 [docs/mail-setup.md](docs/mail-setup.md) 在"系统管理 → 邮件"里填学校的 SMTP，发一封测试邮件就知道能不能用。
- `scripts\trial.ps1 down` 停止（数据保留）；`scripts\trial.ps1 reset` 删除全部试用数据，从头再来；`scripts\trial.ps1 logs` 看日志。
- 说明：
  - 只监听本机地址，同一网络里的其他电脑访问不到；只有 HTTP。
  - 数据库和上传的文件分别在 Docker 卷 `lab-trial_pgdata`、`lab-trial_labdata` 里。
  - 本机没有每周一的财务提醒定时任务，可以在"报销与统计 → 统计"里点"发送财务提醒"手动发送。
  - 8090 端口被占用时，把 `trial.env.local` 里的 `HTTP_PORT` 和 `DJANGO_CSRF_TRUSTED_ORIGINS` 两处端口一起改掉，再运行 `up`。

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

首次使用：用运维账号登录网页（首次登录要先改密码），在"系统管理"里新建课题组、开通导师账号并给需要的人加"管理员""终审人"标签（终审人也能在"成员"页给本组账号加管理员），学生由各组管理员在"成员"页新建（或用 `import_members` 命令批量导入），新建的成员首次登录必须修改初始密码。也可以让学生自己注册：管理员在"成员"页打开"允许学生用链接注册"，把链接发到组里的群，学生用链接填学号、姓名和密码申请，管理员在同一页逐个或一键通过，通过后就能登录。`/admin/` 后台仍然保留，用于删除数据集这类少见的操作，它能看到并修改所有课题组的数据，所以不在对外的端口上：只在服务器本机的 `http://localhost:8091/admin/`（`.env` 的 `ADMIN_PORT` 可改）。从自己电脑打开先建 SSH 隧道 `ssh -L 8091:127.0.0.1:8091 用户@服务器`，再在浏览器打开同一个地址。安装时打印的一次性密码要先在网页上改掉，才能进后台。

## 测试

```bash
cd backend && python -m pytest       # 需要 PostgreSQL 在运行
cd frontend && npm test && npm run build
```

浏览器里的端到端验证（隔离实例，给 AI 代理用）：见 `.claude/skills/verify-lab/SKILL.md`。

## 服务器部署（单机）

前置：Linux 服务器，装好 Docker（带 compose 插件）和 git。镜像由 GitHub 在每次发版时构建，放在 ghcr.io，服务器上不用编译。

首次安装用上面的"一键安装"。要自己逐项配置时，手动安装（版本号见 GitHub 的 Releases 页）：

```bash
git clone https://github.com/cacdcaecawae/lab-management-platform.git /srv/lab-management-platform
cd /srv/lab-management-platform
read -r -p "要安装的正式版本（含 v） " version
git checkout "refs/tags/$version"
cp infra/server.env.example .env        # 逐项填写；APP_VERSION 写上一行的版本
docker compose -f infra/docker-compose.prod.yml --env-file .env pull
docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --no-build
docker compose -f infra/docker-compose.prod.yml --env-file .env exec backend python manage.py createsuperuser
```

启动后，在安装目录运行 `docker compose -f infra/docker-compose.prod.yml --env-file .env ps backend`，**等后端状态变为 `healthy`**。请沿用启动时的项目名和全部 `-f` 参数，包括启用的 HTTPS 或 NAS 配置。首次从旧版升级仍由旧脚本验收，请在升级后核对一次。

后端会单独重启退出的 AI 检测和设备中继进程。容器每 20 秒检查网站响应、设备中继和 AI 检测循环，不会额外调用模型。持续显示 `unhealthy` 时，用同一条命令把 `ps backend` 换成 `logs --tail 100 backend` 查日志，或换成 `exec -T backend python -m config.production --check` 立即检查。进程仍在但没有响应时，Docker 只标记异常，不会自动重启整站。

**首次升级到自带预览的版本前**，请确认目标版本已在 GitHub Releases 发布。旧更新脚本只会预拉取前端和后端，请在停站前进入安装目录，先下载同版本的预览镜像。若拉取失败，先检查仓库和磁盘，保持原站运行。

```bash
read -r -p "目标正式版本（含 v） " target
prefix=$(sed -n 's/^IMAGE_PREFIX=//p' .env | tail -n 1)
docker pull "${prefix:-ghcr.io/cacdcaecawae/lab-management-platform}/backend:preview-$target"
```

仅当原站手动追加过 `infra/docker-compose.ai.yml` 时，先在维护窗口从 `COMPOSE_FILE` 移除这一项，保留原项目名、生产文件、HTTPS、NAS 等其余配置和原版本。在旧版目录运行 `docker compose --env-file .env up -d --no-deps --no-build --force-recreate backend`，再运行 `docker compose --env-file .env restart web`，确认能登录。此举会短暂停站，让更新脚本从后端容器读到新的文件列表。升级完成前文档预览暂时关闭。

更新：运维账号在"系统管理 → 版本"看到新版本后，点"立即更新"，页面会显示进度，完成后自动刷新。也可以在服务器上运行：

```bash
cd /srv/lab-management-platform &&
  read -r -p "目标正式版本（含 v） " target &&
  bash scripts/update.sh "${target:?请指定已发布的版本}"
```

- "立即更新"由服务器上的更新助手 `scripts/update-agent.sh` 执行：当前用户的 crontab 每分钟启动它一次，它每 2 秒看一次网页上有没有更新请求，有就运行上面的 `update.sh`，用正在运行的网站的同一套 Compose 文件和项目名。容器不拿 Docker 的控制权。一键安装已经装好了它；v0.1.3 及更早装的站点，先用命令更新到带它的版本，再在安装目录运行一次 `bash scripts/update-agent.sh --install`（同时补上每天备份）。日志在安装目录的 `run/update/update.log`。助手没在运行时，页面显示命令。

- 通过 SSH 运行时请在 `tmux` 或 `screen` 里运行：新版本开始启动后断线，脚本会被中断，网站可能停着。启动之前断线，脚本会恢复原版本。
- 更新前先核对版本是有 Git 祖先关系的较新正式标签并检查 Compose、备份仓库和迁移记录，再拉取镜像、停站备份。不支持用更新命令直接降级。备份命令成功并返回快照编号后，脚本才切换部署文件。新版本启动前遇到错误或按 Ctrl-C，脚本会尝试恢复原版本。更新和回退都要等网站能访问（最多 3 分钟），并核对 backend、web 和 ai-preview 实际运行的镜像版本。
- 新版启动后，验收期间可能已有用户写入。验收失败会先停止网站。只有数据库迁移名单与更新前完全相同时，脚本才自动切回旧版。迁移已变或暂时无法核对时，数据库、上传文件以及新版部署保留在现场，日志给出原版本、新版与更新前快照。
- 手动恢复前，回到原部署目录，使用与上线时相同的 Compose 项目名、配置文件和 `.env`。以下以同时启用 HTTPS 和 NAS 为例；只保留实际使用的覆盖文件。项目名可从现有 db 容器的 `com.docker.compose.project` 标签核对。

  ```bash
  export COMPOSE_PROJECT_NAME=实际部署项目名
  export COMPOSE_FILE=infra/docker-compose.prod.yml:infra/docker-compose.https.yml:infra/docker-compose.nas.yml
  export ENV_FILE=.env
  unset APP_VERSION
  ```

  若确认新版尚未启动，切回原 Git 版本并改回 `.env` 中的版本，运行 `docker compose --env-file "$ENV_FILE" up -d`。如果新版可能已接收写入，先保持停站，暂停定时清理，在独立位置保存当前数据库导出和上传文件，并核对更新窗口内的新记录。在隔离环境确认恢复与补回写入的方案后，才切回选定版本；如确需回到更新前的数据库，使用 `bash scripts/restore.sh <日志中的快照编号> --db-only`。恢复会覆盖当前数据库。保存现场时请勿对唯一的更新前快照执行清理。
- 更新时只停 backend（所有写入都经过它），web 留着显示进度页；页面上的保存会失败，不会写进数据库。

备份与恢复：

- `.env` 里设 `BACKUP_REPO`（另一块硬盘上已存在的绝对路径）和 `BACKUP_PASSWORD`。备份用 restic，在容器里运行，服务器不用另装；加密、增量、去重。**密码丢了备份就打不开**，要另外抄一份保存。 首次在已核实的空目录建仓时，请显式运行 `bash scripts/backup.sh --init`。常规备份不会自动创建仓库，读取配置失败直接退出。使用 NAS 时，在同一 `.env` 中填写实际挂载点 `BACKUP_MOUNTPOINT`（例如 `/mnt/nas`）；请勿并发卸载或更换挂载。

- 配置 `BACKUP_MOUNTPOINT` 时，首次初始化（或接入已有仓库）后，在确认挂载目标确实是预期 NAS 仓库的情况下，交互运行 `bash scripts/backup.sh --repo-id`，把返回的完整 64 位小写仓库 ID 保存到**同一** `.env` 的 `BACKUP_REPO_ID`。不要从尚未核实的挂载或失败日志复制 ID。常规备份、恢复、更新遇到缺失或不同的 ID 都会在导库或停站前退出，即使另一个仓库使用同一密码。非挂载点部署可省略此项以保留原行为，也可以主动设定以固定仓库。已固定仓库 ID 时，`--init` 不会新建替代仓库。仓库迁移时，单独核对新仓库身份，再有意更新配置；不要让计划任务自动发现或覆盖 ID。
- 每天备份一次。最近 14 天的备份全部保留（包括更新前和手动做的），更早的保留每天一份 30 天、每月一份 12 个月。一键安装已经写好了定时任务；手动安装的在安装目录运行一次 `bash scripts/update-agent.sh --install`，或者在宿主机 `crontab -e` 加一行：

  ```cron
  30 2 * * * cd /srv/lab-management-platform && bash scripts/backup.sh >> /var/log/lab-backup.log 2>&1
  ```

- 从 v0.1.5 或更早版本首次升级已启用 NAS 的站点，请从本安装目录后端容器的 Compose 标签核对并导出完整的 `COMPOSE_FILE` 和 `COMPOSE_PROJECT_NAME`，再从终端运行 `bash scripts/update.sh 目标版本`。旧版网页更新助手按 web 容器选择配置，启用 NAS 后它的标签可能仍只有基础文件。
- 备份、恢复、更新脚本用的 Compose 文件和项目名，以这个安装目录正在运行的网站后端容器为准：打开 HTTPS 或 NAS 以后，定时任务不用另写 `COMPOSE_FILE`。下面这些情况脚本什么都不做就退出：终端里导出的 `COMPOSE_FILE`、`COMPOSE_PROJECT_NAME` 和网站用的不一致（比如少了 NAS 那份）；`LAB_NAS_ROOT` 不是网站正在用的 NAS 目录；查不到 Docker；项目名是本机另一个目录的网站。目录里没有网站（没启动过，或者 `down` 掉了）时，备份、恢复、更新也不执行，除非用 `COMPOSE_FILE` 写明。换新机器时按下面的步骤先启动空站再恢复，不受影响。

- 列出备份：`bash scripts/restore.sh`；恢复：`bash scripts/restore.sh <快照编号或 latest>`，同时恢复数据库和上传的文件，加 `--db-only` 只恢复数据库。数据库先恢复到一个新库（这一步网站照常运行，失败了什么都没变），再停止网站，以单个 PostgreSQL 事务换上它。任一步换名失败都不提交；仅确认原库仍在且并非内部升级回退时，脚本才尝试启动原站。原来的数据库改名为 `before_restore_<时间和随机后缀>`，等文件恢复完、网站能访问后才删除。本地 Codex 用量归属有待核对时保留原库。中途失败（例如磁盘满了）它会留着，处理好原因后重新运行恢复即可。确认不再需要后删除：`docker compose -f infra/docker-compose.prod.yml --env-file .env exec db sh -c 'dropdb -U "$POSTGRES_USER" before_restore_<时间>'`。
- 恢复前，终端会显示安装目录、实际 Compose 项目、配置的网址、快照编号及时间，以及要覆盖的内容。加 `--yes` 时也会打印。手工在一台机器安装多套平台时，请逐项核对。
- 服务器坏了、换新机器：要有两样东西，备份盘和一份 `.env`。所以平时就把 `.env` 另存一份到服务器以外（它含备份密码和密钥，像密码一样保管）。新机器上不要运行一键安装，它会生成新的密钥和新的备份仓库，打不开原来的备份。按下面的步骤做（版本号换成备份时运行的版本，"系统管理 → 版本"或更新日志里有）：

  ```bash
  git clone --branch v0.1.1 https://github.com/cacdcaecawae/lab-management-platform.git
  cd lab-management-platform
  cp /保存的/.env .env && chmod 600 .env    # 备份盘挂到 .env 里 BACKUP_REPO 的同一路径，或者改这一项
  docker compose -f infra/docker-compose.prod.yml --env-file .env pull
  docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --no-build --wait
  bash scripts/restore.sh latest
  ```

  恢复完成后，用原账号登录，核对记录、原件和已存预览。在已开放 AI 的站点按[文档预览](#文档预览)另传一份测试文件。转换容器只在临时目录工作，无须单独还原。备份里没有周报压缩包，换了服务器后最近 15 天的压缩包和 PPT 下载不了，需要时请学生重交，预览图和评语都在。最后按上面加回每日备份定时任务。
- 开发手册要求每月在测试机上还原一次，抽查几条记录和文件。没有还原验证过的备份不算可靠。
- 结果在网页上看：运维账号打开"系统管理 → 存储与备份"，显示最近一次成功的备份（时间、快照编号）、最近一次失败、最近一次恢复演练。超过 26 小时没有成功的备份，或超过 35 天没有通过的演练，标为"逾期"，侧栏"存储与备份"后面出现红色"需处理"。同一页还有附件所在磁盘的用量和各课题组、各模块的文件大小。备份通过一次性 backend 容器写结果；演练只通过本安装目录识别到的后端容器写结果；写不进去只打印一行提示，不改变备份或演练本身的结果，这时页面会显示逾期。刚装好、还没加定时任务时显示"尚无成功备份"。
- 要接收失败提醒，运维先改完初始密码，在「系统管理 → 邮件」测试并启用发信，再到「账号与安全」绑定或验证收件邮箱。备份或恢复演练记录失败结果后，站点向符合条件的在用运维账号密送一封邮件。邮件只指出任务、时间和排查入口。两种任务分别限频，首次失败尝试发信后，一小时内重复失败只记录。任务成功后再次失败会重新提醒。发信超时也算一次尝试，先看「邮件」里的最近错误。
- 另设站外监控，定期从外部检查公开登录页的 HTTPS 和页面内容，并在独立主机检查备份最近成功时间（每日任务超过 26 小时告警）和演练结果。任务未启动、站点识别失败、演练挂载点预检失败、Docker 或数据库不可用时，可能连失败记录都没有。站点宕机或 SMTP 故障时需要其他通知渠道。
- 每天的备份里，数据库导出和文件是先后读取的，网站一直在运行：两步之间被删除的附件，恢复后会缺这一个文件。更新前的那次备份是停了网站做的，没有这个问题。

- 隔离恢复演练：先检查 Docker 存储空间至少可容纳一份解压后的数据库，在测试机用合成备份验收；再按需要在服务器运行 `bash scripts/restore-drill.sh v0.1.0 latest 20`（将版本换为与该快照兼容的 backend 发行版镜像）。无 Web 端口，不调用生产恢复脚本，备份仓库只读。每类上传文件最多抽 20 个；未抽到、未纳入样本的文件不算已验证。脚本以非零退出报告失败。
- 演练使用 restic 无锁只读方式，不能与 `forget --prune`、修复或其他仓库维护重叠；安排在不同维护窗口。以下只示例，不会自动安装任务，也需要维护所选镜像版本：

  ```cron
  0 4 1 * * cd /srv/lab-management-platform && bash scripts/restore-drill.sh v0.1.0 latest 20 >> /var/log/lab-restore-drill.log 2>&1
  ```


**维护者发版**时，在 `main` 打正式标签 `vX.Y.Z` 并推送。GitHub Actions 先检查同一条提交，通过后依次发布 `backend:preview-vX.Y.Z`、`backend:vX.Y.Z` 和 `web:vX.Y.Z`，再生成发布说明。镜像前缀是 `ghcr.io/cacdcaecawae/lab-management-platform`。首次发布后确认 backend 和 web 两个包均可公开拉取，预览镜像使用 backend 包的独立标签。

其他：

- 不设 `APP_VERSION` 时，`up -d --build` 从源码构建。后端和前端用 `local`，预览用 `preview-local`。本机试用的 `scripts/trial.ps1 up` 会一同构建、启动。
- 数据：数据库在卷 `pgdata`，上传文件在卷 `labdata`。`scripts/backup.sh` 备份数据库和 `labdata` 里的 `files/`，不备份 `packages/` 里的周报压缩包，它们满 15 天就删除。
- 默认只启用 HTTP。没有 HTTPS 时必须设 `DJANGO_SECURE_COOKIES=0` 才能登录，且只能在校内网 / VPN 内使用；不要把这套默认配置直接开放到公网。正式 HTTPS 见下文。
- 上传上限 2GB（`MAX_UPLOAD_SIZE` 与 Nginx `client_max_body_size` 需同时调整）。
- 登录限速按"账号 + 来源地址"计数，来源地址取 Nginx 追加在 `X-Forwarded-For` 末尾的那一段（`config/settings.py` 的 `REST_FRAMEWORK["NUM_PROXIES"] = 1`）。学校统一 HTTPS 网关或其他多层代理不适用下面的直连配置，由网络管理员核实可信代理链、正确传递 HTTPS 和客户端地址，并按实际跳数配置；不要直接照搬。
- 邮件（设备异常、采购审批、财务提醒）：运维账号在"系统管理 → 邮件"里填 SMTP，点"发送测试邮件"确认能发，再打开"启用邮件"。没启用时只有工作台提醒。授权码存在数据库里（页面和接口都不返回），数据库备份里也带着它。学校邮箱怎么填、发不出去怎么查，见 [docs/mail-setup.md](docs/mail-setup.md)。
- 每周一 9:00 的财务提醒由宿主机定时任务触发，应用里没有常驻调度进程。先填好财务邮箱（运维在"系统管理 → 课题组"，或各组管理员在"报销与统计 → 统计 → 财务邮箱"），然后在宿主机 `crontab -e` 加一行（路径换成实际的仓库目录）：

  ```cron
  0 9 * * 1 cd /srv/lab-management-platform && docker compose -f infra/docker-compose.prod.yml --env-file .env exec -T backend python manage.py send_finance_reminder >> /var/log/lab-finance-reminder.log 2>&1
  ```

  忘了配置也不会出错，只是没有每周提醒；管理员可以在"报销与统计 → 统计"里点"发送财务提醒"手动发。

### 正式域名 HTTPS（可选）

这套配置用于 **单台 Linux 服务器直连公网、由自带 Nginx 终止 TLS**。运维先确认域名、主机位置和网络策略，按部署地及校方要求确认是否需备案和办理手续。让所用域名只解析到能到达该服务器的地址（配置了 AAAA 就必须同时验证 IPv6）。HTTP-01 时外部须能访问 TCP 80，正式网站还须能访问 443；若学校网关终止 TLS 或不能开放 80，先由网络管理员确定替代方案，不要执行下列步骤。域名和网络未落实前，继续使用私网 HTTP 或 VPN。

1. **只启动 ACME 引导页。** 使用已经包含本节配置的新版本。复制模板，在 `.env` 设置 `HTTPS_DOMAIN`（完整域名、不含协议或端口）和 `HTTP_PORT=80`。下面的 `domain` 必须与 `HTTPS_DOMAIN` 一致。默认 `ACME_WEBROOT=/srv/lab-certbot/www` 和 `ACME_CERT_ROOT=/etc/letsencrypt`，先创建 webroot；已有站点应安排维护窗口，切到引导期间只对外提供挑战文件，其他 URL 返回 503，不曝光 HTTP 登录。若曾导出 TLS 的 `COMPOSE_FILE`，引导时以这里显式的两个 `-f` 为准。

   ```bash
   domain='你的正式域名'
   sudo install -d -m 0755 /srv/lab-certbot/www/.well-known/acme-challenge
   docker compose --env-file .env -f infra/docker-compose.prod.yml -f infra/docker-compose.acme.yml up -d --no-deps web
   sudo certbot certonly --webroot -w /srv/lab-certbot/www --cert-name "$domain" -d "$domain"
   ```

   签发前可放一个无敏感数据的测试文件，由独立网络检查 `http://<域名>/.well-known/acme-challenge/<文件名>` 能取到，而非应用主页。如果改用非默认目录，Certbot 的 `-w`（以及必要时 `--config-dir` 和续期配置）必须与 Compose 挂载一致。证书私钥不要复制到仓库或放到 webroot。

2. **证书存在后启用 HTTPS。** 必须有 `live/<域名>/fullchain.pem` 和 `privkey.pem`，仅该域名的 `live/` 和 `archive/` 目录只读挂载（保留 Certbot 管理的符号链接，不挂载账户凭据）。不要同时叠加 ACME 引导和 HTTPS。HTTPS 配置自动用 `HTTPS_DOMAIN` 限制 Django 的 Host/CSRF Origin、开启 Secure Cookie，HTTP 只保留挑战文件，其他业务路径跳固定域名。变量不加引号，避免 Bash 运维脚本读取 `.env` 时将引号视为域名的一部分。

   ```bash
   export COMPOSE_FILE=infra/docker-compose.prod.yml:infra/docker-compose.https.yml
   docker compose --env-file .env config --quiet
   docker compose --env-file .env up -d
   curl --fail --silent --show-error -o /dev/null "https://$domain/api/auth/csrf/"
   ```

   运维用外部真实网络检查证书链、域名、时钟、HTTP 固定跳转、TLS 和登录的 Secure Cookie。从容器外访问 `/healthz` 应拒绝。更新和恢复在 web 容器内以证书域名及系统信任链校验真实 HTTPS 监听，要求 Django 返回 204。浏览器还要检查 `/login` 的响应头含 `Content-Security-Policy`，`Server` 不含版本号。验证登录、PDF 预览和已开通的远程连接。发布前如需第三方 TLS 评级，先取得该域名的检测许可。

   HSTS 默认 300 秒。确认域名、证书和自动续期稳定后，可在 `.env` 中设置 `HTTPS_HSTS_MAX_AGE=31536000`，沿用上面的 Compose 配置执行 `docker compose --env-file .env up -d --no-deps web`，核对 `/login` 的 `Strict-Transport-Security`。浏览器会记住一年内使用 HTTPS，回退到 HTTP 会影响已有访客。不要贸然加 `includeSubDomains` 或 preload。

3. **让 Certbot 续期并重载 Nginx。** 使用宿主机安装的 Certbot 自带 timer 或已有的等效定时任务，不要重复开多个。用只针对该证书的可执行 deploy hook：放在默认 `/etc/letsencrypt/renewal-hooks/deploy/lab-nginx`，按实际绝对路径和正式域名替换；自定义 Certbot 配置目录时应使用对应 hook 目录。仅成功续期后重载，先 `nginx -t`；将续期失败/证书到期纳入运维告警。

   ```sh
   #!/bin/sh
   set -eu
   case " ${RENEWED_DOMAINS:-} " in
     *" 你的正式域名 "*) ;;
     *) exit 0 ;;
   esac
   cd /srv/lab-management-platform
   export COMPOSE_FILE=infra/docker-compose.prod.yml:infra/docker-compose.https.yml
   docker compose --env-file .env exec -T web nginx -t
   docker compose --env-file .env exec -T web nginx -s reload
   ```

   配置后由运维运行 `sudo certbot renew --cert-name "$domain" --dry-run --run-deploy-hooks` 验证挑战和重载；成功后再看实际 timer 日志，检查线上仍提供期望的证书。参见 [Certbot 续期与钩子文档](https://eff-certbot.readthedocs.io/en/stable/using.html)。

HTTPS 启用后，**备份、恢复、更新、运维 Compose 和续期钩子始终带上同一套 `COMPOSE_FILE` 和项目名**。备份、恢复、更新脚本会自己按运行中的网站取；运维 Compose 命令和续期钩子的定时任务要单独写明，不能依赖交互式 shell 的 export。先在已支持本配置的版本上开启 HTTPS，更新脚本在停站前拒绝缺少 HTTPS 配置的目标版本，自动回退只面向支持该覆盖文件的版本。要跨过第一个支持 HTTPS 的版本，须提前安排维护窗口，先备份，手工准备旧版兼容的 TLS 终止/恢复方案（或暂时关闭外部入口，仅在私网恢复），不要自动降级成公开 HTTP。此前在浏览器启用的 HSTS 仍会生效。

### 同一台服务器上的其他站点（可选）

只在 HTTPS 下有。80 / 443 由本站的 web 容器独占，别的静态网站经它按域名分流：容器把宿主的 `/srv/lab-sites`（`.env` 的 `LAB_SITES_ROOT` 可改）只读挂到同一路径，并 include 其中的 `*.conf`。没有这个目录时 Docker 建一个空的，本站照旧。

1. 目录只给装网站的那个用户写：`.conf` 里能写任何 Nginx 指令，等于本站的运维权限。
   ```bash
   sudo install -d -o "$USER" -m 755 /srv/lab-sites
   ```
2. 每个站点一个 `/srv/lab-sites/<名字>.conf`（自己的 `server` 块，`server_name` 写死），文件放在 `/srv/lab-sites/<名字>/`。
3. 证书把站点域名加进本站那一张（容器只挂了这一张）：HTTP 挑战由本站的 80 端口应答，续期、续期后重载照旧；站点配置用 `/etc/letsencrypt/live/<HTTPS_DOMAIN>/` 下的证书。
   ```bash
   sudo certbot certonly --webroot -w /srv/lab-certbot/www --cert-name "$domain" -d "$domain" -d <站点域名>
   ```
4. 改了站点的 `.conf` 先检查再重载（带上同一套 `COMPOSE_FILE`）。**坏的站点配置会让本站的 Nginx 起不来**；更新后起不来时，先把站点的 `.conf` 挪走。
   ```bash
   docker compose --env-file .env exec -T web nginx -t && docker compose --env-file .env exec -T web nginx -s reload
   ```

### 连接 Magpie 与检测模型

从「系统管理 → AI 服务」连接，参见[同机网络、异机 HTTPS 与定时试问](docs/ai-service.md)。同机把已启动的 Magpie 以别名 `magpie` 加入 Phase 的专用网络，页面已填好地址。其他服务器可填带可信证书的公网 IP 或域名。填管理密钥，选课题组，保存。已开放 AI 的组内，在籍成员默认每人每月 10 美元。新生通过审核即可用，已设额度、停用和暂停核对的记录保持不变。模型由 Magpie 管理，网页读取成员可见目录，本地由客户端选择。网页和本地共用成员开关和金额，设备密钥由本人按需领取。

检查连接只读目录。试问一次和持续检测会消费独立的检测密钥的额度，需单独确认。持续检测默认关闭，全站按一个模型展示最近 24 小时的成功率、响应时间和失败原因。管理员和导师从「AI 管理 → 健康」查看同一份记录，刷新不会发起试问。恢复备份后请重新核对网关，按需开启检测。

需要监测网关所在磁盘时，按[同机或异机采样说明](docs/ai-service.md#网关磁盘预警)接入。每日只采集容量数字。运维在「存储与备份」查账本大小、磁盘余量和预计可用天数。请保留用于恢复授权额度的网关账本。

**测试站需要重新保存连接**。历史对话和用量保留。核对已开通的成员和金额，原网页次数与 Token 上限不换算成金额。

### 本地 Codex

默认关闭。要试用时，先在独立测试环境准备已获授权、设有预算的模型 API 与专用 Magpie。保持 Magpie 与 Phase 独立运行。站点必须启用 HTTPS。

1. 在仅供这两个服务访问的私网接入 Magpie 容器，使用网络别名 `magpie`，服务端口沿用镜像默认值。禁止对公网发布网关、管理界面或直接访问应用后端。网关另接出站网络以访问获准的模型。受信任的管理凭证需要管理调用方密钥的权限，请隔离网关实例、私网和运维账号。
2. 在「系统管理 → AI 服务」选课题组并保存连接。用运维用户执行 `mkdir -p run/codex`，确保恢复脚本可写，容器可读。
3. 本组管理员或导师在「AI 管理 → 成员密钥」按需修改上限和每周或每月的刷新周期。可勾选多人批量启用、调整或停用。全选限于筛选结果。批量启用会跳过已启用者，调整只作用于已启用者。调整规则沿用同一人的历史用量。关闭开关后，本站立即作废原密钥。网关离线时还需运维核实网关停用状态。已开始的请求可能继续到结束。
4. 成员选择「领取密钥」，只在自己的设备保存。用 Windows 助手或按[Mac 分步指南](docs/codex-mac.md)添加 Phase。在桌面版「设置 → 模型提供商」切换个人与课题组服务。模型在客户端选。换钥后各设备更新密钥，用量保留。

指定账号组后，每次通过成员校验的本地模型请求还会从私网核对网关状态，发现未覆盖的供应商时追加一次只读目录查询。组内漏掉一个提供商时，[Magpie 可能允许选用该提供商的全部账号](https://github.com/yetone/magpie/blob/8f76b4568e087545bd7f6647fcc957ccdfb54e5f/internal/access/accounts.go#L120-L153)，所以 Phase 在整组恢复前拒绝转发。核对和实际路由有先后，变更账号组前应先暂停入口并等待在途请求结束。不同付费范围请使用独立网关。

在[AI 管理的总览](docs/ai-service.md#组内总览)查看今日、近 7 天、近 30 天和近一年的用量。按网关时区，周一或每月 1 日刷新额度。美元额度采用网关的模型估价，未定价的模型可能记为零。[Magpie 在请求开始前预留估算的用量](https://github.com/yetone/magpie/blob/8f76b4568e087545bd7f6647fcc957ccdfb54e5f/docs/reference.md#L723-L732)，完成后按实际使用量结算。正在处理的回答可能使总量超过上限。服务商计费口径可能不同，费用硬上限要在供应商侧另设。站点不保存本地会话。本地只开放 Responses。普通 HTTP 请求经 Phase 鉴权后，同机直达 Magpie，异机经后端转发。使用专用的获准 API，按实际流量核对模型价格、隐私及预算。

**同机增量传输**需要支持 Responses WebSocket 的 Magpie，已用 0.1.6651 和模拟上游验证。外层反向代理须允许 `/codex/v1/responses` 升级连接。由现有后台进程逐轮核对成员权限，无需新增容器、公开端口或环境变量。异机网关继续使用 HTTP。首次发送、断线重连和上下文变化时可能上传完整历史。

**额度和用量异常**

开通前在后端容器运行 `python manage.py shell -c 'from codex_access import magpie; print(len(magpie.request()["keys"]))'`。只输出条数。出现权限或连通错误先排查管理模式和私有网络。禁止把管理端口发布到公网。

额度条和本地 Codex 页的用量来自网关返回的 `spend`（今日、本月、累计），本期用量和下次刷新时间来自 `used`。缺失的统计显示为横线。上面链接的 2026-11-27 版本 `8f76b45` 还没有这个字段：额度照常生效，但这两处一直是横线。导师保存第一笔额度后，把上面命令里的 `print(...)` 换成 `print(all("spend" in k for k in magpie.request()["keys"]))`，输出 `True` 才算正常，否则先升级 Magpie。

「AI 管理 → 总览」和「我的用量」改从网关的请求账本按日期读取，已用 Magpie v0.1.6651 核对。页面提示「成员用量暂不可用」或「Token 活动暂不可用」时先刷新一次，仍不行就在后端容器运行 `python manage.py shell -c 'from codex_access import ledger; p = "2026-12-01..2026-12-07"; d = ledger.read("usage/requests", {"period": p, "via": "through", "limit": 1}); print(d.get("period") == p, len(d.get("series", [])))'`。正常输出 `True 7`，其他结果先升级 Magpie。

只能由 Phase 写入这些调用方的额度。首次设置正额度即在网关创建只读记录，网关离线时不可开通。成员首次读取网页模型目录或领取设备密钥时才启用网关调用方。

首次自动开通每月 10 美元失败时，成员先刷新网页对话或重试领取密钥。仍未完成时，运维可在「系统管理 → AI 服务」[核对单个成员](docs/ai-service.md#首次开通没有完成)。

#### 离线核对网关

人工调整超时后，本站暂停，先等网关读回上次目标额度，再由管理员或导师重新保存。期间仍可暂停，不能靠暂停再开通绕过检查。若额度始终未生效，或创建、停用、更新网关授权后一直显示「待运维核对」，先关闭网页和本地入口、等在途请求结束、停止 Magpie 并确认没有待处理写入。仅处理超时请求时，在后端容器执行 `python manage.py hold_codex --pending-only --confirm`，其他成员的配置保留。再启动原网关，由管理员或导师核对并保存额度，受影响的成员重领。恢复备份时请按下方完整流程处理所有成员。

原记录确实丢失时，先尝试恢复原网关数据。如果无法恢复，管理员或导师可在「成员密钥」确认重建，按本期剩余额度开通，下期再恢复原上限。原用量不会移入新记录。网关离线时不能重建。

**从备份恢复**

独立网关不会随 Phase 快照回退。`scripts/restore.sh` 在换库前作废快照中的网关内部凭证与本地密钥，保留网关用量身份，正额度标为待同步（旧版无此标记时将额度清零）。即使备份中的授权为暂停，网关也可能还有较新的操作。旧试用库升级到 `codex_access` 的 0003 迁移时，原有授权也会先暂停，需同样核对。恢复后显示「待运维核对」。按下方流程关闭本地入口、停止网关并确认没有待处理写入，执行 `hold_codex --confirm` 后再启动原网关。导师核对额度并保存，再由成员领取。绕过脚本手工换库时，应先关闭本地入口、核对网关并作废旧授权，再重新开通。

**单独恢复 Magpie** 时，Phase 无法自行发现外部换库。先在反向代理关闭 `/codex/v1/`、`/api/codex/` 和 `/api/ai/`，等在途请求结束，停止 Magpie 并确认没有待处理的写入。在后端容器中执行 `python manage.py hold_codex --confirm`，确认所有正额度待同步，再恢复网关。先放开设置页。以同一用量口径核对账单和快照。本期上限等于网关恢复后仍计入的本期用量加实际剩余量。原预算 1000，账单已用 700，快照中已有 400，此时上限填 700。若额度已耗尽就暂停。下期恢复原上限。重新保存后请成员重领密钥，最后开放推理入口。若已在运行中回退网关，立即关闭入口并按同样步骤核对。

快照后才开通的成员，或已重建过网关记录的成员，可能在还原后失去用量关联。换库后脚本核对两份映射。发现遗漏或查不清时会保留原库，`run/codex/reconcile/` 下的空目录名就是需核对的原库名。网站其他功能可以恢复，所有组暂时不能保存正额度。迁移机器时一并保留这些目录。

先保持网页与本地入口关闭，按上文离线核对。用原库的 `codex_access_codexgrant` 表按 `group_id`、`member_id` 和成员身份确认本人，再按 `caller` 和 `Phase-` 加去掉连字符的 `identity` 查网关本期统计。不要只按序号认领，也不要复制旧密钥。停用无对应授权的旧调用方，记录已用量。核对完每个原库后，只移除对应空目录，最后移除空的 `reconcile` 目录。保留原调用方时按已入账加实际剩余额度设置。新的调用方仅设本期剩余额度，下期恢复正常上限。复核无误后再按备份与恢复说明清理对应原库。

**Windows 配置助手**随正式后端镜像发布。站点更新后，在「本地 Codex → 电脑配置」选择 Windows，点「下载助手」。换新密钥后可再次双击原助手更新。运维无需另传程序。原有 `run/codex/` 仍存放恢复核对标记和网关容量记录，请保留目录。里面的旧程序不会覆盖新版。

程序不含成员凭证或站点地址，目前未做 Windows 代码签名。按[使用说明](clients/phase-codex/README.md)核对发布说明中的 SHA-256，首次打开时核对从下载文件名预填的站点，点「网页领取」后粘贴个人密钥。已有密钥时，若提示更新配置，点「下一步」保存，再确认重启 ChatGPT。换钥时再次打开同一程序即可。源码试用环境默认提供手动配置，WSL 需在对应环境配置。

### 我的设备

[远程连接](docs/codex-handoff.md)默认关闭。运维为课题组开放后，在 Windows 助手中打开开关，在网页和本机确认授权。手机或电脑登录本人账号，点「本地 Codex → 我的设备」里的在线电脑，直接浏览各台在线电脑的历史，搜索、续聊、补充要求、停止任务或逐次审批。授权包括本机个人订阅的对话，费用跟随实际提供商。正在运行的任务需要共享的 App Server。旧版按目录的授权需要重新确认。

标准镜像自带独立的 WebSocket 中继。外层反向代理需支持同站 `/ws/codex/` 升级。升级时将清除旧的临时配对，恢复备份后也要重新授权。Mac 可手动配置本地提供商，暂未提供 Mac 设备连接助手。

### AI 接入（可选）

开放后，成员可以让自己电脑上的 Codex 或 Claude Code 查询和操作 Phase，例如查本周待办、约设备，导师把一周的周报压缩包下载到文件夹。它不依赖上面的网关，也不经过站点的模型预算。

1. 站点先配好 HTTPS 和 `SITE_URL`。运维在「系统管理 → 功能管理」打开「AI 接入」。工具跟着各功能的开关走，没开放的功能不会出现。
2. 成员在「账号与安全 → AI 接入」点「接入 AI 工具」，确认密码后把提示词粘给自己的客户端，由它运行接入脚本。看到「已接入」后重新打开客户端。
3. 接入 90 天后到期，要重新接入。改密码、改邮箱、开关二次验证、停用或换组都会断开，成员也可以随时逐个断开。恢复备份后所有人要重新接入。

开放前告诉成员：客户端查到的内容会发给他所用的模型公司。密钥以明文存在本机客户端的配置里，多人共用一个系统账号的电脑不要接入。导师的工具只能看到谁交了周报和看没看过，看不到内容。下载到电脑上的压缩包，导师再让 AI 打开时，内容同样会发出去。删除、审批、改权限和管理账号不提供工具。规则见[笔记](.agents/notes/implemented/feature/2026-12-24-agent-access.md)。

### 每日提醒（可选）

按 Asia/Shanghai 的业务日期计算：试件逾期、设备校准、行动项和周五尚未提交的本周周报。周五早上的周报邮件是**提交前提示**，不表示逾期。邮件由“系统管理 → 邮件”配置；`SITE_URL` 可以填写站点 HTTP(S) 地址（不含账号、路径、查询或片段），不填就只写页面路径。修改环境变量后请按部署流程重建 backend 容器。

先在隔离实例执行 `python manage.py send_due_reminders --dry-run`：不会发送邮件或写发送记录；预览包含内部组内工作内容，只在受控终端查看，不重定向到共享或 cron 日志；不打印 SMTP 凭据。`--date YYYY-MM-DD` 用于指定业务日期（例如合成数据测试；补发历史日期前先人工核对）；晚于上海当前业务日的日期仅允许预览。

验证后再由运维人工添加以下 crontab 示例；项目不会自动启用：

```cron
CRON_TZ=Asia/Shanghai
0 8 * * * cd /srv/lab-management-platform && docker compose -f infra/docker-compose.prod.yml --env-file .env exec -T backend python manage.py send_due_reminders >> /var/log/lab-due-reminders.log 2>&1
```

只使用支持 `CRON_TZ` 的 cron；若不支持，须先让调度端按 Asia/Shanghai 触发，再使用该时刻。每个账号每天只认领一份合并邮件。明确的 SMTP 临时拒绝可在**同一业务日**重跑，总尝试最多三次；永久拒绝须修复配置。SMTP 超时、接受后写库失败或进程中断时无法保证恰好一次送达；发送中/结果不明的记录不会自动重发，避免重复，请先在 SMTP 侧核对。命令对未确认的条目返回非零；发送日志只报告状态计数，不打印邮件正文。


- 站内通知不依赖邮件。运维可以先运行 `python manage.py purge_notifications --dry-run` 查看待清理数量，再手动运行 `python manage.py purge_notifications` 清理已读超过 180 天的通知。不会清理未读，不会自动部署计划任务。

### NAS 作为附件主存储（可选）

默认仍使用本机卷。先发布支持该功能的版本，再考虑切换；不要改正在使用的共享目录或让公网直接访问 SMB/NFS。只启用一台后端的写入实例。

1. 在 Linux 服务器的私网或 VPN 上挂载 NAS。为本系统准备**独立的应用目录**，例如 `/mnt/lab-nas/platform`；不要使用共享盘根目录。运维在该目录创建 `files/`、`packages/`（周报压缩包）和 `.lab-storage-id`（仅一行唯一随机 ASCII 标识，非密码），使后端容器 UID 1000 能读标识、读写这两个目录。已经在用 NAS 的站点升级到支持周报压缩包的版本前，先补建 `packages/`，否则交周报会提示主存储不可用。在 `.env` 写入 `LAB_NAS_ROOT`（绝对路径）与匹配的 `LAB_NAS_STORAGE_ID`。禁止将标识复制到 NAS 未挂载时的宿主机底层目录。
2. **已有文件先迁移再切换。** 独立备份并确认可恢复。维护窗口停止旧后端和 web 写入；把旧 `labdata` 的 `files/` 和 `packages/` 内容复制到新的专用 NAS 目录，保留旧卷，不复制 `tmp/`。先在隔离环境对比路径、数量、字节和 SHA256，再启动新配置并检查关键上传、下载。切换后不要简单改回旧卷，它没有 NAS 上的新写入。
3. 将 `infra/docker-compose.nas.yml` 加入部署实际使用的 `COMPOSE_FILE` 文件列表，并保持原项目名、HTTPS 覆盖和配置文件。上传暂存仍使用后端容器所在服务器的 `/tmp`，须预留足够空间。数据库保持服务器本地卷。运维到「系统管理 → 存储与备份」检查后端所见目录；单独用备份脚本和隔离恢复确认备份容器看到相同的数据。
4. 将 `BACKUP_REPO` 用绝对路径指向**独立于主存储的备份目标**，不能位于主存储目录内。恢复只覆盖专用目录中的 `files/`，不碰标识、暂存、`packages/` 或 NAS 其他资料。挂载离线时不回落本地；网络文件系统读写可能由系统缓存或阻塞，页面只检查识别状态，不表示可写或备份成功。宿主机重挂后重新创建后端容器，并复核备份容器视图；不要假设原有容器会自动看到新挂载。

## 分批开放功能

运维登录后打开「系统管理 → 功能管理」。点「只开 AI 和周报」会选中网页 AI、周报，以及已经配置的本地 Codex 和远程连接。想只留网页对话和周报时，关掉「本地 Codex」即可，远程连接会一起关闭。也可逐项选择项目、设备等功能。核对后点「保存」，全站生效，无需重启。

- 首次升级沿用原部署。「恢复部署默认」再保存可回到原设置。原有 `ai` 和 `ai-reports` 只精简菜单，自定义范围会同时限制菜单和接口。
- 功能开关覆盖所有课题组。AI 仍受服务配置、课题组范围和组内授权限制。「待配置」表示服务配置不完整。运维不能通过这些开关查看成员对话。
- 「AI 接入」默认关闭，「只开 AI 和周报」不包含它。
- 关闭保留记录、文件和用量。关闭成员管理时自助注册和审批暂停，运维仍可管理账号。关闭本地 Codex 时原密钥暂停。关闭远程连接后需重新授权。
- 保存后新请求立即受限。已打开的页面在切回或可见期间每分钟更新菜单。切换前建议提醒成员保存草稿，正在处理的请求可能完成。

## Phase AI

网页试用默认关闭。先在测试站配置获准的独立 Responses 网关和测试组。保持站点原有 HTTPS、存储与备份配置。用范围受限、设有预算的服务凭证，确认数据和联网搜索的使用条件。不要把模型密钥放入前端或提交到仓库。

网关地址、密钥、联网搜索和课题组范围在[「AI 服务」](docs/ai-service.md)设置。旧站测试时需重新保存连接。环境变量只负责菜单样式、保留时间与并发。

| 后端环境变量 | 作用 |
|---|---|
| `PHASE_AI_MODE` | 沿用部署默认时，`off` 关闭网页 AI，`full` 在原菜单增加 AI，`ai` 聚焦 AI，`ai-reports` 另保留周报和引用详情。保存自定义范围后由「功能管理」决定入口 |
| `PHASE_AI_HISTORY_DAYS`、`PHASE_AI_PARALLEL` | 闲置保留天数默认 14，全站同时生成上限默认 4。每人一次限一条。网页生成期间占用一个后端线程 |

成员获得预算即可从网页发问，不用先领设备密钥。费用在「AI 管理 → 总览」查看。正式费用以服务商账单为准。管理员和导师都看不到其他人的对话或文件。发送只包含当前问题、所选附件和最近至多 8 轮完整问答。过长的上文会省略。模型连接失败时先查看最近对话，避免重复消费。

### 文档预览

生产 Compose 和本机试用自带 DOC、DOCX 和 PDF 转换，周报里的 PPT 预览、7z 和 rar 的读取也用它。普通文本、Markdown、CSV、PNG 和 JPEG 由后端处理。预览容器只连接后端所在的专用内网，根文件系统只读，无公开端口、共享卷和模型密钥，自己的 `scratch` 卷只在读压缩包时暂存那一份。开发环境单独运行 Django 时，可通过 `PHASE_AI_PREVIEW_URL` 指向受保护的隔离服务，未设置时网页只提供文本和图片。

- 正常安装、更新和恢复使用整套服务。手动只启动部分服务时，在同一项目和相同 Compose 配置下执行 `docker compose --env-file .env up -d --no-build db ai-preview backend web`。已有站点重建后端后执行 `docker compose --env-file .env restart web`，让 Nginx 重新解析后端地址。
- 用 `docker compose --env-file .env ps ai-preview` 核对运行状态和镜像版本。在 Phase AI 上传一份含文字的双页 Word 或 PDF，检查首页和翻页，验证后删除附件。预览不可用时先移除失败附件，仍可发送文字。

一次最多 3 份，每份至多 8 MiB。静态 PNG、JPEG 至多 1600 万像素。DOC、DOCX、PDF 最多展示前 12 页。正文从整份文档提取，每份最多送出 48000 字，单次合计最多 80000 字。预览不调用模型。字体差异可能改变分页，内嵌图表不做图像识别，纯扫描件可改传图片。

**开通前设置每日清理。** 在安装目录用原站点的 Compose 配置先手动执行一次 `exec -T backend python manage.py prune_ai`，再把同一命令加入部署用户的定时任务并检查执行结果。可用下面的 crontab 示例，把目录和 Docker 所在的 PATH 换成实际配置。现有备份任务不会执行它。删除附件时如果存储不可用，原件和预览的随机存储路径会保留到补删成功。清理命令也会重试这些文件。若仍有失败，检查主存储和文件权限，修复后重跑。

```cron
15 4 * * * cd /path/to/phase && bash -ec 'source scripts/server-env.sh && dc exec -T backend python manage.py prune_ai'
```

对话按最近提问时间计算，到期后不再可见。未发送的附件保留 24 小时。停用 AI 后仍要运行到最后一批过期清理完毕。发送或上传时只顺带清理一小批。删除对话也删除关联文件，保留用量。备份和外部服务各有自己的保留期。

## 目录

```
backend/    Django 项目（config/ 配置，core/ 公共底座：权限、文件、修改历史、邮件，accounts/ projects/ datasets/ research/ reports/ equipment/ inventory/ procurement/ knowledge/ meetings/ achievements/ 业务 app，workbench/ 工作台，system/ 系统管理；模块之间能引用什么见 docs/architecture.md）
frontend/   Vue 3 SPA（src/modules/<模块>/ 按业务分目录，目前试点设备和知识库，其余页面在 src/views/）
infra/      Nginx、Dockerfile、生产 Compose、服务器 .env 模板，本机试用的 Compose 叠加文件
docs/       架构、数据库、接口约定、开发计划、邮件配置
scripts/    开发辅助脚本（check.sh 完整检查），本机试用 trial.ps1，一键安装 install.sh，服务器上的 update.sh、backup.sh、restore.sh
.github/    GitHub Actions：推送和 PR 时跑完整检查，推送 vX.Y.Z 标签时发版
.agents/notes/   技术决策笔记（看板生成方式见 AGENTS.md）
.claude/skills/  决策笔记 Skill 与校验脚本
```

### 操作日志保留

「系统管理 → 操作日志」只向运维开放。升级并迁移之后，网站从新发生的管理操作开始记录，默认可查 730 天。查询时用当时的姓名或人员编号，日期按北京时间。批量操作点开能核对整批，筛选某位成员时也可查看同批其他成员。

- 记录管理员或导师修改成员 AI 授权、金额与周期的结果。待同步表示本地已经保存，网关当时还未确认。冲突未修改、失败表示本次未写入本地额度。之后重新保存会产生新记录。
- 记录管理界面里成功修改的角色、权限、在籍状态、账号创建、重置密码、注册审核和注册链接、课题组设置、AI 服务、邮件与站点功能开关。凭证与地址只记发生变动。登录事件和邮件修改历史保留原来的入口。
- 这张表不记录日常 AI 请求、对话、个人密钥和配对操作。直接改库、后台脚本和 Django 管理后台的变更不在此表内。
- 在安装目录用现有部署用户与 Compose 配置定期执行 `exec -T backend python manage.py purge_admin_events`。可先加 `--dry-run` 核对过期条数。命令只清理 730 天以前的操作记录，未执行前旧数据仍在库中，历史备份按原策略保留。登录事件按下文单独清理。

### 账号与安全

从头像菜单进入「账号与安全」。按现有停站、备份、迁移流程升级，旧账号保留密码、邮箱、有效网页会话及 AI 授权。已有会话显示为「升级前的浏览器」。没有邮箱或原邮箱尚未验证都可以正常登录。

**安全邮箱**。启用邮件服务后，未绑定或待验证的账号会在头像、手机菜单和「账号与安全」看到红点，验证成功后消失。注册时通过验证码的邮箱已验证。个人信息、成员编辑、系统账号编辑和本机后台只读已有地址。管理员新建账号可以预填邮箱。

绑定、验证或更换邮箱时，输入当前密码。已开启二次验证的账号还要输入身份验证器的动态码。验证码只发往要绑定的地址，10 分钟有效，每分钟限发一次，连续输错 5 次作废。换绑成功后退出其他网页会话，原邮箱只收到变更通知。旧地址填错或被学校收回也能自行更换。若同时忘了密码，请管理员或运维按原流程重置密码，再登录换绑。

**二次验证**。所有账号自愿开启，包括运维。输入当前密码，用手机上的身份验证器 App 扫码或手动输入密钥，再提交 6 位动态码。开启后退出其他网页会话。请立刻复制或下载 10 个恢复码并妥善保管，关闭弹窗后无法再查看。

- 每次重新登录都要在密码通过后输入动态码，也可使用一个恢复码。5 分钟内输错 5 次须重新输入账号和密码。同一账号连续输错 10 次，网页登录暂停 15 分钟，并通知已验证的邮箱。使用恢复码登录会提示剩余数量，并通知已验证的邮箱。用邮件找回密码或由管理员重置密码后，二次验证保持开启。
- 本人关闭二次验证或重新生成恢复码，需要当前密码和动态码，也可用一个恢复码替代动态码。重新生成后旧恢复码全部失效。
- 手机和恢复码都遗失时，先线下核实账号归属。管理员在「成员 → 更多」为本组普通学生关闭二次验证。导师、管理员和终审人由运维在「系统管理 → 账号」处理。操作人要验证自己的身份。代关会退出目标账号的所有网页会话，记入操作日志并通知已验证邮箱。
- 运维和后台账号由有服务器权限的人员核实身份后，在后端执行 `python manage.py disable_two_factor 目标登录名 --operator 运维登录名 --identity-checked`。操作人须为在用的超级用户。保留原站点的 `DJANGO_SECRET_KEY` 并保持服务器时钟同步，否则身份验证器的动态码可能无法验证。

**登录提醒与人机验证**。修改部署环境时沿用原站点的 Compose 配置和项目名，重新创建受影响的服务。登录记录沿用下节的独立开关和清理任务。

| 设置 | 默认值 | 行为 |
|---|---|---|
| `LOGIN_ALERTS_ENABLED` | `1` | 站点已开启发信且账号邮箱已验证时，浏览器首次成功登录该账号后发提醒。签名的 HttpOnly Cookie 按账号区分，有效期一年。清除 Cookie、换浏览器或标记到期后将再次提醒。设为 `0` 可关闭 |
| `TURNSTILE_SITE_KEY`、`TURNSTILE_SECRET_KEY` | 均留空 | 两项都填后重新创建 backend 和 web。同一账号、同一来源在 10 分钟内连续输错三次密码才加载验证。服务不可用时需要验证的登录会停在该步骤。清空两项并重新创建服务即可关闭 |

浏览器标记只用于去重提醒。邮件故障不妨碍网页登录。二次验证只管平台网页登录，本机 `/admin/` 仍通过服务器本机 8091 端口访问。网页会话、本地 Codex 设备密钥和网关密钥分开管理。

### 登录记录保留

运维「系统管理 → 登录记录」仅显示近 180 天的应用记录。开启采集后，个人在「账号与安全」可见此窗口内自己最近 20 条登录成功或失败记录。认证事件记录已有账号归属（若可识别）和来源 IP，不保存表单的原样登录名、密码或浏览器标识。限流只保留应用 DRF 层的发生分钟，不记录来源或被拦次数；Nginx 等代理独自拒绝的请求不计。后端必须保持在受信任代理后，不应直接暴露，且代理跳数必须与实际部署一致。

新采集默认关闭。先确认正在运行的生产实例实际使用的 **Compose 项目名、配置文件列表及顺序、环境文件**。以下用基本部署作示例，必须替换为实际值。使用 HTTPS 覆盖时，文件列表应包含生产基本文件和 HTTPS 覆盖文件（例如 `infra/docker-compose.prod.yml:infra/docker-compose.https.yml`）；不要用仅含基本文件的命令操作已启用 HTTPS 的实例。

```bash
cd /srv/lab-management-platform
export COMPOSE_PROJECT_NAME=实际项目名
export COMPOSE_FILE=infra/docker-compose.prod.yml
docker compose --env-file .env ps backend
docker compose --env-file .env exec -T backend python manage.py purge_login_events --dry-run
```

启用前，部署负责人必须安装并验证每日清理任务。宿主机 crontab 不继承交互式 shell 的 export，因此在任务中显式填写上面已经验证的同一项目和文件列表，并安排日志及失败告警检查：

```cron
15 3 * * * cd /srv/lab-management-platform && COMPOSE_PROJECT_NAME=实际项目名 COMPOSE_FILE=infra/docker-compose.prod.yml docker compose --env-file .env exec -T backend python manage.py purge_login_events >> /var/log/lab-login-events-purge.log 2>&1
```

确认一次计划任务成功且失败告警可见后，在同一个环境文件设 `LOGIN_AUDIT_ENABLED=1`，再用同一套已验证的 Compose 配置执行 `docker compose --env-file .env up -d ai-preview backend`，随后 `docker compose --env-file .env restart web`。清理任务未运行或失败时，接口仍隐藏过期记录，但数据库仍可能保有过期行；关闭采集并不删除旧记录，需继续清理。备份、代理访问日志和数据库日志由部署单独管理。本改动不启用生产采集或任务。

### 耗材批次的升级顺序

批次功能默认不开启，应用数据库迁移本身不会整理、分配或启用现有库存。先迁移数据库，再更新所有前后端库存写入端，最后由管理员对约定的耗材逐件开启。不要在已开启批次管理时混跑旧版后端。未使用批次功能时可逆迁移；一旦发生过模式变更或写入批次数据（包括后来关闭），迁移会在反向变更前明确拒绝，不会清除账本。需要回退时，请由管理员保存当前数据、在隔离实例验证从启用批次前的备份恢复，并确认切回旧备份会失去哪段后续记录。
