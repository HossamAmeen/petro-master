import time

from django.core.management.base import BaseCommand, CommandError

from apps.companies.models.company_models import Company
from configrations.company_snapshots import take_company_snapshot


class Command(BaseCommand):
    help = (
        "Store a balance snapshot of every company, a few companies at a time "
        "with a pause between batches to keep the load on the database low."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--batch-size",
            type=int,
            default=3,
            help="How many companies to snapshot before pausing (default 3).",
        )
        parser.add_argument(
            "--pause",
            type=float,
            default=2.0,
            help="Seconds to wait between two batches (default 2).",
        )

    def handle(self, *args, batch_size, pause, **options):
        if batch_size < 1:
            raise CommandError("--batch-size must be at least 1.")
        if pause < 0:
            raise CommandError("--pause cannot be negative.")

        # Only the ids are read up front: each batch loads its companies when it
        # runs, so a balance that changes during the pauses is not stale.
        company_ids = list(Company.objects.order_by("id").values_list("id", flat=True))
        stored = 0
        for start in range(0, len(company_ids), batch_size):
            if start:
                time.sleep(pause)
            batch = Company.objects.filter(
                id__in=company_ids[start : start + batch_size]
            ).order_by("id")
            for company in batch:
                snapshot = take_company_snapshot(company)
                stored += 1
                self.stdout.write(f"{company.name}: difference {snapshot.difference}")

        self.stdout.write(self.style.SUCCESS(f"Stored {stored} company snapshots."))
