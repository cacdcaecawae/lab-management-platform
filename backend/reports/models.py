from django.conf import settings
from django.core.files.storage import storages
from django.db import models
from simple_history.models import HistoricalRecords

from core.files import stored_name


class WeeklyReport(models.Model):
    """周报：每人每周一个压缩包（ReportPackage），传完即已提交，week_start 为周一，周六截止。个人数据：本人 + 本组导师可见。

    状态：已提交 → 已阅；学生替换压缩包后重新变成已提交。文字、关联记录和草稿来自改用压缩包之前，只读。"""

    class Status(models.TextChoices):
        DRAFT = "draft", "草稿"
        SUBMITTED = "submitted", "已提交"
        REVIEWED = "reviewed", "已阅"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="学生", on_delete=models.PROTECT, related_name="weekly_reports")
    week_start = models.DateField("周一日期")
    goals = models.TextField("本周目标", blank=True)
    done = models.TextField("完成工作", blank=True)
    findings = models.TextField("主要发现与证据", blank=True)
    next_plan = models.TextField("下周计划", blank=True)
    experiments = models.ManyToManyField("research.Experiment", verbose_name="关联实验", blank=True, related_name="weekly_reports")
    datasets = models.ManyToManyField("datasets.Dataset", verbose_name="关联数据", blank=True, related_name="weekly_reports")
    runs = models.ManyToManyField("research.ProcessingRun", verbose_name="关联处理记录", blank=True, related_name="weekly_reports")
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.DRAFT)
    submitted_at = models.DateTimeField("提交时间", null=True, blank=True)  # the first time: a replaced package keeps it
    # {dataset id: version code} pinned on submit. See datasets/versions.py.
    data_versions = models.JSONField("引用的数据版本", default=dict, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = verbose_name_plural = "周报"
        ordering = ["-week_start", "owner_id"]
        constraints = [models.UniqueConstraint(fields=["owner", "week_start"], name="uniq_report_per_week")]

    def __str__(self):
        return f"{self.owner} {self.week_start}"


def report_file_upload_to(instance, filename):
    return stored_name("reports", filename)


def package_upload_to(instance, filename):
    return stored_name("reports", filename)


def package_storage():
    return storages.create_storage({**settings.STORAGES["default"], "OPTIONS": {"location": settings.PACKAGE_ROOT}})


class ReportPackage(models.Model):
    """一次上传的压缩包（zip、7z、rar）。替换时换成新的一行。压缩包和取出的 PPT 保留 15 天，不进备份；页面图片一直保留。"""

    class Preview(models.TextChoices):
        WAITING = "waiting", "等待转换"
        READY = "ready", "可预览"
        FAILED = "failed", "无法预览"
        NONE = "none", "没有 PPT"

    report = models.OneToOneField(WeeklyReport, verbose_name="周报", on_delete=models.CASCADE, related_name="package")
    file = models.FileField("压缩包", upload_to=package_upload_to, storage=package_storage, max_length=300, blank=True)
    name = models.CharField("文件名", max_length=255)
    size = models.PositiveBigIntegerField("大小")
    uploaded_at = models.DateTimeField("上传时间", auto_now_add=True)
    files = models.JSONField("文件清单", default=list)  # [{"name", "size"}], the first thousand
    direction = models.CharField("研究方向", max_length=100, blank=True)
    number = models.CharField("周次", max_length=2, blank=True)  # as the student wrote it: holidays are not counted
    notes = models.JSONField("提示", default=list)
    # The PPT: where it is in the package, and its copy, which the background command takes out.
    ppt = models.CharField("PPT", max_length=500, blank=True)
    ppt_size = models.PositiveBigIntegerField(default=0)
    ppt_crc = models.CharField(max_length=8, blank=True)
    deck = models.FileField("PPT 文件", upload_to=package_upload_to, storage=package_storage, max_length=300, blank=True)
    preview = models.CharField("预览", max_length=8, choices=Preview.choices)
    attempts = models.PositiveSmallIntegerField(default=0)
    slides = models.FileField("页面图片", upload_to=package_upload_to, max_length=300, blank=True)
    slides_size = models.PositiveBigIntegerField(default=0)
    pages = models.PositiveSmallIntegerField("页数", default=0)
    topics = models.JSONField("本周任务", default=list)

    class Meta:
        verbose_name = verbose_name_plural = "周报压缩包"

    def __str__(self):
        return self.name


class ReportTemplate(models.Model):
    """本组的周报模板，学生在周报页下载。"""

    group = models.OneToOneField("accounts.ResearchGroup", on_delete=models.CASCADE, related_name="report_template")
    file = models.FileField("文件", upload_to=report_file_upload_to, max_length=300)
    name = models.CharField("文件名", max_length=255)
    size = models.PositiveBigIntegerField("大小")
    uploaded_at = models.DateTimeField("上传时间", auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "周报模板"

    def __str__(self):
        return self.name


class ReportFile(models.Model):
    """改用压缩包之前的附图、附件，只读。可见范围同周报。"""

    report = models.ForeignKey(WeeklyReport, verbose_name="周报", on_delete=models.CASCADE, related_name="files")
    file = models.FileField("文件", upload_to=report_file_upload_to, max_length=300)
    name = models.CharField("文件名", max_length=255)
    size = models.PositiveBigIntegerField("大小")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="上传人", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "周报附件"
        ordering = ["created_at", "id"]

    def __str__(self):
        return self.name


class ReportFeedback(models.Model):
    """导师对周报的一条评语。只增不改。"""

    report = models.ForeignKey(WeeklyReport, on_delete=models.CASCADE, related_name="feedback")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="反馈人", on_delete=models.PROTECT, related_name="+")
    content = models.TextField("评语", blank=True)  # empty: 已阅 without a word, from before packages
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = verbose_name_plural = "周报评语"
        ordering = ["created_at"]
