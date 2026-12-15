from decimal import Decimal
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command

from apps.accounting.models import StationKhaznaTransaction
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.operation_model import CarOperation
from apps.companies.tests.helpers import set_balance
from configrations.models import StationSnapshot
from configrations.station_snapshots import take_station_snapshot

pytestmark = pytest.mark.django_db

# Patched so the tests do not really wait; the pause itself is asserted.
SLEEP = "configrations.management.commands.generate_station_snapshots.time.sleep"

APPROVED = StationKhaznaTransaction.TransactionStatus.APPROVED


def run_command(**options):
    out = StringIO()
    call_command("generate_station_snapshots", stdout=out, **options)
    return out.getvalue()


@pytest.fixture
def station_transaction_factory(admin_user, station, branch):
    counter = {"n": 0}

    def create_transaction(**overrides):
        counter["n"] += 1
        defaults = {
            "station": station,
            "station_branch": branch,
            "amount": Decimal("10.00"),
            "status": APPROVED,
            "is_incoming": False,
            "reference_code": f"STSNAP{counter['n']:05d}",
            "created_by": admin_user,
        }
        defaults.update(overrides)
        return StationKhaznaTransaction.objects.create(**defaults)

    return create_transaction


class TestTakeStationSnapshot:
    @pytest.fixture(autouse=True)
    def setup(self, station, branch, company, station_transaction_factory):
        self.company = company
        self.station = station
        self.branch = branch
        self.transaction = station_transaction_factory

    def test_empty_station_snapshot_is_all_zero_success(self):
        snapshot = take_station_snapshot(self.station)

        assert snapshot.station == self.station
        assert snapshot.branches_count == 1
        assert snapshot.total_balance == Decimal("0.00")
        assert snapshot.difference == Decimal("0.00")

    def test_snapshot_stores_balances_costs_and_difference_success(
        self, car_operation_factory, cash_request_factory
    ):
        set_balance(self.station, "40.00")
        set_balance(self.branch, "-300.00")
        self.transaction(amount=Decimal("1000.00"), is_incoming=False)
        self.transaction(amount=Decimal("100.00"), is_incoming=True)
        car_operation_factory(
            status=CarOperation.OperationStatus.COMPLETED,
            station_cost=Decimal("700.00"),
        )
        cash_request_factory(
            company=self.company,
            status=CompanyCashRequest.Status.APPROVED,
            station_branch=self.branch,
            station=self.station,
            station_cost=Decimal("150.00"),
        )

        snapshot = take_station_snapshot(self.station)

        snapshot.refresh_from_db()
        assert snapshot.branches_count == 1
        assert snapshot.station_balance == Decimal("40.00")
        assert snapshot.branches_balance == Decimal("-300.00")
        assert snapshot.total_balance == Decimal("-260.00")
        assert snapshot.net_transactions == Decimal("900.00")
        assert snapshot.total_station_cost == Decimal("700.00")
        assert snapshot.cash_requests_cost == Decimal("150.00")
        # 900 in - 700 operations - 150 cash requests - (-260) still held
        assert snapshot.difference == Decimal("310.00")

    def test_matching_balances_give_zero_difference_success(
        self, car_operation_factory
    ):
        # the operation took its station cost off the branch, then the
        # station was paid it back
        car_operation_factory(
            status=CarOperation.OperationStatus.COMPLETED,
            station_cost=Decimal("250.00"),
        )
        self.transaction(amount=Decimal("250.00"), is_incoming=False)

        snapshot = take_station_snapshot(self.station)

        assert snapshot.difference == Decimal("0.00")

    def test_ignores_generated_pending_and_internal_rows_success(
        self, car_operation_factory, cash_request_factory
    ):
        # rows written for operations have no direction
        self.transaction(amount=Decimal("100.00"), is_incoming=None)
        self.transaction(
            amount=Decimal("100.00"),
            status=StationKhaznaTransaction.TransactionStatus.PENDING,
        )
        self.transaction(amount=Decimal("100.00"), is_internal=True)
        car_operation_factory(
            status=CarOperation.OperationStatus.PENDING,
            station_cost=Decimal("100.00"),
        )
        cash_request_factory(
            company=self.company,
            status=CompanyCashRequest.Status.IN_PROGRESS,
            station_branch=self.branch,
            station_cost=Decimal("100.00"),
        )

        snapshot = take_station_snapshot(self.station)

        assert snapshot.net_transactions == Decimal("0.00")
        assert snapshot.total_station_cost == Decimal("0.00")
        assert snapshot.cash_requests_cost == Decimal("0.00")
        assert snapshot.difference == Decimal("0.00")

    def test_unchanged_difference_gives_zero_next_time_success(self):
        self.transaction(amount=Decimal("500.00"), is_incoming=False)
        first = take_station_snapshot(self.station)

        second = take_station_snapshot(self.station)

        assert first.difference == Decimal("500.00")
        assert second.difference == Decimal("0.00")

    def test_difference_is_net_of_every_previous_snapshot_success(self):
        self.transaction(amount=Decimal("500.00"), is_incoming=False)
        take_station_snapshot(self.station)
        self.transaction(amount=Decimal("200.00"), is_incoming=False)
        take_station_snapshot(self.station)
        self.transaction(amount=Decimal("50.00"), is_incoming=True)

        third = take_station_snapshot(self.station)

        assert third.difference == Decimal("-50.00")
        assert sum(
            StationSnapshot.objects.values_list("difference", flat=True)
        ) == Decimal("650.00")

    def test_other_station_snapshots_are_not_subtracted_success(self, other_station):
        self.transaction(amount=Decimal("500.00"), is_incoming=False)
        take_station_snapshot(other_station)
        StationSnapshot.objects.update(difference=Decimal("999.00"))

        snapshot = take_station_snapshot(self.station)

        assert snapshot.difference == Decimal("500.00")


class TestGenerateStationSnapshotsCommand:
    @pytest.fixture(autouse=True)
    def setup(self, station_factory):
        self.stations = [station_factory() for _ in range(7)]

    def test_every_station_gets_one_snapshot_success(self):
        with patch(SLEEP):
            output = run_command()

        assert sorted(
            StationSnapshot.objects.values_list("station_id", flat=True)
        ) == sorted(station.id for station in self.stations)
        assert "Stored 7 station snapshots." in output

    def test_waits_two_seconds_after_every_three_stations_success(self):
        with patch(SLEEP) as sleep:
            counts = []
            sleep.side_effect = lambda seconds: counts.append(
                StationSnapshot.objects.count()
            )
            run_command()

        assert [call.args for call in sleep.call_args_list] == [(2.0,), (2.0,)]
        assert counts == [3, 6]

    def test_running_again_keeps_the_previous_snapshots_success(self):
        with patch(SLEEP):
            run_command()
            run_command()

        assert StationSnapshot.objects.count() == 14

    def test_batch_size_below_one_fail(self):
        with pytest.raises(CommandError, match="--batch-size"):
            run_command(batch_size=0)

        assert not StationSnapshot.objects.exists()

    def test_negative_pause_fail(self):
        with pytest.raises(CommandError, match="--pause"):
            run_command(pause=-1)

        assert not StationSnapshot.objects.exists()
