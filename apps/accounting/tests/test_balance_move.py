"""
`update_company_balance` and `update_station_balance` are the only place a
khazna transaction moves money, and both the admin and the API v1 serializers
go through them, so the guarantees they make are pinned here rather than once
per caller.
"""

from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.companies.models.company_models import Company, CompanyBranch
from apps.stations.models.stations_models import Station, StationBranch

pytestmark = pytest.mark.django_db


def set_balance(instance, amount):
    """Put a balance on the row and on the instance, without a full save()."""
    type(instance).objects.filter(pk=instance.pk).update(balance=Decimal(amount))
    instance.refresh_from_db(fields=["balance"])
    return instance


def stored_balance(instance):
    return type(instance).objects.values_list("balance", flat=True).get(pk=instance.pk)


class TestCompanyKhaznaTransactionBalanceMove:
    @pytest.fixture(autouse=True)
    def setup(self, company, company_branch, company_transaction_factory):
        self.company = set_balance(company, "1000.00")
        self.branch = set_balance(company_branch, "500.00")
        self.create_transaction = company_transaction_factory

    def test_incoming_takes_the_amount_off_the_destination_success(self):
        # money into the khazna comes out of the company
        transaction = self.create_transaction(
            amount=Decimal("250.00"), is_incoming=True
        )

        transaction.update_company_balance(self.company)

        assert stored_balance(self.company) == Decimal("750.00")

    def test_outgoing_puts_the_amount_on_the_destination_success(self):
        transaction = self.create_transaction(
            amount=Decimal("250.00"), is_incoming=False
        )

        transaction.update_company_balance(self.company)

        assert stored_balance(self.company) == Decimal("1250.00")

    def test_unset_direction_is_treated_as_outgoing_success(self):
        # is_incoming is nullable, and a null has always counted as "not in"
        transaction = self.create_transaction(amount=Decimal("40.00"), is_incoming=None)

        transaction.update_company_balance(self.company)

        assert stored_balance(self.company) == Decimal("1040.00")

    def test_moves_a_branch_balance_success(self):
        transaction = self.create_transaction(
            amount=Decimal("125.50"), is_incoming=False
        )

        transaction.update_company_balance(self.branch)

        assert stored_balance(self.branch) == Decimal("625.50")
        # the branch was the destination, so the company is left alone
        assert stored_balance(self.company) == Decimal("1000.00")

    def test_counts_from_the_stored_balance_not_the_one_read_earlier_success(self):
        """
        The regression this method exists to prevent: two approvals in flight at
        once both read the old balance, and the second save overwrites the
        first instead of adding to it.
        """
        transaction = self.create_transaction(
            amount=Decimal("100.00"), is_incoming=False
        )
        # whatever this process read, another request has since moved the row
        Company.objects.filter(pk=self.company.pk).update(balance=Decimal("1300.00"))

        transaction.update_company_balance(self.company)

        # 1300 + 100, not the 1000 + 100 this process could see
        assert stored_balance(self.company) == Decimal("1400.00")

    def test_leaves_the_rest_of_the_row_alone_success(self):
        """A full save() would write back every column from a stale snapshot."""
        transaction = self.create_transaction(
            amount=Decimal("10.00"), is_incoming=False
        )
        # an edit made after this process loaded the company
        Company.objects.filter(pk=self.company.pk).update(name="Renamed Elsewhere")

        transaction.update_company_balance(self.company)

        company = Company.objects.get(pk=self.company.pk)
        assert company.name == "Renamed Elsewhere"
        assert company.balance == Decimal("1010.00")

    def test_refreshes_the_instance_it_was_handed_success(self):
        # callers keep reading .balance off the object they passed in
        transaction = self.create_transaction(
            amount=Decimal("75.00"), is_incoming=False
        )

        returned = transaction.update_company_balance(self.company)

        assert self.company.balance == Decimal("1075.00")
        assert returned == Decimal("1075.00")

    def test_two_moves_both_land_success(self):
        """Each approved transaction is its own move; neither cancels the other."""
        first = self.create_transaction(amount=Decimal("200.00"), is_incoming=False)
        second = self.create_transaction(amount=Decimal("300.00"), is_incoming=False)

        first.update_company_balance(self.company)
        second.update_company_balance(self.company)

        assert stored_balance(self.company) == Decimal("1500.00")

    def test_does_not_touch_other_companies_success(self, other_company):
        set_balance(other_company, "90.00")
        transaction = self.create_transaction(
            amount=Decimal("10.00"), is_incoming=False
        )

        transaction.update_company_balance(self.company)

        assert stored_balance(other_company) == Decimal("90.00")


class TestStationKhaznaTransactionBalanceMove:
    @pytest.fixture(autouse=True)
    def setup(self, station, branch, station_transaction_factory):
        self.station = set_balance(station, "800.00")
        self.branch = set_balance(branch, "200.00")
        self.create_transaction = station_transaction_factory

    def test_incoming_takes_the_amount_off_the_station_success(self):
        transaction = self.create_transaction(
            amount=Decimal("300.00"), is_incoming=True
        )

        transaction.update_station_balance(self.station)

        assert stored_balance(self.station) == Decimal("500.00")

    def test_outgoing_puts_the_amount_on_the_branch_success(self):
        transaction = self.create_transaction(
            amount=Decimal("55.25"), is_incoming=False
        )

        transaction.update_station_balance(self.branch)

        assert stored_balance(self.branch) == Decimal("255.25")
        assert stored_balance(self.station) == Decimal("800.00")

    def test_counts_from_the_stored_balance_not_the_one_read_earlier_success(self):
        transaction = self.create_transaction(
            amount=Decimal("100.00"), is_incoming=False
        )
        StationBranch.objects.filter(pk=self.branch.pk).update(
            balance=Decimal("450.00")
        )

        transaction.update_station_balance(self.branch)

        assert stored_balance(self.branch) == Decimal("550.00")

    def test_leaves_the_rest_of_the_row_alone_success(self):
        transaction = self.create_transaction(
            amount=Decimal("10.00"), is_incoming=False
        )
        Station.objects.filter(pk=self.station.pk).update(name="Renamed Elsewhere")

        transaction.update_station_balance(self.station)

        station = Station.objects.get(pk=self.station.pk)
        assert station.name == "Renamed Elsewhere"
        assert station.balance == Decimal("810.00")

    def test_refreshes_the_instance_it_was_handed_success(self):
        transaction = self.create_transaction(
            amount=Decimal("20.00"), is_incoming=False
        )

        returned = transaction.update_station_balance(self.station)

        assert self.station.balance == Decimal("820.00")
        assert returned == Decimal("820.00")


class TestBalanceMoveWritesOneColumn:
    """
    The move has to be a single-column UPDATE whichever model it lands on, so
    the SQL itself is checked rather than only its effect.
    """

    @pytest.mark.parametrize(
        "destination_fixture, model",
        [
            ("company", Company),
            ("company_branch", CompanyBranch),
        ],
    )
    def test_company_transaction_updates_only_balance_success(
        self,
        request,
        company_transaction_factory,
        destination_fixture,
        model,
    ):
        destination = set_balance(request.getfixturevalue(destination_fixture), "10.00")
        transaction = company_transaction_factory(
            amount=Decimal("5.00"), is_incoming=False
        )

        with CaptureQueriesContext(connection) as captured:
            transaction.update_company_balance(destination)

        # the move runs in its own (nested) transaction; its savepoint
        # statements aside: move, refresh, then record the balance
        queries = [
            query["sql"]
            for query in captured.captured_queries
            if not query["sql"].upper().startswith(("SAVEPOINT", "RELEASE"))
        ]
        assert len(queries) == 3
        update = queries[0]
        assert update.lower().startswith("update")
        assert model._meta.db_table in update
        assert "balance" in update
        # the one column the move is allowed to write
        assert "name" not in update.lower()
        recorded = queries[2].lower()
        assert recorded.startswith("update")
        assert "balance_after" in recorded


class TestBalanceAfter:
    """`balance_after` is the moved account's balance once the money landed."""

    def test_company_move_records_the_new_balance_success(
        self, company_branch, company_transaction_factory
    ):
        branch = set_balance(company_branch, "500.00")
        transaction = company_transaction_factory(
            amount=Decimal("125.50"), is_incoming=True
        )

        transaction.update_company_balance(branch)

        transaction.refresh_from_db()
        assert transaction.balance_after == Decimal("374.50")

    def test_station_move_counts_from_the_stored_balance_success(
        self, station, admin_user
    ):
        from apps.accounting.models import StationKhaznaTransaction

        station = set_balance(station, "100.00")
        transaction = StationKhaznaTransaction.objects.create(
            station=station,
            amount=Decimal("40.00"),
            is_incoming=False,
            reference_code="BALAFTER1",
            created_by=admin_user,
        )
        # another request moved the station meanwhile
        Station.objects.filter(pk=station.pk).update(balance=Decimal("300.00"))

        transaction.update_station_balance(station)

        transaction.refresh_from_db()
        assert transaction.balance_after == Decimal("340.00")

    def test_new_transaction_has_no_balance_after_success(
        self, company_transaction_factory
    ):
        transaction = company_transaction_factory(amount=Decimal("10.00"))

        assert transaction.balance_after is None


class TestGenerateTransactionBalanceAfter:
    @pytest.fixture(autouse=True)
    def setup(self, admin_user):
        self.user = admin_user

    def test_company_transaction_reads_the_holder_balance_success(
        self, company, company_branch
    ):
        from apps.accounting.helpers import generate_company_transaction
        from apps.accounting.models import CompanyKhaznaTransaction

        branch = set_balance(company_branch, "250.00")
        # a pending F() expression on the instance must not leak in
        CompanyBranch.objects.filter(pk=branch.pk).update(balance=Decimal("90.00"))

        generate_company_transaction(
            company_id=company.id,
            company_branch_id=branch.id,
            amount=Decimal("10.00"),
            status=CompanyKhaznaTransaction.TransactionStatus.APPROVED,
            description="test",
            created_by_id=self.user.id,
            balance_holder=branch,
        )

        assert CompanyKhaznaTransaction.objects.get().balance_after == Decimal("90.00")

    def test_station_transaction_without_holder_stores_nothing_success(self, station):
        from apps.accounting.helpers import generate_station_transaction
        from apps.accounting.models import StationKhaznaTransaction

        generate_station_transaction(
            station_id=station.id,
            amount=Decimal("10.00"),
            status=StationKhaznaTransaction.TransactionStatus.APPROVED,
            description="test",
            created_by_id=self.user.id,
        )

        assert StationKhaznaTransaction.objects.get().balance_after is None

    def test_station_transaction_reads_the_branch_balance_success(
        self, station, branch
    ):
        from apps.accounting.helpers import generate_station_transaction
        from apps.accounting.models import StationKhaznaTransaction

        branch = set_balance(branch, "-75.00")

        generate_station_transaction(
            station_id=station.id,
            station_branch_id=branch.id,
            amount=Decimal("75.00"),
            status=StationKhaznaTransaction.TransactionStatus.APPROVED,
            description="test",
            created_by_id=self.user.id,
            balance_holder=branch,
        )

        assert StationKhaznaTransaction.objects.get().balance_after == Decimal("-75.00")
