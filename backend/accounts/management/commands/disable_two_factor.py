from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import two_factor
from accounts.models import User


class Command(BaseCommand):
    help = "线下核验身份后关闭后台账号的二次验证，并退出其所有网页会话。"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--operator", required=True)
        parser.add_argument("--identity-checked", action="store_true")

    @transaction.atomic
    def handle(self, username, operator, identity_checked, **options):
        if not identity_checked:
            raise CommandError("请先线下核验账号归属，再指定 --identity-checked")
        actor = User.objects.filter(username=operator, is_superuser=True, is_active=True).first()
        target = User.objects.select_for_update().filter(username=username, is_active=True).first()
        if not actor or not target or not (target.is_staff or target.is_superuser):
            raise CommandError("请指定有效的运维操作人和后台账号")
        if not target.two_factor_enabled:
            raise CommandError("此账号未开启二次验证")
        two_factor.disable(target, actor=actor)
        self.stdout.write("二次验证已关闭，已退出该账号的所有网页会话。")
