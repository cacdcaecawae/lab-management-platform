from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from codex_access.models import CodexGrant


class Command(BaseCommand):
    help = "离线作废本地 Codex 凭证，等待导师重新核对额度。"

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true")
        parser.add_argument("--pending-only", action="store_true", help="只处理未确认的写入。恢复网关备份时不要用。")

    @transaction.atomic
    def handle(self, *args, confirm=False, pending_only=False, **options):
        if not confirm:
            scope = "未确认写入所涉及" if pending_only else "所有"
            raise CommandError(f"请先关闭本地 Codex 入口并停止网关。加 --confirm 将作废{scope}成员的本地密钥和配置包。")
        grants = CodexGrant.objects.all()
        if pending_only:
            grants = grants.filter(unconfirmed_tokens__isnull=False)
        count = grants.filter(monthly_tokens__gt=0).update(
            sync_pending=True, unconfirmed_tokens=None, digest=None, suffix="", ticket_digest=None, ticket_until=None,
        )
        grants.filter(monthly_tokens=0, unconfirmed_tokens__isnull=False).update(unconfirmed_tokens=None, sync_pending=False)
        self.stdout.write(f"已暂停 {count} 条授权。请核对恢复后的剩余额度并重新保存。")
