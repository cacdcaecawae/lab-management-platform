from datetime import timedelta

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from accounts.models import User
from conftest import enable_mail
from core.models import SiteSettings
from system.models import OpsRun

URL = "/api/system/storage-status/"
pytestmark = pytest.mark.django_db


def record(*args, ago=None, **options):
    call_command("record_ops_run", *args, **options)
    run = OpsRun.objects.first()
    if ago is not None:
        run.finished_at = timezone.now() - ago
        run.save()
    return run


def status(api, ops):
    return api(ops).get(URL).json()


def test_fresh_install_has_no_backup_and_needs_attention(api, ops):
    data = status(api, ops)
    assert data["backup"] == {"last_ok": None, "last_failure": None, "overdue": True, "failing": False}
    assert data["drill"] == {"last": None, "overdue": False}  # nothing to drill before the first backup
    assert data["attention"] is True


def test_good_backup_clears_attention_and_overdue_comes_back(api, ops):
    run = record("backup", "ok", snapshot="abcdef12", detail="标签 daily")
    data = status(api, ops)
    assert data["backup"]["last_ok"]["snapshot"] == "abcdef12"
    assert data["backup"]["last_ok"]["detail"] == "标签 daily"
    assert data["attention"] is False
    run.finished_at = timezone.now() - timedelta(hours=27)
    run.save()
    data = status(api, ops)
    assert data["backup"]["overdue"] is True and data["attention"] is True


def test_failure_after_success_is_failing_until_the_next_success(api, ops):
    record("backup", "ok", snapshot="abcdef12", ago=timedelta(hours=2))
    record("backup", "failed", detail="导出数据库失败", ago=timedelta(hours=1))
    data = status(api, ops)
    assert data["backup"]["failing"] is True and data["backup"]["overdue"] is False
    assert data["backup"]["last_failure"]["detail"] == "导出数据库失败"
    assert data["attention"] is True
    record("backup", "ok", snapshot="bcdef123")
    data = status(api, ops)
    assert data["backup"]["failing"] is False and data["attention"] is False
    assert data["backup"]["last_failure"]["detail"] == "导出数据库失败"  # still shown, as history


def test_drill_due_a_month_after_first_backup_or_last_good_drill(api, ops):
    record("backup", "ok", snapshot="abcdef12", ago=timedelta(days=36))
    record("backup", "ok", snapshot="bcdef123")
    assert status(api, ops)["drill"]["overdue"] is True
    record("drill", "ok", snapshot="abcdef12", detail="附件校验 3 项")
    data = status(api, ops)
    assert data["drill"]["overdue"] is False and data["drill"]["last"]["detail"] == "附件校验 3 项"
    assert data["attention"] is False
    record("drill", "failed", detail="退出码 1")
    assert status(api, ops)["attention"] is True


def test_command_validates_and_keeps_the_newest_per_kind(settings):
    with pytest.raises(CommandError):
        call_command("record_ops_run", "backup", "ok", snapshot="not-hex")
    with pytest.raises(CommandError):
        call_command("record_ops_run", "restore", "ok")
    call_command("record_ops_run", "drill", "ok")
    for i in range(201):
        call_command("record_ops_run", "backup", "ok" if i else "failed", detail="x" * 300)
    assert OpsRun.objects.filter(kind="backup").count() == 200
    assert not OpsRun.objects.filter(kind="backup", ok=False).exists()  # the oldest went first
    assert OpsRun.objects.filter(kind="drill").count() == 1
    assert len(OpsRun.objects.first().detail) == 200


def test_only_ops_can_read(api, manager):
    assert api(manager).get(URL).status_code == 403


def test_failure_alerts_are_private_and_separate_for_backup_and_drill(ops, manager, mailoutbox, monkeypatch):
    enable_mail()
    monkeypatch.setenv("SITE_URL", "https://lab.example.test")
    User.objects.filter(pk=ops.pk).update(email="first@example.test")
    User.objects.filter(pk=manager.pk).update(email="group@example.test")
    for name, active, initial in [("second", True, False), ("inactive", False, False), ("new", True, True)]:
        User.objects.create(username=name, email=f"{name}@example.test", is_active=active,
                            must_change_password=initial, is_superuser=True)
    for kind in ("backup", "drill"):
        run = record(kind, "failed", detail="private tag", snapshot="deadbeef")
        record(kind, "failed")
        message = mailoutbox[-1]
        assert message.subject == f"[Phase] {run.get_kind_display()}失败"
        assert message.to == [] and sorted(message.bcc) == ["first@example.test", "second@example.test"]
        assert "Bcc" not in message.message()
        assert "https://lab.example.test/system/storage" in message.body
        assert timezone.localtime(run.finished_at).strftime("%Y-%m-%d %H:%M") in message.body
        for part in (message.body, message.alternatives[0][0]):
            assert "private tag" not in part and "deadbeef" not in part
    assert len(mailoutbox) == 2 and OpsRun.objects.count() == 4
    record("backup", "ok")
    assert len(mailoutbox) == 2
    record("backup", "failed")
    assert len(mailoutbox) == 3
    later = timezone.now() + timedelta(minutes=61)
    monkeypatch.setattr("django.core.cache.backends.db.tz_now", lambda: later)
    record("drill", "failed")
    assert len(mailoutbox) == 4


def test_missing_mail_config_or_recipients_do_not_consume_the_alert(ops, mailoutbox):
    User.objects.filter(pk=ops.pk).update(email="first@example.test")
    record("backup", "failed")
    enable_mail()
    User.objects.filter(pk=ops.pk).update(email="")
    record("backup", "failed")
    assert not mailoutbox
    User.objects.filter(pk=ops.pk).update(email="first@example.test")
    record("backup", "failed")
    assert len(mailoutbox) == 1 and OpsRun.objects.count() == 3


def test_smtp_timeout_keeps_the_result_and_limits_retries(ops, monkeypatch):
    enable_mail()
    User.objects.filter(pk=ops.pk).update(email="first@example.test")
    attempts = []

    def timeout(*args, **kwargs):
        attempts.append(OpsRun.objects.filter(ok=False).count())
        raise TimeoutError()

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", timeout)
    record("drill", "failed")
    record("drill", "failed")
    assert attempts == [1]
    assert OpsRun.objects.filter(kind="drill", ok=False).count() == 2
    assert SiteSettings.load().last_mail_error_at
