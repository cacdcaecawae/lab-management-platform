import io
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from openpyxl import load_workbook

from achievements.models import Achievement
from conftest import make_user

pytestmark = pytest.mark.django_db


def register(client, **extra):
    body = {
        "type": "paper", "title": "螺栓预紧力的导波评估", "authors": "学生甲, 学生乙, 外单位丙", "venue": "NDT&E International",
        "date": "2025-06-01", "status": "accepted", **extra,
    }
    return client.post("/api/achievements/", body, format="json")


def pdf(content=b"%PDF-1.4 paper"):
    return SimpleUploadedFile("paper.pdf", content, content_type="application/pdf")


def test_register_and_who_may_change_it(api, group, student_a, student_b, manager, other_manager):
    r = register(api(student_a), member_ids=[student_a.id, student_b.id])
    assert r.status_code == 201 and sorted(m["id"] for m in r.data["members"]) == sorted([student_a.id, student_b.id])
    aid = r.data["id"]
    assert Achievement.objects.get().group == group
    assert [x["id"] for x in api(manager).get("/api/achievements/", {"member": student_b.id}).data["results"]] == [aid]
    assert api(manager).get("/api/achievements/", {"member": manager.id}).data["count"] == 0
    assert register(api(student_a), type="patent", status="accepted").data["errors"]["status"] == ["专利的状态只能是：申请中、已授权"]
    assert api(other_manager).get(f"/api/achievements/{aid}/").status_code == 404

    outsider = make_user("s_c", group)
    assert api(outsider).get(f"/api/achievements/{aid}/").status_code == 200  # group-wide read
    assert api(outsider).patch(f"/api/achievements/{aid}/", {"status": "published"}, format="json").status_code == 403
    assert api(student_b).patch(f"/api/achievements/{aid}/", {"status": "published"}, format="json").status_code == 200
    assert api(student_b).patch(f"/api/achievements/{aid}/", {"status": "granted"}, format="json").status_code == 400

    student_b.is_active = False  # graduated: still an author of the record
    student_b.save()
    r = api(student_a).patch(f"/api/achievements/{aid}/", {"member_ids": [student_a.id, student_b.id], "notes": "终版"}, format="json")
    assert r.status_code == 200

    assert api(student_a).delete(f"/api/achievements/{aid}/").status_code == 403  # only managers delete
    assert api(manager).delete(f"/api/achievements/{aid}/").status_code == 204


def test_fulltext(api, django_capture_on_commit_callbacks, student_a, student_b, other_manager):
    aid = register(api(student_a)).data["id"]
    url = f"/api/achievements/{aid}/fulltext/"
    assert api(student_a).get(url).status_code == 404
    assert api(student_a).post(url, {"file": SimpleUploadedFile("paper.docx", b"PK")}).status_code == 400  # PDF only
    assert api(student_b).post(url, {"file": pdf()}).status_code == 403  # not an author
    r = api(student_a).post(url, {"file": pdf()})
    assert r.status_code == 200 and r.data["fulltext_name"] == "paper.pdf" and r.data["fulltext_url"] == url
    first = Path(settings.MEDIA_ROOT) / Achievement.objects.get().fulltext.name

    with django_capture_on_commit_callbacks(execute=True):
        api(student_a).post(url, {"file": pdf(b"%PDF-1.4 final")})
    assert not first.exists()  # replaced: the old file is gone, the new one is served
    r = api(student_b).get(url)
    assert b"".join(r.streaming_content) == b"%PDF-1.4 final" and r["Content-Disposition"].startswith("inline")
    assert api(other_manager).get(url).status_code == 404

    second = Path(settings.MEDIA_ROOT) / Achievement.objects.get().fulltext.name
    with django_capture_on_commit_callbacks(execute=True):
        assert api(student_a).delete(url).data["fulltext_url"] is None
    assert not second.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("delete", [False, True])
def test_title_edit_during_fulltext_replacement_or_deletion(api, student_a, manager, delete):
    author = api(student_a)
    url = f"/api/achievements/{register(author).data['id']}/"
    assert author.post(url + "fulltext/", {"file": pdf()}).status_code == 200
    writing = Event()

    def edit():
        def observe(execute, sql, params, many, context):
            # Let the other request commit once this edit reaches its lock (or, previously, its write).
            if '"achievements_achievement"' in sql and ("FOR UPDATE" in sql or sql.startswith("UPDATE ")):
                writing.set()
            return execute(sql, params, many, context)

        try:
            with connection.execute_wrapper(observe):
                return api(student_a).patch(url, {"title": "新标题"}, format="json")
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            if delete:
                assert api(manager).delete(url).status_code == 204
            else:
                assert api(manager).post(url + "fulltext/", {"file": pdf(b"%PDF revised")}).status_code == 200
            pending = pool.submit(edit)
            assert writing.wait(10)
        response = pending.result(timeout=10)
    if delete:
        assert response.status_code == 404 and not Achievement.objects.exists()
    else:
        assert response.status_code == 200 and response.data["title"] == "新标题"
        download = author.get(url + "fulltext/")
        assert download.status_code == 200
        assert b"".join(download.streaming_content) == b"%PDF revised"


@pytest.mark.django_db(transaction=True)  # the clean-up runs at a real commit, not in a test savepoint
def test_replacing_keeps_the_new_file_when_the_old_one_cannot_be_removed(api, student_a, monkeypatch):
    from django.core.files.storage import FileSystemStorage

    aid = register(api(student_a)).data["id"]
    url = f"/api/achievements/{aid}/fulltext/"
    api(student_a).post(url, {"file": pdf(b"%PDF-1.4 draft")})
    old = Achievement.objects.get().fulltext.name
    delete = FileSystemStorage.delete

    def locked(storage, name):  # e.g. a virus scanner holding the old file open on Windows
        if name == old:
            raise PermissionError(name)
        return delete(storage, name)

    monkeypatch.setattr(FileSystemStorage, "delete", locked)
    assert api(student_a).post(url, {"file": pdf(b"%PDF-1.4 final")}).status_code == 200
    kept = Achievement.objects.get().fulltext
    assert kept.name != old and kept.read() == b"%PDF-1.4 final"  # the saved record still has its file


def test_export_a_years_accepted_papers_with_full_texts(api, student_a, manager, other_manager):
    a = api(student_a)
    with_text = {}
    for title, status in (("论文一", "accepted"), ("论文二", "published")):
        aid = register(a, title=title, status=status).data["id"]
        a.post(f"/api/achievements/{aid}/fulltext/", {"file": pdf(f"%PDF {title}".encode())})
        with_text[title] = f"%PDF {title}".encode()
    register(a, title="还在投", status="submitted")
    register(a, title="去年的", date="2024-05-01")
    register(a, type="patent", title="一种螺栓检测装置", status="granted", venue="ZL2025xxxx")

    query = {"type": "paper", "year": "2025", "status": "accepted,published"}
    listed = a.get("/api/achievements/", query).data
    assert sorted(r["title"] for r in listed["results"]) == ["论文一", "论文二"]

    table = load_workbook(io.BytesIO(a.get("/api/achievements/export/", query).content))["成果清单"]
    assert [row[2] for row in table.iter_rows(min_row=2, values_only=True)] == ["论文一", "论文二"]

    r = a.get("/api/achievements/export/", {**query, "files": "1"})
    assert r.status_code == 200 and r["Content-Disposition"].startswith("attachment")
    archive = zipfile.ZipFile(io.BytesIO(b"".join(r.streaming_content)))
    assert all(entry.compress_type == zipfile.ZIP_STORED for entry in archive.infolist())
    rows = list(load_workbook(io.BytesIO(archive.read("成果清单.xlsx")))["成果清单"].iter_rows(min_row=2, values_only=True))
    assert len(rows) == listed["count"]
    for row in rows:  # each row names its full text in the archive
        assert archive.read(row[9]) == with_text[row[2]]
    assert a.get("/api/achievements/export/", {"status": "nope"}).status_code == 400

    register(a, title='=HYPERLINK("http://example.com","点我")')
    title = load_workbook(io.BytesIO(a.get("/api/achievements/export/", {"search": "HYPERLINK"}).content))["成果清单"]["C2"]
    assert title.value.startswith("=HYPERLINK") and title.data_type == "s"

    # another group's export: the header row and nothing else, no full texts
    r = api(other_manager).get("/api/achievements/export/", {"files": "1"})
    archive = zipfile.ZipFile(io.BytesIO(b"".join(r.streaming_content)))
    assert archive.namelist() == ["成果清单.xlsx"]
    assert load_workbook(io.BytesIO(archive.read("成果清单.xlsx")))["成果清单"].max_row == 1


def test_export_keeps_the_full_text_link_for_titles_with_non_xml_characters(api, student_a):
    client = api(student_a)
    title = "论文\f甲\ufffe"
    aid = register(client, title=title).data["id"]
    assert client.post(f"/api/achievements/{aid}/fulltext/", {"file": pdf()}).status_code == 200
    response = client.get("/api/achievements/export/", {"files": "1"})
    with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
        sheet = load_workbook(io.BytesIO(archive.read("成果清单.xlsx"))).active
        assert sheet["C2"].value == "论文甲"
        assert archive.read(sheet["J2"].value) == b"%PDF-1.4 paper"
    assert Achievement.objects.get().title == title


def test_zip_limit_sums_only_matching_full_texts_before_packing(api, student_a, settings):
    client = api(student_a)
    payload = b"%PDF-1.4 example"
    settings.ACHIEVEMENT_ZIP_MAX_BYTES = len(payload)
    for title in ("论文甲", "论文乙"):
        aid = register(client, title=title).data["id"]
        assert client.post(f"/api/achievements/{aid}/fulltext/", {"file": pdf(payload)}).status_code == 200

    url = "/api/achievements/export/"
    with patch("achievements.views.tempfile.SpooledTemporaryFile") as spool:
        response = client.get(url, {"files": "1"})
        assert response.status_code == 413 and response.json()["code"] == "too_large_for_zip"
        spool.assert_not_called()
    assert client.get(url).status_code == 200
    # Filtering down to a single paper hits the limit exactly.
    response = client.get(url, {"files": "1", "search": "论文甲"})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
        assert archive.namelist() == ["成果清单.xlsx", "全文/001-论文甲.pdf"]
        assert archive.read("全文/001-论文甲.pdf") == payload


def test_export_closes_upload_spool_if_pdf_disappears_during_packing(api, student_a, settings, tmp_path):
    client = api(student_a)
    aid = register(client).data["id"]
    client.post(f"/api/achievements/{aid}/fulltext/", {"file": pdf()})
    settings.FILE_UPLOAD_TEMP_DIR = str(tmp_path)
    spool = tempfile.SpooledTemporaryFile(dir=tmp_path)
    with (
        patch("achievements.views.tempfile.SpooledTemporaryFile", return_value=spool) as create,
        patch.object(Achievement.objects.get().fulltext.storage, "open", side_effect=FileNotFoundError),
    ):
        response = client.get("/api/achievements/export/", {"files": "1"})
    assert response.status_code == 404
    assert create.call_args.kwargs["dir"] == settings.FILE_UPLOAD_TEMP_DIR
    assert spool.closed


def test_export_names_a_full_text_missing_from_storage(api, student_a):
    a = api(student_a)
    aid = register(a, title="论文一").data["id"]
    a.post(f"/api/achievements/{aid}/fulltext/", {"file": pdf()})
    (Path(settings.MEDIA_ROOT) / Achievement.objects.get().fulltext.name).unlink()
    r = a.get("/api/achievements/export/", {"files": "1"})
    archive = zipfile.ZipFile(io.BytesIO(b"".join(r.streaming_content)))
    assert r.status_code == 200 and archive.namelist() == ["成果清单.xlsx"]
    assert load_workbook(io.BytesIO(archive.read("成果清单.xlsx")))["成果清单"]["J2"].value == "（文件缺失）"
