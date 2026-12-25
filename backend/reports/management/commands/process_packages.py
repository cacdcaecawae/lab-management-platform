import time

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from reports.packages import clean_up, convert_next


class Command(BaseCommand):
    help = "Turn the PPT of handed-in weekly packages into pictures, and delete the packages after 15 days."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="one package, then stop")

    def handle(self, *args, once, **options):
        cleaned = None
        while True:
            wait = 20
            try:
                if cleaned != timezone.localdate():
                    cleaned = timezone.localdate()  # before it: a folder that cannot be read must not stop the previews
                    clean_up()
                wait = convert_next()
            except DatabaseError:
                self.stderr.write("周报预览暂时无法访问数据库")
            except Exception as error:
                self.stderr.write(f"周报预览出错：{type(error).__name__}")
            if once:
                return
            close_old_connections()
            time.sleep(wait)
