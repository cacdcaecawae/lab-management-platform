"""The monthly restore drill's sampler (scripts/restore-drill-verify.py, run inside the backend image): which uploaded
files it checks in the snapshot, and against what."""
import importlib.util
import json
from pathlib import Path

import pytest

from accounts.models import User
from achievements.models import Achievement
from assistant.models import Access, Attachment
from reports.models import ReportPackage, WeeklyReport

pytestmark = pytest.mark.django_db
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "restore-drill-verify.py"


@pytest.fixture
def drill():
    spec = importlib.util.spec_from_file_location("restore_drill_verify", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_kind_of_uploaded_file_is_sampled(drill, student_a, group, capsys):
    # Pictures and full texts have no checksum column; the drill still has to find them in the snapshot.
    avatar, fulltext = "avatars/" + "a" * 32 + ".jpg", "achievements/" + "b" * 32 + ".pdf"
    User.objects.filter(pk=student_a.pk).update(avatar=avatar)
    Achievement.objects.create(group=group, type="paper", title="t", authors="甲", date="2026-01-01",
                               status="published", created_by=student_a, fulltext=fulltext)
    drill.sample(20, "seed")
    rows = json.loads(capsys.readouterr().out)
    # no history copies, and only that they are in the snapshot: neither table records a checksum or a size
    assert sorted(rows) == [["accounts.User.avatar", avatar, "present"], ["achievements.Achievement.fulltext", fulltext, "present"]]


@pytest.mark.parametrize("preview_size, expected", [(178, "size:178"), (None, "present")])
def test_preview_uses_its_own_size(drill, student_a, group, capsys, preview_size, expected):
    access = Access.objects.create(group=group, member=student_a, changed_by=student_a)
    original, preview = "ai/" + "a" * 32 + ".pdf", "ai/" + "b" * 32 + ".zip"
    Attachment.objects.create(access=access, name="sample.pdf", original=original, size=193,
                              preview=preview, preview_size=preview_size)
    drill.sample(20, "seed")
    assert sorted(json.loads(capsys.readouterr().out)) == [
        ["assistant.Attachment.original", original, "size:193"],
        ["assistant.Attachment.preview", preview, expected],
    ]


def test_weekly_packages_are_not_expected_in_a_backup(drill, student_a, capsys):
    report = WeeklyReport.objects.create(owner=student_a, week_start="2026-12-21")
    package, slides = "reports/" + "a" * 32, "reports/" + "b" * 32 + ".zip"
    ReportPackage.objects.create(report=report, file=package + ".7z", deck=package + ".pptx", size=10, ppt_size=5,
                                 slides=slides, slides_size=178, preview="ready")
    drill.sample(20, "seed")
    assert json.loads(capsys.readouterr().out) == [["reports.ReportPackage.slides", slides, "size:178"]]
