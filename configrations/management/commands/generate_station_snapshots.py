import time

from django.core.management.base import BaseCommand, CommandError

from apps.stations.models.stations_models import Station
from configrations.station_snapshots import take_station_snapshot


class Command(BaseCommand):
    help = (
        "Store a balance snapshot of every station, a few stations at a time "
        "with a pause between batches to keep the load on the database low."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--batch-size",
            type=int,
            default=3,
            help="How many stations to snapshot before pausing (default 3).",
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

        # Only the ids are read up front: each batch loads its stations when it
        # runs, so a balance that changes during the pauses is not stale.
        station_ids = list(Station.objects.order_by("id").values_list("id", flat=True))
        stored = 0
        for start in range(0, len(station_ids), batch_size):
            if start:
                time.sleep(pause)
            batch = Station.objects.filter(
                id__in=station_ids[start : start + batch_size]
            ).order_by("id")
            for station in batch:
                snapshot = take_station_snapshot(station)
                stored += 1
                self.stdout.write(f"{station.name}: difference {snapshot.difference}")

        self.stdout.write(self.style.SUCCESS(f"Stored {stored} station snapshots."))
