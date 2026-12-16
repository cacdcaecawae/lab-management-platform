from django.core.management.base import BaseCommand, CommandError

from codex_access.models import CodexGrant


class Command(BaseCommand):
    help = "单独恢复网关前作废所有本地 Codex 凭证，等待导师重新核对额度。"

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true")

    def handle(self, *args, confirm=False, **options):
        if not confirm:
            raise CommandError("请先关闭本地 Codex 入口。加 --confirm 将作废所有成员的本地密钥和配置包。")
        count = CodexGrant.objects.filter(monthly_tokens__gt=0).update(
            sync_pending=True, digest=None, suffix="", ticket_digest=None, ticket_until=None,
        )
        self.stdout.write(f"已暂停 {count} 条授权。请核对恢复后的剩余额度并重新保存。")
