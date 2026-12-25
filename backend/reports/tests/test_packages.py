"""A week's package: handed in, replaced, read; its PPT as pictures; gone after 15 days."""
import json
import os
import struct
import time
import tracemalloc
import zipfile
from datetime import date, timedelta
from io import BytesIO

import pytest
from django.core import mail as django_mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

from accounts.models import this_monday
from conftest import enable_mail
from core import renderer
from core.models import Notification
from reports import packages
from reports.models import ReportPackage, WeeklyReport
from reports.tests.packages import FILES, JPEG, PPT, ROOT, pictures, zipped

pytestmark = pytest.mark.django_db
URL = "/api/reports/package/"
WEEK = date(2026, 12, 14)
S = WeeklyReport.Status
SEVEN = b"7z\xbc\xaf\x27\x1c" + b"0" * 40


@pytest.fixture(autouse=True)
def late_december(monkeypatch):
    """Friday 25 December 2026."""
    now = timezone.make_aware(timezone.datetime(2026, 12, 25, 12))
    monkeypatch.setattr(timezone, "now", lambda: now)


@pytest.fixture
def container(monkeypatch):
    """The ai-preview container: what it is asked, and answers by job."""
    asked = []
    answers = {"pptx": lambda data, **_: pictures(), "extract": lambda data, **_: b"slides",
               "list": lambda data, **_: json.dumps([[path, len(data), "0000ABCD"] for path, data in FILES.items()]).encode()}

    def call(job, data, *, limit, seconds=None, **params):
        asked.append((job, params))
        return answers[job](data, **params)

    monkeypatch.setattr(renderer, "call", call)
    call.asked, call.answers = asked, answers
    return call


def hand_in(client, file, week=WEEK):
    return client.post(URL, {"week_start": week.isoformat(), "file": file})


def on_disk(settings):
    folder = settings.MEDIA_ROOT.parent
    return sorted(p.relative_to(folder).parts[0] for p in folder.rglob("*") if p.is_file())


def error(response):
    assert response.status_code == 400, response.data
    return response.data["errors"]["file"][0]


def test_from_hand_in_to_the_slides(api, student_a, student_b, advisor, other_advisor, manager, container, settings):
    student = api(student_a)
    r = hand_in(student, zipped())
    assert r.status_code == 201, r.data
    assert r.data["status"] == "submitted" and r.data["week_start"] == "2026-12-14"
    package = r.data["package"]
    assert (package["name"], package["direction"], package["number"]) == ("张三_20261219_超声成像.zip", "超声成像", "15")
    assert (package["preview"], package["notes"], package["ppt"], package["available"]) == ("waiting", [], "", True)
    assert package["kept_until"] == date(2027, 1, 9)
    assert [f["name"] for f in package["files"]] == list(FILES)
    assert Notification.objects.get(recipient=advisor).body == "s_a · 12月19日"

    assert packages.convert_next() == 0 and packages.convert_next() == 3  # done, then nothing to do
    shown = student.get(f"/api/reports/{r.data['id']}/").data["package"]
    assert (shown["preview"], shown["pages"], shown["topics"], shown["ppt"]) == ("ready", 2, ["标定"], f"{ROOT}_周报.pptx")
    assert on_disk(settings) == ["data", "packages", "packages"]
    listed = student.get("/api/reports/").data["results"][0]["package"]
    assert listed["preview"] == "ready" and "files" not in listed

    base = f"/api/report-packages/{shown['id']}/"
    for reader in (student, api(advisor)):
        picture = reader.get(base + "pages/2/")
        assert picture.content == JPEG + b"\x02" and picture["Cache-Control"].startswith("private")
        assert reader.get(base + "pages/3/").status_code == 404
        assert b"".join(reader.get(base + "ppt/").streaming_content) == b"slides"
        whole = reader.get(base + "package/")
        assert whole["Content-Disposition"].startswith("attachment")
        assert zipfile.ZipFile(BytesIO(b"".join(whole.streaming_content))).read(PPT) == b"slides"
    for outsider in (student_b, manager, other_advisor):
        assert api(outsider).get(f"/api/reports/{r.data['id']}/").status_code == 404
        for part in ("pages/1/", "ppt/", "package/"):
            assert api(outsider).get(base + part).status_code == 404


def test_a_deck_longer_than_the_preview_says_so(api, student_a, container):
    """Without it the last picture looks like the last slide, and reaching it marks the report as read."""
    container.answers["pptx"] = lambda data, **_: pictures(pages=60, slides=75)
    student = api(student_a)
    report = hand_in(student, zipped({"周报.pptx": b"slides"})).data
    assert packages.convert_next() == 0
    package = student.get(f"/api/reports/{report['id']}/").data["package"]
    assert package["pages"] == 60 and package["notes"] == ["没有 01_周报 文件夹", "PPT 有 75 页，只能预览前 60 页"]


def test_replacing_makes_it_unread_and_keeps_the_first_time(api, student_a, advisor, container, settings, monkeypatch,
                                                            django_capture_on_commit_callbacks):
    student, reader = api(student_a), api(advisor)
    first = hand_in(student, zipped()).data
    packages.convert_next()
    url = f"/api/reports/{first['id']}/"
    assert reader.post(url + "read/", {"package": first["package"]["id"]}, format="json").data["status"] == "reviewed"
    later = timezone.now() + timedelta(days=1)
    monkeypatch.setattr(timezone, "now", lambda: later)
    with django_capture_on_commit_callbacks(execute=True):
        second = hand_in(student, zipped({PPT: b"better slides"})).data
    assert second["id"] == first["id"] and second["package"]["id"] != first["package"]["id"]
    assert second["status"] == "submitted" and second["submitted_at"] == first["submitted_at"]
    assert on_disk(settings) == ["packages"]  # the first package, its PPT and its pictures are gone
    assert Notification.objects.filter(recipient=advisor).count() == 2
    hand_in(student, zipped())  # still unread: no third notice
    assert Notification.objects.filter(recipient=advisor).count() == 2
    # the advisor's page still shows the package before: nobody has seen this one
    stale = reader.post(url + "read/", {"package": first["package"]["id"]}, format="json")
    assert stale.status_code == 409 and WeeklyReport.objects.get().status == S.SUBMITTED
    said = reader.post(url + "feedback/", {"content": "加上误差条", "package": first["package"]["id"]}, format="json")
    assert said.status_code == 200 and said.data["status"] == "submitted" and len(said.data["feedback"]) == 1


def test_a_preview_finished_after_a_replacement_is_dropped(api, student_a, container, settings):
    student = api(student_a)
    hand_in(student, zipped())

    def replaced(data, **_):
        hand_in(student, zipped({PPT: b"new"}))
        return pictures()

    container.answers["pptx"] = replaced
    packages.convert_next()
    package = ReportPackage.objects.get()
    assert (package.preview, package.slides.name, package.ppt_size) == ("waiting", "", 3)
    assert "data" not in on_disk(settings)


@pytest.mark.parametrize("gbk", [False, True])
def test_names_of_a_zip_from_windows(api, student_a, gbk):
    package = hand_in(api(student_a), zipped(gbk=gbk)).data["package"]
    assert [f["name"] for f in package["files"]] == list(FILES) and package["notes"] == []


def test_which_ppt_and_what_to_say(api, student_a, container):
    def notes(files, week=WEEK):
        r = hand_in(api(student_a), zipped(files), week)
        assert r.status_code == 201, r.data
        return r.data["package"]["notes"], ReportPackage.objects.get(report=r.data["id"]).ppt

    own = {f"{ROOT}/01_周报/a.pptx": b"1", f"{ROOT}/01_周报/b.ppt": b"22", f"{ROOT}/05_其他附件/c.pptx": b"333"}
    assert notes(own) == ([], f"{ROOT}/01_周报/b.ppt")  # of the folder, the largest
    assert notes({"x/a.pptx": b"4", "x/~$a.pptx": b"55555", "__MACOSX/x/._a.pptx": b"66666"}) == (["没有 01_周报 文件夹"], "x/a.pptx")
    assert notes({"x/a.docx": b"4"}) == (["没有找到 PPT"], "")
    assert WeeklyReport.objects.get().package.preview == "none"
    assert notes({PPT: b"same"}, WEEK - timedelta(days=7))[0] == []
    assert notes({PPT: b"same"})[0] == ["PPT 和 12月12日的一样"]


def test_a_ppt_too_large_for_a_preview_is_still_handed_in(api, student_a, monkeypatch):
    monkeypatch.setattr(packages, "DECK_LIMIT", 3)
    package = hand_in(api(student_a), zipped()).data["package"]
    assert package["preview"] == "failed" and package["notes"] == ["PPT 超过 50 MB，不能预览"]


def test_refused_packages(api, student_a, container, settings, monkeypatch):
    student = api(student_a)
    whole = zipped().read()
    assert error(hand_in(student, SimpleUploadedFile("a.zip", b"hello"))) == "只收 zip、7z 和 rar"
    assert "不完整" in error(hand_in(student, SimpleUploadedFile("a.zip", whole[:-30])))
    locked = bytearray(whole)
    for mark in (b"PK\x03\x04", b"PK\x01\x02"):
        at = locked.index(mark) + (6 if mark[2] == 3 else 8)
        locked[at] |= 1
    assert "密码" in error(hand_in(student, SimpleUploadedFile("a.zip", bytes(locked))))
    assert "没有文件" in error(hand_in(student, zipped({"空文件夹/": b""})))
    with monkeypatch.context() as patch:
        patch.setattr(packages, "CONTENTS_LIMIT", 100)
        assert "太多" in error(hand_in(student, zipped()))
        patch.setattr(packages, "LIMIT", 100)
        assert hand_in(student, zipped()).status_code == 413
    for reason, words in {"encrypted": "密码", "part": "分卷", "broken": "不完整", "crowded": "太多"}.items():
        def refused(data, reason=reason, **_):
            raise renderer.Refused(reason)
        container.answers["list"] = refused
        assert words in error(hand_in(student, SimpleUploadedFile("a.7z", SEVEN)))
    assert not WeeklyReport.objects.exists() and on_disk(settings) == []


def test_a_7z_goes_to_the_container(api, student_a, container):
    r = hand_in(api(student_a), SimpleUploadedFile("张三_20261219_超声成像.zip", SEVEN))  # its first bytes count
    assert r.status_code == 201 and r.data["package"]["notes"] == []
    packages.convert_next()
    assert container.asked == [("list", {}), ("extract", {"name": PPT}), ("pptx", {})]
    assert ReportPackage.objects.get().preview == "ready"


def test_without_the_container_a_zip_is_taken_and_a_7z_is_not(api, student_a, settings):
    settings.PHASE_AI_PREVIEW_URL = ""
    assert hand_in(api(student_a), SimpleUploadedFile("a.7z", SEVEN)).status_code == 503
    assert hand_in(api(student_a), zipped()).status_code == 201
    # not reachable is worth another try, three in all
    assert [packages.convert_next() for _ in range(4)] == [60, 60, 60, 3]
    package = ReportPackage.objects.get()
    assert package.preview == "failed" and package.deck  # the PPT itself can still be downloaded


def test_a_broken_ppt_is_not_tried_again(api, student_a, container):
    def refused(data, **_):
        raise renderer.Refused("broken")

    container.answers["pptx"] = refused
    hand_in(api(student_a), zipped())
    packages.convert_next()
    assert ReportPackage.objects.get().preview == "failed" and packages.convert_next() == 3
    # fewer bytes than the list of files said
    container.answers["extract"] = lambda data, **_: b"sli"
    hand_in(api(student_a), SimpleUploadedFile("a.7z", SEVEN))
    packages.convert_next()
    package = ReportPackage.objects.get()
    assert package.preview == "failed" and not package.deck


def test_a_ppt_larger_than_it_says_is_not_unpacked(api, student_a, container):
    whole = zipped({PPT: bytes(80 * packages.MB)}).read().replace(struct.pack("<L", 80 * packages.MB), struct.pack("<L", 1000))
    assert hand_in(api(student_a), SimpleUploadedFile("a.zip", whole)).status_code == 201
    tracemalloc.start()
    packages.convert_next()
    most = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert most < 8 * packages.MB
    package = ReportPackage.objects.get()
    assert package.preview == "failed" and not package.deck and container.asked == []


def test_a_ppt_in_a_method_without_a_limit_is_not_unpacked(api, student_a, container):
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_BZIP2) as z:
        z.writestr(PPT, b"slides")
    assert hand_in(api(student_a), SimpleUploadedFile("a.zip", out.getvalue())).status_code == 201
    packages.convert_next()
    assert ReportPackage.objects.get().preview == "failed" and container.asked == []


def test_one_bad_package_does_not_hold_up_the_others(api, student_a, student_b, container, monkeypatch):
    whole = bytearray(zipped({PPT: bytes(range(256)) * 40}).read())
    start = whole.index(PPT.encode()) + len(PPT.encode())
    whole[start:start + 8] = b"\xff" * 8  # the list of files is whole, the compressed PPT is not
    assert hand_in(api(student_a), SimpleUploadedFile("a.zip", bytes(whole))).status_code == 201
    hand_in(api(student_b), zipped())
    of = ReportPackage.objects.get
    packages.convert_next()
    packages.convert_next()
    assert (of(report__owner=student_a).preview, of(report__owner=student_b).preview) == ("failed", "ready")

    # Not the package's fault: it stays, behind the others.
    hand_in(api(student_a), zipped())
    hand_in(api(student_b), zipped())
    keep = packages.keep
    monkeypatch.setattr(packages, "keep", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "disk full")))
    with pytest.raises(OSError):
        packages.convert_next()
    monkeypatch.setattr(packages, "keep", keep)
    assert (of(report__owner=student_a).preview, of(report__owner=student_a).attempts) == ("waiting", 1)
    packages.convert_next()
    assert of(report__owner=student_b).preview == "ready"
    packages.convert_next()
    assert of(report__owner=student_a).preview == "ready"


def test_a_long_list_of_files_says_it_is_cut(api, student_a):
    report = hand_in(api(student_a), zipped({PPT: b"slides", **{f"02_数据/{n}.csv": b"1" for n in range(1000)}})).data
    assert len(report["package"]["files"]) == 1000 and "文件较多，清单只列前 1000 个" in report["package"]["notes"]


@pytest.mark.django_db(transaction=True)
def test_a_chat_attachment_goes_first(api, student_a, container):
    hand_in(api(student_a), zipped())
    from concurrent.futures import ThreadPoolExecutor

    def convert():
        try:
            return packages.convert_next()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool, renderer.preview_slot():
        assert pool.submit(convert).result(timeout=10) == 3
    package = ReportPackage.objects.get()
    assert (package.preview, package.attempts, container.asked) == ("waiting", 0, [])


def test_which_weeks(api, student_a, advisor):
    student = api(student_a)
    assert "week_start" in hand_in(student, zipped(), WEEK + timedelta(days=1)).data["errors"]
    assert "week_start" in hand_in(student, zipped(), this_monday() + timedelta(days=7)).data["errors"]
    assert hand_in(student, zipped(), this_monday()).status_code == 201
    assert hand_in(student, zipped(), this_monday() - timedelta(days=700)).status_code == 201  # no last day for a late one
    assert hand_in(api(advisor), zipped()).status_code == 403
    assert student.post(URL, {"week_start": "2026-12-14"}).status_code == 400


def test_an_earlier_written_report_takes_a_package(api, student_a):
    old = WeeklyReport.objects.create(owner=student_a, week_start=WEEK, goals="目标", status=S.DRAFT)
    r = hand_in(api(student_a), zipped())
    assert (r.data["id"], r.data["status"], r.data["goals"]) == (old.pk, "submitted", "目标") and r.data["submitted_at"]


def test_comments(api, student_a, student_b, manager, advisor, other_advisor):
    enable_mail()
    student_a.email = "a@example.com"
    student_a.save()
    report = hand_in(api(student_a), zipped()).data
    url = f"/api/reports/{report['id']}/feedback/"
    assert api(advisor).post(url, {"content": "  "}, format="json").status_code == 400
    r = api(advisor).post(url, {"content": "加上误差条", "package": report["package"]["id"]}, format="json")
    assert r.status_code == 200 and r.data["status"] == "reviewed" and r.data["feedback"][0]["content"] == "加上误差条"
    assert Notification.objects.get(recipient=student_a).title == "周报有新评语"
    assert django_mail.outbox[-1].to == ["a@example.com"] and "误差条" not in django_mail.outbox[-1].body
    assert len(api(advisor).post(url, {"content": "再看一眼"}, format="json").data["feedback"]) == 2  # also when read
    for other, code in ((student_a, 403), (student_b, 403), (manager, 403), (other_advisor, 404)):
        assert api(other).post(url, {"content": "x"}, format="json").status_code == code
        assert api(other).post(url.replace("feedback", "read"), {}, format="json").status_code == code


def test_a_draft_is_not_read(api, student_a, advisor):
    draft = WeeklyReport.objects.create(owner=student_a, week_start=WEEK)
    assert api(advisor).post(f"/api/reports/{draft.pk}/feedback/", {"content": "x"}, format="json").status_code == 409
    assert not draft.feedback.exists()


def test_gone_after_15_days(api, student_a, container, settings, monkeypatch):
    package = hand_in(api(student_a), zipped()).data["package"]
    packages.convert_next()
    storage = ReportPackage._meta.get_field("file").storage
    left = [os.path.join(storage.location, "reports", name) for name in ("old.zip", "new.zip")]
    for path in left:  # of a crash between the file and its row
        open(path, "wb").close()
    os.utime(left[0], (time.time() - 86400 * 400,) * 2)
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(days=15))  # its last day
    call_command("process_packages", once=True)
    assert not os.path.exists(left[0]) and os.path.exists(left[1]) and ReportPackage.objects.get().file
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(days=16))
    call_command("process_packages", once=True)
    os.unlink(left[1])
    assert on_disk(settings) == ["data"]  # the pictures stay
    base = f"/api/report-packages/{package['id']}/"
    student = api(student_a)
    assert student.get(base + "package/").status_code == student.get(base + "ppt/").status_code == 404
    assert student.get(base + "pages/1/").status_code == 200
    shown = student.get("/api/reports/").data["results"][0]["package"]
    assert not shown["available"] and shown["ppt"] == "" and shown["preview"] == "ready"


def test_a_failed_save_leaves_no_file(api, student_a, settings, monkeypatch):
    monkeypatch.setattr(ReportPackage, "save", lambda *a, **k: (_ for _ in ()).throw(RuntimeError))
    with pytest.raises(RuntimeError):
        hand_in(api(student_a), zipped())
    assert on_disk(settings) == [] and not WeeklyReport.objects.exists()


def test_the_groups_template(api, group, student_a, manager, advisor, other_advisor, settings, django_capture_on_commit_callbacks):
    url = "/api/reports/template/"
    student = api(student_a)
    assert student.get(url).status_code == 404 and student.get("/api/reports/owed/").data["template"] == ""
    assert student.post(url, {"file": SimpleUploadedFile("t.pptx", b"1")}).status_code == 403
    assert api(manager).post(url, {"file": SimpleUploadedFile("旧.pptx", b"1")}).status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        assert api(advisor).post(url, {"file": SimpleUploadedFile("周报模板.pptx", b"22")}).data == {"template": "周报模板.pptx"}
    assert student.get("/api/reports/owed/").data["template"] == "周报模板.pptx"
    assert b"".join(student.get(url).streaming_content) == b"22" and len(on_disk(settings)) == 1
    assert api(other_advisor).get(url).status_code == 404
