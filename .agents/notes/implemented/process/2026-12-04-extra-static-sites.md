# Agent Note: 同一台服务器上挂别的静态站点（/srv/lab-sites）

Status: implemented

## Problem

正式部署的服务器还要挂课题组的别的网站，第一个是 `undt.phasework.cn`：UNDT Sim（超声仿真软件）的介绍页、更新日志、安装包，以及软件启动时读的在线更新清单。都是静态文件，没有后端。

约束：

- 服务器的 80 / 443 由本平台的 `web` 容器（Nginx）独占，别的站点只能经它按域名分流。
- 直接改服务器上的 checkout（`infra/` 里的配置）会留下未提交的改动，`scripts/update.sh` 第一步就拒绝更新（"仓库里有未提交的改动"），改动也会在下一次更新时丢掉。
- 另开端口（如 8443）不用碰平台，但对外的介绍页地址带端口号，校园网等环境常拦非标准端口，软件的更新检查会连不上。
- 站点内容、证书名字、发版节奏都不归平台管，不能每发一版软件就要平台发一版。

## Decision

平台只开一个通用入口，不知道具体有哪些站点：

- `infra/docker-compose.https.yml` 的 `web` 服务只读绑定挂载宿主 `${LAB_SITES_ROOT:-/srv/lab-sites}` → 容器 `/srv/lab-sites`，`create_host_path: true`：没有这个目录的部署由 Docker 建一个空目录，行为不变（其余挂载照旧 `false`，因为它们缺了就是配置错）。
- `infra/nginx.https.conf.template` 末尾（http 级）`include /srv/lab-sites/*.conf;`。通配一个都没匹配上时 Nginx 不报错；这一行没有 `$` 变量，`NGINX_ENVSUBST_FILTER` 不受影响，被 include 的文件不经过 envsubst。
- 只改 HTTPS 覆盖文件：没有 TLS 的部署不挂别的站点。
- README「同一台服务器上的其他站点」：目录只给装网站的用户写；站点自己的 `server` 块写死 `server_name`；证书用 `certbot certonly --webroot --cert-name <HTTPS_DOMAIN> -d <主域名> -d <站点域名>` 加进本平台那张（容器只挂了这一个 lineage），续期、续期后 reload 照旧；**改了站点的 conf 先在 web 容器里 `nginx -t` 再 reload**。`infra/server.env.example` 写了 `LAB_SITES_ROOT`。

第一个站点的配置在 undt-sim 仓库 `installer/undt.nginx.conf`，放到服务器的 `/srv/lab-sites/undt.conf`：80 只给 ACME 挑战、其余跳 `https://undt.phasework.cn`；443 用 `/etc/letsencrypt/live/phasework.cn/` 的证书，`root /srv/lab-sites/undt/www`，`/update/` 不缓存，`/download/` 长缓存（文件名带版本，同一版本只发一次）。

## Alternatives considered

- **只改服务器上的配置，不进仓库** — 最快、平台零改动。但 `update.sh` 见到未提交改动就拒绝更新，平台从此升不了级；被 `git checkout` 冲掉时站点静默消失。否。
- **另开端口，单独起一个 Nginx 容器** — 和平台完全解耦，站点配置坏了也碍不着平台。代价是地址带 `:8443`、要开安全组、部分网络拦非标准端口；对外的介绍页和软件更新都要稳定可达。否。
- **前面再加一层反向代理（Caddy / Traefik）接 80 / 443，平台退到内网端口** — 每个站点完全独立、证书自动。但要改平台的端口、健康探测、`update.sh` / `restore.sh` 的 TLS 检查和 README 的整套 HTTPS 流程，范围远大于需求。否。
- **每个站点单独一张证书并挂进容器** — 证书各管各的。但 Compose 不能按目录循环挂 lineage，每加一个站点都要改平台；而且 HTTPS 一节特意只挂一个 lineage、不让别的证书进容器。改成往平台那张证书里加名字。

## Consequences

- **收益**：加站点、改站点、发站点内容都只动 `/srv/lab-sites`，不碰平台的 checkout，平台照常按自己的流程升级。
- **代价与已知上限**：
  - 站点的坏配置会让平台的 Nginx 起不来（include 进同一个进程）。README 写明改前 `nginx -t`；更新后若因此起不来，`update.sh` 的健康探测失败并回退，回退后照样起不来 —— 先挪走站点的 conf。
  - 站点的 `server` 块能写任何 Nginx 指令，等于平台的运维权限：只给装网站的那个用户写这个目录。容器里只读。
  - 往平台证书里加名字：签发失败时 certbot 不替换旧证书，平台不受影响；证书里多出的名字会公开在证书透明日志里。
  - 回退到没有这一项的版本：站点不再提供服务，平台本身不受影响。

## Verification

- `docker compose config` 能解析两份 Compose 叠加后的配置（`LAB_SITES_ROOT` 未设时取 `/srv/lab-sites`）。
- 正式服务器升到包含本改动的版本后：`web` 容器里 `nginx -t` 通过；`curl --resolve` 按域名分到站点；平台域名的页面、登录、健康探测不变。
