#!/usr/bin/env bash
# Restore a backup snapshot: the database, and unless --db-only, the uploaded files (files added since are removed).
# The site is stopped meanwhile. The database from before is kept (as before_restore_<time>) until the files are back
# and the site answers. Keep it longer if Codex usage mappings need reconciliation.
# Usage, from the repository root on the server:
#   scripts/restore.sh                                  list the snapshots
#   scripts/restore.sh <snapshot|latest> [--db-only] [--yes]
set -euo pipefail
source "$(dirname "$0")/server-env.sh"
if [ $# -eq 0 ]; then
  need_backup_repository
  restic snapshots --host lab
  exit 0
fi
need_site
snap=$1
shift
db_only='' yes='' keep_stopped=''
for arg in "$@"; do
  case $arg in
    --db-only) db_only=1 ;;
    --yes) yes=1 ;;
    --keep-stopped-on-swap-failure) keep_stopped=1 ;;
    *) die "不认识的参数：$arg" ;;
  esac
done
[ -z "$keep_stopped" ] || [[ -n "$db_only" && -n "$yes" ]] || die "内部回退模式需要 --db-only --yes"
[[ $snap == latest || $snap =~ ^[0-9a-f]{1,64}$ ]] || die "需要 latest 或快照编号"
need_backup_repository
# Resolve the moving alias once: a cron backup can finish between restoring the DB and the files.
# restic's snapshots JSON has a top-level full "id" per snapshot. Match that field, not the human table's
# short ID; escaped quotes inside JSON strings cannot match. Reject zero/multiple IDs before stopping anything.
snapshot_json=$(restic snapshots --json --host lab "$snap") || die "无法查询快照，未停止网站"
selected=$(printf '%s\n' "$snapshot_json" | \
    grep -oE '"id"[[:space:]]*:[[:space:]]*"[0-9a-f]{64}"' | \
    sed -E 's/.*"([0-9a-f]{64})"/\1/') || die "无法确定快照编号，未停止网站"
[[ $selected =~ ^[0-9a-f]{64}$ && ( $snap == latest || $selected == "$snap"* ) ]] || die "需要唯一匹配的备份快照，未停止网站"
snap=$selected
snapshot_time=$(grep -oE '"time"[[:space:]]*:[[:space:]]*"[0-9T:.Z+-]+"' <<<"$snapshot_json" | cut -d'"' -f4) &&
  [[ -n $snapshot_time && $snapshot_time != *$'\n'* ]] || die "无法确定快照时间，未停止网站"
what=数据库
[ -n "$db_only" ] || what=数据库和上传的文件
url=${SITE_URL:-$(envget SITE_URL)}
printf '恢复目标：%s\nCompose 项目：%s\n配置网址：%s\n快照：%s（%s）\n将覆盖：%s\n' "$PWD" "$COMPOSE_PROJECT_NAME" "${url:-未配置}" "$snap" "$snapshot_time" "$what"
if [ -z "$yes" ]; then
  read -r -p "用快照 $snap 覆盖当前的$what，期间网站停止。输入 yes 确认：" answer
  [ "$answer" = yes ] || die "已取消"
fi

# Do not switch the live database if the snapshot has no usable attachment tree.
if [ -z "$db_only" ]; then
  restic ls "$snap:/data/files" >/dev/null || die "快照缺少可读取的上传文件目录，未停止网站"
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
restic dump "$snap" /dump/lab.dump >"$tmp/lab.dump"
[ -s "$tmp/lab.dump" ] || die "快照 $snap 里没有数据库导出"

# Names of this run only: never drop a database that an earlier, unfinished restore kept.
stamp=$(date +%Y%m%d%H%M%S)_${tmp##*.}
[[ "$stamp" =~ ^[0-9A-Za-z_]+$ ]] && [[ "${#stamp}" -lt 40 ]] || die "不能生成安全的换库临时名称"
new=restoring_$stamp old=before_restore_$stamp
in_db() { dc exec -T -e NEW="$new" -e OLD="$old" db sh -c "$1"; }

echo "== 恢复数据库"
# Into a new database while the site still runs: if this fails, nothing has changed.
in_db 'createdb -U "$POSTGRES_USER" "$NEW"'
in_db 'pg_restore -U "$POSTGRES_USER" -d "$NEW" --exit-on-error --single-transaction' <"$tmp/lab.dump" ||
  { in_db 'dropdb -U "$POSTGRES_USER" "$NEW"' || true; die "数据库没有恢复成功，当前的数据没有变化"; }

# A Phase snapshot does not restore the private gateway. Never resume old credentials or unchecked limits.
if ! in_db 'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$NEW" -f -' <<'CODEX_SQL'
DO $restore$
BEGIN
  -- Restoring an earlier snapshot must not restart paid model checks.
  IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'public'
             AND table_name = 'core_modulesettings' AND column_name = 'next_probe_at') THEN
    UPDATE public.core_modulesettings
       SET ai = jsonb_set(ai, '{interval}', '0'), next_probe_at = NULL, revision = revision + 1
     WHERE ai IS NOT NULL AND (next_probe_at IS NOT NULL OR ai->>'interval' <> '0');
  END IF;
  -- A backup must not reauthorize a device that the owner revoked later.
  IF to_regclass('public.codex_access_deviceticket') IS NOT NULL THEN
    DELETE FROM public.codex_access_deviceticket;
  END IF;
  IF to_regclass('public.codex_access_handoff') IS NOT NULL THEN
    DELETE FROM public.codex_access_handoff;
  END IF;
  IF to_regclass('public.agent_access_agentkey') IS NOT NULL THEN
    DELETE FROM public.agent_access_agentkey;
  END IF;
  IF to_regclass('public.codex_access_codexgrant') IS NOT NULL THEN
    UPDATE public.codex_access_codexgrant
       SET digest = NULL, suffix = '';
    IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'codex_access_codexgrant' AND column_name = 'first_use') THEN
      UPDATE public.codex_access_codexgrant SET first_use = '';
    END IF;
    IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'codex_access_codexgrant' AND column_name = 'sealed_key') THEN
      UPDATE public.codex_access_codexgrant SET sealed_key = '' WHERE sealed_key IS NOT NULL;
    END IF;
    IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'public'
               AND table_name = 'codex_access_codexgrant' AND column_name = 'sync_pending') THEN
      UPDATE public.codex_access_codexgrant SET sync_pending = (monthly_tokens > 0);
      IF EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'public'
                 AND table_name = 'codex_access_codexgrant' AND column_name = 'unconfirmed_tokens') THEN
        -- The live gateway can still apply writes newer than this backup, even for a paused member.
        UPDATE public.codex_access_codexgrant SET unconfirmed_tokens = 0;
        RAISE NOTICE '请先关闭网页 AI 和本地入口、停止网关并核对在途写入，离线执行 hold_codex --confirm。';
      END IF;
    ELSE
      UPDATE public.codex_access_codexgrant SET monthly_tokens = 0;
    END IF;
    RAISE NOTICE 'AI 网关和设备凭证已作废。运维核对后请管理员或导师重新保存成员额度，成员再领取密钥。';
  END IF;
END
$restore$;
CODEX_SQL
then
  in_db 'dropdb -U "$POSTGRES_USER" "$NEW"' || true
  die "无法在临时库暂停本地 Codex，当前的数据没有变化"
fi

echo "== 停止网站，换上恢复的数据库"
dc stop backend web
# Both names change in one transaction. The psql variables quote identifiers, not SQL literals.
if ! in_db 'psql -X -q --single-transaction -v ON_ERROR_STOP=1 \
  -v LIVE="$POSTGRES_DB" -v NEW="$NEW" -v OLD="$OLD" -U "$POSTGRES_USER" -d postgres -f -' <<'SQL'
ALTER DATABASE :"LIVE" RENAME TO :"OLD";
ALTER DATABASE :"NEW" RENAME TO :"LIVE";
SQL
then
  # A disconnected client may have missed the commit acknowledgement. Only resume the
  # normal site if the old state is proven (original and staging present, archive absent).
  state=$(in_db 'psql -X -qtA -v ON_ERROR_STOP=1 \
    -v LIVE="$POSTGRES_DB" -v NEW="$NEW" -v OLD="$OLD" -U "$POSTGRES_USER" -d postgres -f -' <<'SQL'
SELECT CASE WHEN EXISTS (SELECT FROM pg_database WHERE datname = :'LIVE')
             AND EXISTS (SELECT FROM pg_database WHERE datname = :'NEW')
             AND NOT EXISTS (SELECT FROM pg_database WHERE datname = :'OLD')
            THEN 'original' ELSE 'unknown' END;
SQL
  ) || state=unknown
  if [[ "$state" == original && -z "$keep_stopped" ]]; then
    dc up -d backend web && healthy ||
      die "原数据库仍在；网站未通过启动检查，请查看 Compose 日志"
    die "换库失败，原数据库未变且网站已恢复；临时数据库保留为 $new"
  fi
  die "换库未确认，保持网站停止；请核对原库、$old 和 $new（未开始恢复文件）"
fi
# A full disk can stop the file restore halfway: keep the database from before until the end.
trap 'rc=$?; rm -rf "$tmp"; [ $rc = 0 ] || echo "恢复没有完成，网站可能停着。恢复前的数据库保留为 $old：处理好原因（例如磁盘空间）后重新运行本脚本，确认无误后按 README 备份与恢复一节删掉它" >&2' EXIT

# A member first authorized after the snapshot has no row to put on hold in the restored database.
codex_mappings() {
  dc exec -T -e SOURCE="$1" db sh -c 'psql -XqtA -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "${SOURCE:-$POSTGRES_DB}" -f -' <<'SQL' | LC_ALL=C sort
SELECT to_regclass('public.codex_access_codexgrant') IS NOT NULL AS has_grants \gset
\if :has_grants
SELECT group_id, member_id, identity, caller FROM public.codex_access_codexgrant;
\endif
SQL
}
keep_old=''
if ! codex_mappings "$old" >"$tmp/before" || ! codex_mappings '' >"$tmp/after" ||
   ! LC_ALL=C comm -23 "$tmp/before" "$tmp/after" >"$tmp/missing" || [ -s "$tmp/missing" ]; then
  keep_old=1
  mkdir -p "run/codex/reconcile/$old" || die "无法标记本地 Codex 待核对状态，请保持关闭并核对 $old 的用量归属"
  echo "保留原库 $old。本地 Codex 用量归属待核对，请按 README 对账后再开通。" >&2
fi

if [ -z "$db_only" ]; then
  echo "== 恢复上传的文件"
  restic restore "$snap:/data/files" --target /data/files --delete
fi

echo "== 启动网站"
dc up -d
healthy || die "网站没有正常启动，请查看：docker compose --env-file $ENV_FILE logs backend"
if [ -z "$keep_old" ]; then
  in_db 'dropdb -U "$POSTGRES_USER" "$OLD"'
fi
echo "已恢复到快照 $snap"
