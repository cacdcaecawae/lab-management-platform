from cryptography.fernet import InvalidToken
from django.db import migrations, models

from core.credentials import smtp_cipher_v1


def convert(apps, schema_editor, *, reverse=False):
    rows = apps.get_model("core", "SiteSettings").objects.using(schema_editor.connection.alias)
    cipher = smtp_cipher_v1()
    for row in rows.exclude(sealed_mail_password=""):
        value = row.sealed_mail_password.encode()
        if reverse:
            try:
                password = cipher.decrypt(value).decode()
            except (InvalidToken, UnicodeDecodeError):
                raise RuntimeError("无法还原邮件授权码，请检查原站点密钥或重新填写授权码") from None
            if len(password) > 200:
                raise RuntimeError("邮件授权码超过旧版长度限制，请先更换授权码")
        else:
            password = cipher.encrypt(value).decode()
            if row.sealed_mail_password in row.last_mail_error:
                rows.filter(pk=row.pk).update(last_mail_error="邮件服务器返回了敏感信息，请检查邮件设置")
        rows.filter(pk=row.pk).update(sealed_mail_password=password)


def unseal(apps, schema_editor):
    convert(apps, schema_editor, reverse=True)


class Migration(migrations.Migration):
    dependencies = [("core", "0006_admin_event")]

    operations = [
        migrations.RenameField("sitesettings", "mail_password", "sealed_mail_password"),
        migrations.AlterField("sitesettings", "sealed_mail_password", models.TextField("授权码", blank=True, editable=False)),
        migrations.RunPython(convert, unseal),
    ]
