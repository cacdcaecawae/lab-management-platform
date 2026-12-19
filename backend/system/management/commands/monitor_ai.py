import time
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections

from system.ai_checks import run_due


class Command(BaseCommand):
    help = "Run due, explicitly enabled AI service probes."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--heartbeat", type=Path)

    def handle(self, *args, once, heartbeat, **options):
        if once:
            return run_due()
        while True:
            try:
                run_due()
                if heartbeat:
                    heartbeat.touch()
            except DatabaseError:
                self.stderr.write("AI 服务检测暂时无法访问数据库")
            except Exception as error:
                self.stderr.write(f"AI 服务检测出错：{type(error).__name__}")
            finally:
                close_old_connections()
            time.sleep(20)
