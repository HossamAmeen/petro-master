from decimal import Decimal
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command

from apps.companies.models.operation_model import CarOperation
from apps.companies.tests.helpers import set_balance
from configrations.company_snapshots import take_company_snapshot
from configrations.models import CompanySnapshot

pytestmark = pytest.mark.django_db

# Patched so the tests do not really wait; the pause itself is asserted.
SLEEP = "configrations.management.commands.generate_company_snapshots.time.sleep"


def run_command(**options):
    out = StringIO()
    call_command("generate_company_snapshots", stdout=out, **options)
    return out.getvalue()


def snapshots_stored_at_each_pause(sleep):
    """Record how many snapshots exist each time the command pauses."""
    counts = []
    sleep.side_effect = lambda seconds: counts.append(CompanySnapshot.objects.count())
    return counts


class TestTakeCompanySnapshot:
    @pytest.fixture(autouse=True)
    def setup(self, company, company_branch, car_factory):
        self.company = company
        self.branch = company_branch
        self.car_factory = car_factory

    def test_empty_company_snapshot_is_all_zero_success(self):
        snapshot = take_company_snapshot(self.company)

        assert snapshot.company == self.company
        assert snapshot.branches_count == 1
        assert snapshot.cars_count == 0
        assert snapshot.total_balance == Decimal("0.00")
        assert snapshot.difference == Decimal("0.00")

    def test_snapshot_stores_counts_balances_and_difference_success(
        self, company_transaction_factory, car_operation_factory
    ):
        set_balance(self.company, "100.00")
        set_balance(self.branch, "200.00")
        self.car_factory(balance=Decimal("50.00"))
        company_transaction_factory(amount=Decimal("1000.00"), is_incoming=False)
        car_operation_factory(
            status=CarOperation.OperationStatus.COMPLETED,
            company_cost=Decimal("330.00"),
        )

        snapshot = take_company_snapshot(self.company)

        snapshot.refresh_from_db()
        assert snapshot.branches_count == 1
        # the operation's car plus the funded one
        assert snapshot.cars_count == 2
        assert snapshot.company_balance == Decimal("100.00")
        assert snapshot.branches_balance == Decimal("200.00")
        assert snapshot.cars_balance == Decimal("50.00")
        assert snapshot.total_balance == Decimal("350.00")
        assert snapshot.net_transactions == Decimal("1000.00")
        assert snapshot.total_company_cost == Decimal("330.00")
        # 1000 in - 330 spent - 350 still held
        assert snapshot.difference == Decimal("320.00")

    def test_snapshot_subtracts_cash_requests_success(
        self, company_transaction_factory, cash_request_factory, driver_factory
    ):
        company_transaction_factory(amount=Decimal("1000.00"), is_incoming=False)
        cash_request_factory(
            company=self.company,
            driver=driver_factory(),
            company_cost=Decimal("150.00"),
        )
        set_balance(self.branch, "850.00")

        snapshot = take_company_snapshot(self.company)

        assert snapshot.cash_requests_cost == Decimal("150.00")
        assert snapshot.net_transactions == Decimal("1000.00")
        # 1000 in - 150 cash request - 850 held
        assert snapshot.difference == Decimal("0.00")

    def test_unchanged_difference_gives_zero_next_time_success(
        self, company_transaction_factory
    ):
        company_transaction_factory(amount=Decimal("500.00"), is_incoming=False)
        first = take_company_snapshot(self.company)

        second = take_company_snapshot(self.company)

        assert first.difference == Decimal("500.00")
        assert second.difference == Decimal("0.00")

    def test_difference_is_net_of_every_previous_snapshot_success(
        self, company_transaction_factory
    ):
        company_transaction_factory(amount=Decimal("500.00"), is_incoming=False)
        take_company_snapshot(self.company)
        company_transaction_factory(amount=Decimal("200.00"), is_incoming=False)
        take_company_snapshot(self.company)
        company_transaction_factory(amount=Decimal("50.00"), is_incoming=True)

        third = take_company_snapshot(self.company)

        assert third.difference == Decimal("-50.00")
        # the snapshots add up to the live difference
        assert sum(
            CompanySnapshot.objects.values_list("difference", flat=True)
        ) == Decimal("650.00")

    def test_other_company_snapshots_are_not_subtracted_success(
        self, other_company, company_transaction_factory
    ):
        company_transaction_factory(amount=Decimal("500.00"), is_incoming=False)
        take_company_snapshot(other_company)
        CompanySnapshot.objects.update(difference=Decimal("999.00"))

        snapshot = take_company_snapshot(self.company)

        assert snapshot.difference == Decimal("500.00")


class TestGenerateCompanySnapshotsCommand:
    @pytest.fixture(autouse=True)
    def setup(self, company_factory):
        self.companies = [company_factory() for _ in range(7)]

    def test_every_company_gets_one_snapshot_success(self):
        with patch(SLEEP):
            output = run_command()

        assert sorted(
            CompanySnapshot.objects.values_list("company_id", flat=True)
        ) == sorted(company.id for company in self.companies)
        assert "Stored 7 company snapshots." in output

    def test_waits_two_seconds_after_every_three_companies_success(self):
        with patch(SLEEP) as sleep:
            counts = snapshots_stored_at_each_pause(sleep)
            run_command()

        # 7 companies: batches of 3, 3 and 1, with a pause between each
        assert [call.args for call in sleep.call_args_list] == [(2.0,), (2.0,)]
        assert counts == [3, 6]

    def test_batch_size_and_pause_can_be_changed_success(self):
        with patch(SLEEP) as sleep:
            counts = snapshots_stored_at_each_pause(sleep)
            run_command(batch_size=5, pause=0.5)

        assert [call.args for call in sleep.call_args_list] == [(0.5,)]
        assert counts == [5]
        assert CompanySnapshot.objects.count() == 7

    def test_running_again_keeps_the_previous_snapshots_success(self):
        with patch(SLEEP):
            run_command()
            run_command()

        assert CompanySnapshot.objects.count() == 14

    def test_batch_size_below_one_fail(self):
        with pytest.raises(CommandError, match="--batch-size"):
            run_command(batch_size=0)

        assert not CompanySnapshot.objects.exists()

    def test_negative_pause_fail(self):
        with pytest.raises(CommandError, match="--pause"):
            run_command(pause=-1)

        assert not CompanySnapshot.objects.exists()


class TestGenerateCompanySnapshotsWithoutCompanies:
    def test_no_companies_stores_nothing_and_never_waits_success(self):
        with patch(SLEEP) as sleep:
            output = run_command()

        assert not CompanySnapshot.objects.exists()
        sleep.assert_not_called()
        assert "Stored 0 company snapshots." in output
