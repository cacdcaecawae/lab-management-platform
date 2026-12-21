from cryptography.fernet import InvalidToken
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

from .credentials import smtp_cipher_v1


class SiteSettings(models.Model):
    """Platform-wide settings, edited by the ops account in 系统管理. A single row (pk=1): mail and the site notice."""

    class Security(models.TextChoices):
        SSL = "ssl", "SSL"
        STARTTLS = "starttls", "STARTTLS"
        NONE = "none", "不加密"

    mail_enabled = models.BooleanField("启用邮件", default=False)
    mail_host = models.CharField("SMTP 服务器", max_length=200, blank=True)
    mail_port = models.PositiveIntegerField("端口", default=465, validators=[MinValueValidator(1), MaxValueValidator(65535)])
    mail_security = models.CharField("加密方式", max_length=10, choices=Security.choices, default=Security.SSL)
    mail_username = models.CharField("账号", max_length=200, blank=True)
    sealed_mail_password = models.TextField("授权码", blank=True, editable=False)
    mail_from = models.EmailField("发件人地址", blank=True, help_text="留空时用账号作发件人")
    last_mail_error = models.TextField("最近一次发送失败的原因", blank=True)
    last_mail_error_at = models.DateTimeField("最近一次发送失败的时间", null=True, blank=True)
    # The banner every signed-in account sees at the top of the page; empty text = none. notice_at marks a new one,
    # so a banner someone closed comes back. Changes go to the ops event log, not this row's (mail) history.
    notice_text = models.CharField("公告", max_length=120, blank=True)
    notice_detail = models.TextField("公告详情", blank=True)
    notice_at = models.DateTimeField("公告发布时间", null=True, blank=True)
    history = HistoricalRecords(excluded_fields=[
        "sealed_mail_password", "last_mail_error", "last_mail_error_at", "notice_text", "notice_detail", "notice_at",
    ])

    class Meta:
        verbose_name = verbose_name_plural = "系统设置"

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]

    @classmethod
    def notice(cls):
        """The banner on show as {text, detail, at}, or None."""
        row = cls.objects.filter(pk=1).exclude(notice_text="").values("notice_text", "notice_detail", "notice_at").first()
        return row and {"text": row["notice_text"], "detail": row["notice_detail"], "at": row["notice_at"]}

    @property
    def mail_password(self):
        if not self.sealed_mail_password:
            return ""
        try:
            return smtp_cipher_v1().decrypt(self.sealed_mail_password.encode()).decode()
        except (InvalidToken, UnicodeDecodeError):
            return None  # Unreadable. Never send anonymously, but let ops replace it.

    @mail_password.setter
    def mail_password(self, password):
        self.sealed_mail_password = smtp_cipher_v1().encrypt(password.encode()).decode() if password else ""

    @property
    def sender(self):
        return self.mail_from or self.mail_username


class ModuleSettings(models.Model):
    """One selection for the site. A missing row or null keeps deployment defaults."""
    enabled = models.JSONField(null=True)
    ai = models.JSONField(null=True, editable=False)
    next_probe_at = models.DateTimeField(null=True, editable=False)
    revision = models.PositiveIntegerField(default=0)
    changed_by = models.ForeignKey("accounts.User", null=True, on_delete=models.SET_NULL, related_name="+")
    changed_at = models.DateTimeField(auto_now=True)


class Notification(models.Model):
    """Private event summary. The linked business endpoint still enforces its own permissions."""

    recipient = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    group = models.ForeignKey("accounts.ResearchGroup", on_delete=models.CASCADE, related_name="+")
    audience_role = models.CharField(max_length=16, blank=True)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "group", "-created_at", "-id"], name="notify_rec_group_latest"),
            models.Index(fields=["recipient", "group", "read_at"], name="notify_rec_group_read"),
            models.Index(fields=["read_at"], name="notify_retention"),
        ]


class AdminEvent(models.Model):
    """Immutable identities at the time of a management action, including accounts later removed."""
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id = models.PositiveBigIntegerField()
    actor = models.CharField(max_length=50)
    group_id = models.PositiveBigIntegerField(null=True)
    group = models.CharField(max_length=100, blank=True)
    target_id = models.PositiveBigIntegerField(null=True)
    target = models.CharField(max_length=50, blank=True)
    action = models.CharField(max_length=32)
    outcome = models.CharField(max_length=12)
    batch = models.CharField(max_length=24, blank=True)
    changes = models.JSONField()

    class Meta:
        ordering = ("-at", "-pk")
        indexes = [models.Index(fields=["group_id", "-at"], name="admin_event_by_group")]
