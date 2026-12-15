"""Two snapshots of one company or station taken at the same moment must not
both claim the same reconciliation difference."""

from decimal import Decimal

import pytest

from apps.accounting.models import StationKhaznaTransaction
from configrations import company_snapshots, station_snapshots
from configrations.models import CompanySnapshot, StationSnapshot

from .harness import race

pytestmark = [pytest.mark.race, pytest.mark.django_db(transaction=True)]


def test_company_snapshots_split_the_difference_success(
    company, company_transaction_factory
):
    company_transaction_factory(amount=Decimal("500.00"), is_incoming=False)

    result = race(
        lambda: company_snapshots.take_company_snapshot(company),
        lambda: company_snapshots.take_company_snapshot(company),
        # first has read the live figures, not yet the earlier snapshots
        (company_snapshots, "collect_transactions_vs_operations"),
    )

    assert result.second_waited, "the second snapshot did not wait"
    assert result.first.difference == Decimal("500.00")
    assert result.second.difference == Decimal("0.00")
    assert sum(CompanySnapshot.objects.values_list("difference", flat=True)) == Decimal(
        "500.00"
    )


def test_station_snapshots_split_the_difference_success(station, admin_user):
    StationKhaznaTransaction.objects.create(
        station=station,
        amount=Decimal("500.00"),
        is_incoming=False,
        status=StationKhaznaTransaction.TransactionStatus.APPROVED,
        reference_code="RACESNAP1",
        created_by=admin_user,
    )

    result = race(
        lambda: station_snapshots.take_station_snapshot(station),
        lambda: station_snapshots.take_station_snapshot(station),
        (station_snapshots, "collect_station_reconciliation"),
    )

    assert result.second_waited, "the second snapshot did not wait"
    assert result.first.difference == Decimal("500.00")
    assert result.second.difference == Decimal("0.00")
    assert sum(StationSnapshot.objects.values_list("difference", flat=True)) == Decimal(
        "500.00"
    )
