from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.db import connection, transaction

from knowledge.models import Doc
from procurement.models import Fund
from projects.models import Project, ProjectLog


def overlap(model, first, second):
    """Commit the first request once the second reaches its row lock (or, previously, its write)."""
    writing = Event()

    def edit():
        def observe(execute, sql, params, many, context):
            if f'"{model._meta.db_table}"' in sql and "UPDATE" in sql:
                writing.set()
            return execute(sql, params, many, context)

        try:
            with connection.execute_wrapper(observe):
                return second()
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            response = first()
            pending = pool.submit(edit)
            assert writing.wait(10)
        return response, pending.result(timeout=10)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("model", [Doc, ProjectLog])
def test_edit_does_not_recreate_deleted_record(api, student_a, manager, project, model):
    if model is Doc:
        row = Doc.objects.create(group=student_a.group, author=student_a, title="手册", category="manual")
        url, body = f"/api/docs/{row.pk}/", {"title": "新版手册"}
    else:
        row = ProjectLog.objects.create(project=project, author=student_a, date="2026-12-01", content="进展")
        url, body = f"/api/project-logs/{row.pk}/", {"content": "补充进展"}
    deleted, edited = overlap(model, lambda: api(manager).delete(url), lambda: api(student_a).patch(url, body, format="json"))
    assert deleted.status_code == 204 and edited.status_code == 404
    assert not model.objects.filter(pk=row.pk).exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("model", [Project, Fund])
def test_partial_edit_preserves_concurrent_status_change(api, manager, project, model):
    if model is Project:
        row, url = project, f"/api/projects/{project.pk}/"
        status, edit = {"status": "closed"}, {"stage": "验收"}
    else:
        row = Fund.objects.create(group=manager.group, name="实验经费", code="F-01")
        url = f"/api/funds/{row.pk}/"
        status, edit = {"active": False}, {"notes": "已结题"}

    a, b = api(manager), api(manager)
    closed, edited = overlap(model, lambda: a.patch(url, status, format="json"), lambda: b.patch(url, edit, format="json"))
    assert closed.status_code == edited.status_code == 200
    row.refresh_from_db()
    for key, value in (status | edit).items():
        assert getattr(row, key) == edited.data[key] == value
