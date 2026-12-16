from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assistant.ledger import cleanup, expire_running
from assistant.models import PendingFileDeletion
from core.nas_storage import StorageUnavailable


def retry_deletions():
    failed = 0
    for pending in PendingFileDeletion.objects.iterator():
        try:
            pending.remove()
        except (OSError, StorageUnavailable):
            failed += 1
    if failed:
        raise CommandError(f"仍有 {failed} 个文件待删除，请检查主存储后重新运行 prune_ai")


class Command(BaseCommand):
    help = "清理已到保留期的 AI 对话和超过一天未发送的附件，保留用量"

    def handle(self, **options):
        expire_running()
        chats, drafts = cleanup()
        transaction.on_commit(retry_deletions)
        self.stdout.write(f"已清理 {chats} 个对话、{drafts} 个未发送的附件")
