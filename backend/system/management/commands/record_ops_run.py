import re

from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User
from core import mail
from system.models import OpsRun

KEEP = 200  # per kind


def alert_ops(run):
    key = f"ops-failure:{run.kind}"
    if run.ok:
        cache.delete(key)
        return
    if not mail.enabled():
        return
    ops = User.objects.filter(is_superuser=True, is_active=True, must_change_password=False)
    recipients = {address.strip() for address in ops.values_list("email", flat=True) if address.strip()}
    # A timeout can mean the server accepted the message. Leave the claim in place until recovery or expiry.
    if not recipients or not cache.add(key, True, timeout=3600):
        return
    title = f"{run.get_kind_display()}失败"
    when = timezone.localtime(run.finished_at).strftime("%Y-%m-%d %H:%M (UTC%z)")
    body = f"{when}，{title}。请打开「系统管理 → 存储与备份」查看结果，核对服务器日志，排除故障后重试。"
    mail.send(f"[Phase] {title}", body, recipients, bcc=True, link="/system/storage")


class Command(BaseCommand):
    help = "记录服务器上一次备份或恢复演练的结果（由 scripts/backup.sh、scripts/restore-drill.sh 调用）。"

    def add_arguments(self, parser):
        parser.add_argument("kind", choices=OpsRun.Kind.values)
        parser.add_argument("result", choices=["ok", "failed"])
        parser.add_argument("--snapshot", default="")
        parser.add_argument("--detail", default="")

    def handle(self, *args, kind, result, snapshot, detail, **options):
        if not re.fullmatch(r"[0-9a-f]{0,64}", snapshot):
            raise CommandError("快照编号应是十六进制")
        run = OpsRun.objects.create(kind=kind, ok=result == "ok", snapshot=snapshot, detail=detail[:200])
        old = list(OpsRun.objects.filter(kind=kind).values_list("pk", flat=True)[KEEP:])
        OpsRun.objects.filter(pk__in=old).delete()
        try:
            alert_ops(run)
        except Exception:
            self.stderr.write("任务结果已记录，运维邮件提醒处理失败。")
