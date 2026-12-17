from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from codex_access.models import CodexGrant


class Command(BaseCommand):
    help = "离线作废成员的 AI 凭证，等待管理员或导师重新核对额度。"

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true")
        parser.add_argument("--pending-only", action="store_true", help="只处理未确认的写入。恢复网关备份时不要用。")

    @transaction.atomic
    def handle(self, *args, confirm=False, pending_only=False, **options):
        if not confirm:
            scope = "未确认写入所涉及" if pending_only else "所有"
            raise CommandError(f"请先关闭网页 AI、本地 Codex 入口并停止网关。加 --confirm 将作废{scope}成员的网关凭证、本地密钥和配置包。")
        grants = CodexGrant.objects.all()
        if pending_only:
            grants = grants.filter(pending_amount__isnull=False)
        grants.exclude(sealed_key=None).update(sealed_key="")
        count = grants.filter(quota_amount__gt=0).update(
            sync_pending=True, pending_amount=None, digest=None, suffix="", ticket_digest=None, ticket_until=None,
        )
        grants.filter(quota_amount=0, pending_amount__isnull=False).update(pending_amount=None, sync_pending=False)
        self.stdout.write(f"已暂停 {count} 条授权。请核对恢复后的剩余额度并重新保存。")
