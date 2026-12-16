from django.core.management.base import BaseCommand

from assistant.ledger import cleanup, expire_running


class Command(BaseCommand):
    help = "清理已到保留期的 AI 对话和超过一天未发送的附件，保留用量"

    def handle(self, **options):
        expire_running()
        chats, drafts = cleanup()
        self.stdout.write(f"已清理 {chats} 个对话、{drafts} 个未发送的附件")
