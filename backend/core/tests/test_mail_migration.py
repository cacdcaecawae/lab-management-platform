import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings

from core.models import SiteSettings


@pytest.mark.django_db(transaction=True)
def test_mail_migration_round_trip_and_wrong_key(settings):
    previous = [("core", "0006_admin_event")]
    executor = MigrationExecutor(connection)
    current = executor.loader.graph.leaf_nodes()
    password = "密" * 200  # The original maximum, before encryption expands it.
    try:
        old = executor.migrate(previous).apps.get_model("core", "SiteSettings")
        old.objects.create(pk=1, mail_password=password, last_mail_error="535 " + password)
        old.objects.create(pk=2, mail_password="")
        MigrationExecutor(connection).migrate(current)
        row = SiteSettings.load()
        assert row.mail_password == password and password not in row.sealed_mail_password
        assert password not in row.last_mail_error
        assert SiteSettings.objects.get(pk=2).sealed_mail_password == ""
        with override_settings(SECRET_KEY=settings.SECRET_KEY + "-different"):
            with pytest.raises(RuntimeError, match="授权码"):
                MigrationExecutor(connection).migrate(previous)
        # Later migrations (the notice columns) are already undone by then: read only this column.
        assert SiteSettings.objects.values_list("sealed_mail_password", flat=True).get(pk=1) == row.sealed_mail_password
        MigrationExecutor(connection).migrate(previous)
        assert old.objects.get(pk=1).mail_password == password
        assert old.objects.get(pk=2).mail_password == ""
    finally:
        MigrationExecutor(connection).migrate(current)
