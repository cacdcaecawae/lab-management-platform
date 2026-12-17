from django.core.management.base import BaseCommand

from core.audit import cutoff
from core.models import AdminEvent


class Command(BaseCommand):
    help = "Delete management events older than 730 days."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, dry_run=False, **options):
        expired = AdminEvent.objects.filter(at__lt=cutoff())
        if dry_run:
            self.stdout.write(f"Expired management events: {expired.count()}")
        else:
            self.stdout.write(f"Deleted management events: {expired.delete()[0]}")
