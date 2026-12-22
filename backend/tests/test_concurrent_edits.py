from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.db import connection, transaction

from knowledge.models import Doc
from projects.models import ProjectLog


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("model", [Doc, ProjectLog])
def test_edit_does_not_recreate_deleted_record(api, student_a, manager, project, model):
    if model is Doc:
        row = Doc.objects.create(group=student_a.group, author=student_a, title="手册", category="manual")
        url, body = f"/api/docs/{row.pk}/", {"title": "新版手册"}
    else:
        row = ProjectLog.objects.create(project=project, author=student_a, date="2026-12-01", content="进展")
        url, body = f"/api/project-logs/{row.pk}/", {"content": "补充进展"}
    writing = Event()

    def edit():
        def observe(execute, sql, params, many, context):
            # Commit the deletion once the edit reaches its lock (or, previously, its write).
            if f'"{model._meta.db_table}"' in sql and ("FOR UPDATE" in sql or sql.startswith("UPDATE ")):
                writing.set()
            return execute(sql, params, many, context)

        try:
            with connection.execute_wrapper(observe):
                return api(student_a).patch(url, body, format="json")
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            assert api(manager).delete(url).status_code == 204
            pending = pool.submit(edit)
            assert writing.wait(10)
        assert pending.result(timeout=10).status_code == 404
    assert not model.objects.filter(pk=row.pk).exists()
