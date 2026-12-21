from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from rest_framework.exceptions import APIException

from accounts.models import User
from accounts.security_email import authorize_recovery


class Command(BaseCommand):
    help = "线下核验身份后为后台账号发送恢复验证码。不会直接更改邮箱。"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--operator", required=True)
        parser.add_argument("--identity-checked", action="store_true")

    def handle(self, username, operator, identity_checked, **options):
        if not identity_checked:
            raise CommandError("请先线下核验账号归属，再指定 --identity-checked")
        actor = User.objects.filter(username=operator, is_superuser=True, is_active=True).first()
        target = User.objects.filter(username=username, is_active=True).first()
        if not actor or not target or not (target.is_staff or target.is_superuser):
            raise CommandError("请指定有效的运维操作人和后台账号")
        address = input("新邮箱：").strip()
        try:
            validate_email(address)
            authorize_recovery(actor, target, address)
        except (ValidationError, APIException) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write("验证码已发至新邮箱。请本人在登录页选择「无法使用原邮箱？」完成更换。")
