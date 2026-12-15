"""Two requests moving the same balance, or finishing the same record, at once."""

from decimal import Decimal

import pytest
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.accounting.tests.api.v1.company_transaction.helpers import (
    company_transaction_detail_url,
)
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.tests.api.v1.car.helpers import (
    update_balance_url as car_balance_url,
)
from apps.companies.tests.api.v1.cash_request.helpers import (
    cash_request_detail_url,
    cash_request_list_url,
)
from apps.companies.tests.helpers import set_balance
from apps.notifications.models import Notification
from apps.users.models import User, Worker

from .harness import race

pytestmark = [pytest.mark.race, pytest.mark.django_db(transaction=True)]

AFTER_THE_MONEY_MOVED = (Notification.objects, "create")


def stored(instance):
    return type(instance).objects.values_list("balance", flat=True).get(pk=instance.pk)


def statuses(result):
    return sorted([result.first.status_code, result.second.status_code])


class TestCashRequests:
    @pytest.fixture(autouse=True)
    def setup(
        self, auth_client, company, company_branch, company_owner, branch, station_owner
    ):
        # approvals notify the station owner and the company owner
        self.auth_client = auth_client
        self.company = company
        self.company_branch = company_branch
        self.owner_client = lambda: auth_client(company_owner, company_id=company.id)
        self.branch = branch

    def worker_client(self, admin_user, station, name):
        worker = Worker.objects.create(
            name=name,
            phone_number=f"0170000{len(name):04d}",
            email=f"{name}@example.com",
            password="password123",
            role=User.UserRoles.StationWorker,
            station_branch=self.branch,
            created_by=admin_user,
        )
        return self.auth_client(worker, station_id=station.id)

    def test_two_requests_cannot_both_spend_the_same_money_success(
        self, driver_factory
    ):
        set_balance(self.company, "150.00")
        clients = [self.owner_client(), self.owner_client()]
        drivers = [driver_factory(), driver_factory()]

        def raise_request(client, driver):
            return lambda: client.post(
                cash_request_list_url(),
                {"driver": driver.id, "amount": "100.00"},
                format="json",
            )

        result = race(
            raise_request(clients[0], drivers[0]),
            raise_request(clients[1], drivers[1]),
            AFTER_THE_MONEY_MOVED,
        )

        assert result.second_waited, "the second request did not wait"
        assert statuses(result) == [
            status.HTTP_201_CREATED,
            status.HTTP_400_BAD_REQUEST,
        ]
        assert CompanyCashRequest.objects.count() == 1
        assert stored(self.company) == Decimal("50.00")

    def test_one_driver_cannot_get_two_open_requests_success(self, company_driver):
        set_balance(self.company, "1000.00")
        clients = [self.owner_client(), self.owner_client()]

        def raise_request(client):
            return lambda: client.post(
                cash_request_list_url(),
                {"driver": company_driver.id, "amount": "100.00"},
                format="json",
            )

        result = race(
            raise_request(clients[0]), raise_request(clients[1]), AFTER_THE_MONEY_MOVED
        )

        assert result.second_waited
        assert statuses(result) == [
            status.HTTP_201_CREATED,
            status.HTTP_400_BAD_REQUEST,
        ]
        assert CompanyCashRequest.objects.count() == 1
        assert stored(self.company) == Decimal("900.00")

    def test_approving_twice_pays_the_station_once_success(
        self, admin_user, station, company_driver, cash_request_factory
    ):
        set_balance(self.branch, "500.00")
        cash_request = cash_request_factory(
            company=self.company,
            driver=company_driver,
            amount=Decimal("100.00"),
            company_cost=Decimal("100.00"),
        )
        clients = [
            self.worker_client(admin_user, station, "first-worker"),
            self.worker_client(admin_user, station, "second-worker"),
        ]

        def approve(client):
            return lambda: client.patch(
                cash_request_detail_url(cash_request.id),
                {"otp": cash_request.otp},
                format="json",
            )

        result = race(approve(clients[0]), approve(clients[1]), AFTER_THE_MONEY_MOVED)

        assert result.second_waited, "the second approval did not wait"
        assert result.first.status_code == status.HTTP_200_OK, result.first.data
        assert result.second.status_code == status.HTTP_400_BAD_REQUEST
        assert StationKhaznaTransaction.objects.count() == 1
        assert CompanyKhaznaTransaction.objects.count() == 1
        assert stored(self.branch) == Decimal("400.00")

    def test_rejecting_while_it_is_approved_refunds_nothing_success(
        self, admin_user, station, company_owner, company_driver, cash_request_factory
    ):
        set_balance(self.branch, "500.00")
        # the request already took its cost off the company
        set_balance(self.company, "0.00")
        cash_request = cash_request_factory(
            company=self.company,
            driver=company_driver,
            amount=Decimal("100.00"),
            company_cost=Decimal("100.00"),
            created_by=company_owner,
        )
        worker = self.worker_client(admin_user, station, "approving-worker")
        owner = self.owner_client()

        result = race(
            lambda: worker.patch(
                cash_request_detail_url(cash_request.id),
                {"otp": cash_request.otp},
                format="json",
            ),
            lambda: owner.delete(cash_request_detail_url(cash_request.id)),
            AFTER_THE_MONEY_MOVED,
        )

        assert result.second_waited, "the rejection did not wait"
        assert result.first.status_code == status.HTTP_200_OK, result.first.data
        assert result.second.status_code == status.HTTP_400_BAD_REQUEST
        cash_request.refresh_from_db()
        assert cash_request.status == CompanyCashRequest.Status.APPROVED
        # paid out to the driver, so nothing goes back to the company
        assert stored(self.company) == Decimal("0.00")


class TestApprovingAPendingTransactionTwice:
    def test_balance_moves_once_success(
        self,
        auth_client,
        admin_user,
        company,
        company_branch,
        company_branch_manager,
        company_transaction_factory,
    ):
        # the branch manager is who an approval notifies
        set_balance(company_branch, "100.00")
        pending = company_transaction_factory(
            status=CompanyKhaznaTransaction.TransactionStatus.PENDING,
            amount=Decimal("40.00"),
            is_incoming=False,
        )
        payload = {
            "company": company.id,
            "company_branch": company_branch.id,
            "status": "approved",
        }
        clients = [auth_client(admin_user), auth_client(admin_user)]

        def approve(client):
            return lambda: client.patch(
                company_transaction_detail_url(pending.id), payload, format="json"
            )

        result = race(approve(clients[0]), approve(clients[1]), AFTER_THE_MONEY_MOVED)

        assert result.second_waited, "the second approval did not wait"
        assert result.first.status_code == status.HTTP_200_OK, result.first.data
        assert result.second.status_code == status.HTTP_400_BAD_REQUEST
        assert stored(company_branch) == Decimal("140.00")
        pending.refresh_from_db()
        assert pending.balance_after == Decimal("140.00")


class TestTransfers:
    """Topping up from a parent balance that only covers one of two requests."""

    def test_car_top_up_cannot_overdraw_the_company_success(
        self, auth_client, company, company_owner, company_car
    ):
        set_balance(company, "100.00")
        clients = [
            auth_client(company_owner, company_id=company.id),
            auth_client(company_owner, company_id=company.id),
        ]

        def top_up(client):
            return lambda: client.post(
                car_balance_url(company_car.id),
                {"type": "add", "amount": "60.00"},
                format="json",
            )

        result = race(top_up(clients[0]), top_up(clients[1]), AFTER_THE_MONEY_MOVED)

        assert result.second_waited, "the second top-up did not wait"
        assert statuses(result) == [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST]
        assert stored(company) == Decimal("40.00")
        assert stored(company_car) == Decimal("60.00")
        assert CompanyKhaznaTransaction.objects.get().balance_after == Decimal("60.00")

    def test_branch_top_ups_both_land_success(
        self, auth_client, company, company_owner, company_branch
    ):
        from apps.companies.tests.api.v1.company_branch.test_update_balance import (
            update_balance_url,
        )

        set_balance(company, "100.00")
        clients = [
            auth_client(company_owner, company_id=company.id),
            auth_client(company_owner, company_id=company.id),
        ]

        def top_up(client):
            return lambda: client.post(
                update_balance_url(company_branch.id),
                {"type": "add", "amount": "30.00"},
                format="json",
            )

        result = race(top_up(clients[0]), top_up(clients[1]), AFTER_THE_MONEY_MOVED)

        assert result.second_waited, "the second top-up did not wait"
        assert statuses(result) == [status.HTTP_200_OK, status.HTTP_200_OK]
        # neither move was lost
        assert stored(company) == Decimal("40.00")
        assert stored(company_branch) == Decimal("60.00")
        assert sorted(
            CompanyKhaznaTransaction.objects.values_list("balance_after", flat=True)
        ) == [Decimal("30.00"), Decimal("60.00")]

    def test_station_branch_top_up_cannot_overdraw_the_station_success(
        self, auth_client, station, station_owner, branch
    ):
        from apps.stations.tests.api.v1.station_branch.test_crud import (
            update_balance_url,
        )

        set_balance(station, "100.00")
        set_balance(branch, "0.00")
        clients = [
            auth_client(station_owner, station_id=station.id),
            auth_client(station_owner, station_id=station.id),
        ]

        def top_up(client):
            return lambda: client.post(
                update_balance_url(branch.id),
                {"type": "add", "amount": "60.00"},
                format="json",
            )

        result = race(top_up(clients[0]), top_up(clients[1]), AFTER_THE_MONEY_MOVED)

        assert result.second_waited, "the second top-up did not wait"
        assert statuses(result) == [status.HTTP_200_OK, status.HTTP_400_BAD_REQUEST]
        assert stored(station) == Decimal("40.00")
        assert stored(branch) == Decimal("60.00")
        assert StationKhaznaTransaction.objects.get().balance_after == Decimal("60.00")
