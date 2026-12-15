from django.db import transaction

from apps.shared.locks import lock_rows
from apps.stations.balance_check import collect_station_reconciliation
from apps.stations.models.stations_models import Station
from configrations.company_snapshots import previous_differences
from configrations.models import StationSnapshot


def station_snapshot_figures(station):
    """The station's current balances and the reconciliation difference not
    yet taken by an earlier snapshot, keyed by `StationSnapshot` field name.

    ``difference`` is the live reconciliation difference minus the sum of the
    station's previous snapshots' differences: with a snapshot of 500 already
    stored and a live difference still 500, it is 0. Call it inside a
    transaction holding the station row (``take_station_snapshot`` does).
    """
    summary = collect_station_reconciliation(station)
    balances = summary["balances"]
    already_taken = previous_differences(
        StationSnapshot.objects.filter(station=station)
    )
    return {
        "branches_count": balances["branches_count"],
        "station_balance": balances["station_balance"],
        "branches_balance": balances["branches_balance"],
        "total_balance": balances["total_held_balance"],
        "net_transactions": summary["transactions"]["net"],
        "total_station_cost": summary["operations"]["total_station_cost"],
        "cash_requests_cost": summary["cash_requests"]["total_station_cost"],
        "difference": summary["reconciliation_difference"] - already_taken,
    }


def lock_station(station):
    """Hold the station row until the surrounding transaction ends."""
    lock_rows(Station, station.pk)


@transaction.atomic
def take_station_snapshot(station):
    """Store the station's current balances and new reconciliation difference."""
    lock_station(station)
    return StationSnapshot.objects.create(
        station=station, **station_snapshot_figures(station)
    )
