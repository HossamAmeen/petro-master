from decimal import Decimal
from functools import partial

import pytest
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.companies.models.company_models import Car
from apps.companies.models.operation_model import CarOperation
from apps.notifications.models import Notification
from apps.stations.balance_check import collect_station_reconciliation
from apps.stations.models.service_models import Service
from apps.stations.tests.helpers import (
    assert_company_notes_name_the_balance,
    fund_balance_source,
    home_url,
    image_file,
    notification_user_ids,
    other_costs,
    other_url,
    set_balance,
    worker_client,
)

pytestmark = [pytest.mark.api, pytest.mark.django_db]


def configure_other_money(company_branch, branch, car, station, **overrides):
    company_branch.other_service_fees = Decimal(overrides.get("company_fees", "10.00"))
    company_branch.save(update_fields=["other_service_fees"])
    branch.other_service_fees = Decimal(overrides.get("station_fees", "5.00"))
    branch.save(update_fields=["other_service_fees"])
    set_balance(branch, overrides.get("branch_balance", "500.00"))
    set_balance(station, overrides.get("station_balance", "200.00"))
    car.balance = Decimal(overrides.get("car_balance", "1000.00"))
    car.is_blocked_balance_update = True
    car.save(update_fields=["balance", "is_blocked_balance_update"])


class TestStationOtherOperationUpdate:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, station_worker, station, company_branch, branch, car):
        self.worker = station_worker
        self.client = worker_client(auth_client, station_worker, station)
        self.configure_money = partial(
            configure_other_money, company_branch, branch, car, station
        )
        self.configure_money()

    def complete_other(self, operation, service, cost="50", client=None):
        return (client or self.client).patch(
            other_url(operation.id),
            {"service": service.id, "cost": cost, "car_image": image_file("car.png")},
            format="multipart",
        )

    def test_complete_ignores_sent_balance_source_success(
        self, other_operation, other_service, branch_other_service
    ):
        response = self.client.patch(
            other_url(other_operation.id),
            {
                "service": other_service.id,
                "cost": "50",
                "car_image": image_file("car.png"),
                "balance_source": Car.BalanceSource.BRANCH,
            },
            format="multipart",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.COMPLETED
        assert other_operation.balance_source == Car.BalanceSource.CAR

    def test_patch_without_authentication_fail(
        self, api_client, other_operation, other_service
    ):
        response = api_client.patch(
            other_url(other_operation.id),
            {"service": other_service.id, "cost": "50"},
            format="multipart",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING
        assert other_operation.service_id is None

    def test_get_not_allowed_fail(self, other_operation):
        response = self.client.get(other_url(other_operation.id))

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_patch_unknown_operation_fail(self, other_service, branch_other_service):
        response = self.complete_other(type("Op", (), {"id": 999_999})(), other_service)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"

    def test_patch_wrong_worker_fail(
        self,
        auth_client,
        second_station_worker,
        station,
        other_operation,
        other_service,
        branch_other_service,
    ):
        response = self.complete_other(
            other_operation,
            other_service,
            client=auth_client(second_station_worker, station_id=station.id),
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

    def test_patch_gas_operation_with_service_fail(
        self, gas_operation, other_service, branch_other_service
    ):
        response = self.complete_other(gas_operation, other_service)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"

    @pytest.mark.parametrize(
        "op_status",
        [
            CarOperation.OperationStatus.COMPLETED,
            CarOperation.OperationStatus.CANCELLED,
        ],
    )
    def test_patch_finished_operation_fail(
        self, op_status, other_operation, other_service, branch_other_service
    ):
        other_operation.status = op_status
        other_operation.save(update_fields=["status"])

        response = self.complete_other(other_operation, other_service)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"

    def test_patch_service_not_on_branch_fail(self, other_operation, other_service):
        response = self.complete_other(other_operation, other_service)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING
        assert other_operation.service_id is None

    def test_patch_without_car_image_fail(
        self, other_operation, other_service, branch_other_service
    ):
        response = self.client.patch(
            other_url(other_operation.id),
            {"service": other_service.id, "cost": "50"},
            format="multipart",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

    def test_patch_cost_zero_fail(
        self, other_operation, other_service, branch_other_service
    ):
        response = self.complete_other(other_operation, other_service, "0")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

    def test_patch_insufficient_car_balance_fail(
        self,
        station,
        other_operation,
        other_service,
        branch_other_service,
        car,
        branch,
        company,
    ):
        self.configure_money(car_balance="50.00")
        # company cost = 50 * 1.10 = 55 > 50

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_enough_balance"
        other_operation.refresh_from_db()
        car.refresh_from_db()
        branch.refresh_from_db()
        station.refresh_from_db()
        company.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING
        assert other_operation.service_id is None
        assert car.balance == Decimal("50.00")
        assert car.is_blocked_balance_update is True
        assert branch.balance == Decimal("500.00")
        assert station.balance == Decimal("200.00")
        assert CompanyKhaznaTransaction.objects.count() == 0
        assert StationKhaznaTransaction.objects.count() == 0
        assert Notification.objects.count() == 0

    def test_complete_deducts_car_balance_and_notifies_right_users_success(
        self,
        station_worker,
        station,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        branch,
        company,
        company_owner,
        company_branch_manager,
        second_branch_company_manager,
        other_company_owner,
        station_owner,
        branch_manager,
        second_station_owner,
        other_station_owner,
        finance_user,
    ):
        expected = other_costs("50", company_branch, branch)

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["message"] == "تم اضافة الخدمه بنجاح"

        other_operation.refresh_from_db()
        car.refresh_from_db()
        branch.refresh_from_db()
        station.refresh_from_db()
        company.refresh_from_db()

        assert other_operation.status == CarOperation.OperationStatus.COMPLETED
        assert other_operation.service_id == other_service.id
        assert other_operation.cost == Decimal("50.00")
        assert other_operation.car_image
        assert car.balance == Decimal("1000.00") - expected["company_cost"]
        assert car.is_blocked_balance_update is False
        assert branch.balance == Decimal("500.00") - expected["station_cost"]
        assert station.balance == Decimal("200.00")
        assert company.balance == Decimal("0.00")

        station_txn = StationKhaznaTransaction.objects.get()
        assert station_txn.station_id == station.id
        assert station_txn.station_branch_id == branch.id
        assert station_txn.amount == expected["station_cost"]
        assert station_txn.is_internal is False
        assert station_txn.description == (
            f"تم اضافة الخدمه بنجاح الي السيارة رقم {car.plate}"
        )
        assert "ABC 1234" in station_txn.description
        assert station_txn.status == StationKhaznaTransaction.TransactionStatus.APPROVED

        company_txn = CompanyKhaznaTransaction.objects.get()
        assert company_txn.company_id == company.id
        assert company_txn.company_branch_id == company_branch.id
        assert company_txn.amount == expected["company_cost"]
        assert company_txn.is_internal is False
        assert other_service.name in company_txn.description

        station_money_users = notification_user_ids(
            Notification.NotificationType.MONEY, f"{expected['station_cost']:.2f}"
        )
        company_money_users = notification_user_ids(
            Notification.NotificationType.MONEY, f"{expected['company_cost']:.2f}"
        )

        assert station_money_users == {
            station_owner.id,
            branch_manager.id,
            second_station_owner.id,
            station_worker.id,
        }
        assert company_money_users == {
            company_owner.id,
            company_branch_manager.id,
            second_branch_company_manager.id,
            station_worker.id,
        }
        assert other_station_owner.id not in station_money_users
        assert other_company_owner.id not in company_money_users
        assert finance_user.id not in station_money_users | company_money_users
        assert (
            Notification.objects.filter(
                user_id=station_worker.id, type=Notification.NotificationType.MONEY
            ).count()
            == 2
        )
        company_note = Notification.objects.filter(
            user_id=company_owner.id, type=Notification.NotificationType.MONEY
        ).get()
        assert other_service.name in company_note.title
        assert "ABC 1234" in company_note.title

    @pytest.mark.parametrize(
        "cost, company_cost, station_cost, profits",
        [
            ("50", "55.00", "47.50", "7.50"),
            ("33.33", "36.66", "31.66", "5.00"),
        ],
    )
    def test_complete_saves_the_charged_costs_success(
        self,
        other_operation,
        other_service,
        branch_other_service,
        car,
        branch,
        cost,
        company_cost,
        station_cost,
        profits,
    ):
        response = self.complete_other(other_operation, other_service, cost)

        assert response.status_code == status.HTTP_200_OK, response.data
        other_operation.refresh_from_db()
        car.refresh_from_db()
        assert other_operation.company_cost == Decimal(company_cost)
        assert other_operation.station_cost == Decimal(station_cost)
        assert other_operation.profits == Decimal(profits)
        assert car.balance == Decimal("1000.00") - Decimal(company_cost)
        assert CompanyKhaznaTransaction.objects.get().amount == Decimal(company_cost)
        branch.refresh_from_db()
        assert branch.balance == Decimal("500.00") - Decimal(station_cost)
        station_txn = StationKhaznaTransaction.objects.get()
        assert station_txn.amount == Decimal(station_cost)
        assert station_txn.balance_after == branch.balance

        home = self.client.get(home_url())
        assert home.data["last_operations"][0]["station_cost"] == station_cost

    def test_complete_keeps_the_station_check_balanced_success(
        self, station, other_operation, other_service, branch_other_service
    ):
        def difference():
            summary = collect_station_reconciliation(station)
            return summary["reconciliation_difference"]

        before = difference()

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert difference() == before

    def test_complete_in_progress_other_operation_success(
        self, other_operation, other_service, branch_other_service
    ):
        other_operation.status = CarOperation.OperationStatus.IN_PROGRESS
        other_operation.save(update_fields=["status"])

        response = self.complete_other(other_operation, other_service, "40")

        assert response.status_code == status.HTTP_200_OK, response.data
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.COMPLETED
        assert other_operation.cost == Decimal("40.00")

    def test_station_owner_cannot_complete_other_operation_fail(
        self,
        auth_client,
        station_owner,
        station,
        other_operation,
        other_service,
        branch_other_service,
    ):
        response = self.complete_other(
            other_operation,
            other_service,
            client=auth_client(station_owner, station_id=station.id),
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"

    def test_post_and_put_not_allowed_fail(self, other_operation):
        client = self.client

        assert (
            client.post(other_url(other_operation.id), {}, format="json").status_code
            == status.HTTP_405_METHOD_NOT_ALLOWED
        )
        assert (
            client.put(other_url(other_operation.id), {}, format="json").status_code
            == status.HTTP_405_METHOD_NOT_ALLOWED
        )

    def test_patch_missing_service_fail(self, other_operation, branch_other_service):
        response = self.client.patch(
            other_url(other_operation.id),
            {"cost": "50", "car_image": image_file("car.png")},
            format="multipart",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

    def test_patch_missing_cost_fail(
        self, other_operation, other_service, branch_other_service
    ):
        response = self.client.patch(
            other_url(other_operation.id),
            {"service": other_service.id, "car_image": image_file("car.png")},
            format="multipart",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

    def test_patch_negative_cost_fail(
        self, other_operation, other_service, branch_other_service
    ):
        response = self.complete_other(other_operation, other_service, "-10")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

    @pytest.mark.parametrize(
        "role_fixture", ["branch_manager", "company_owner", "admin_user"]
    )
    def test_patch_non_assigned_worker_role_fail(
        self,
        role_fixture,
        request,
        auth_client,
        company,
        station,
        other_operation,
        other_service,
        branch_other_service,
    ):
        user = request.getfixturevalue(role_fixture)
        kwargs = {"station_id": station.id}
        if role_fixture == "company_owner":
            kwargs = {"company_id": company.id, "station_id": station.id}

        response = self.complete_other(
            other_operation, other_service, client=auth_client(user, **kwargs)
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"

    def test_complete_when_car_balance_equals_company_cost_success(
        self,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        branch,
    ):
        self.configure_money(car_balance="55.00")
        expected = other_costs("50", company_branch, branch)
        assert expected["company_cost"] == Decimal("55.00")

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        car.refresh_from_db()
        assert car.balance == Decimal("0.00")

    def test_complete_with_zero_other_service_fees_success(
        self,
        station,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        branch,
    ):
        configure_other_money(
            company_branch,
            branch,
            car,
            station,
            company_fees="0.00",
            station_fees="0.00",
        )
        expected = other_costs("50", company_branch, branch)

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        car.refresh_from_db()
        assert expected["company_cost"] == Decimal("50.00")
        assert expected["station_cost"] == Decimal("50.00")
        assert car.balance == Decimal("950.00")
        txn = StationKhaznaTransaction.objects.get()
        assert txn.amount == Decimal("50.00")

    def test_complete_other_type_service_success(
        self, other_operation, branch, admin_user, station_branch_service_factory
    ):
        extra = Service.objects.create(
            name="Oil Filter",
            unit=Service.ServiceUnit.UNIT,
            type=Service.ServiceType.OTHER,
            cost=30,
            created_by=admin_user,
        )
        station_branch_service_factory(branch, extra)

        response = self.complete_other(other_operation, extra, "30")

        assert response.status_code == status.HTTP_200_OK, response.data
        other_operation.refresh_from_db()
        assert other_operation.service_id == extra.id
        assert other_operation.status == CarOperation.OperationStatus.COMPLETED

    @pytest.mark.parametrize(
        "balance_source",
        [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY],
    )
    def test_complete_deducts_from_the_configured_holder_success(
        self,
        balance_source,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        branch,
        company,
    ):
        holder = fund_balance_source(car, company_branch, company, balance_source)
        expected = other_costs("50", company_branch, branch)

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        other_operation.refresh_from_db()
        car.refresh_from_db()
        holder.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.COMPLETED
        assert car.balance == Decimal("0.00")
        assert car.is_blocked_balance_update is False
        assert holder.balance == Decimal("1000.00") - expected["company_cost"]
        # created while the car paid itself, charged to the holder
        assert other_operation.balance_source == balance_source
        assert_company_notes_name_the_balance(balance_source, "وتم الخصم")

    @pytest.mark.parametrize(
        "balance_source",
        [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY],
    )
    def test_complete_leaves_the_other_company_balances_untouched_success(
        self,
        balance_source,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        company,
    ):
        fund_balance_source(
            car, company_branch, company, balance_source, car_balance="400.00"
        )
        untouched = (
            company if balance_source == Car.BalanceSource.BRANCH else company_branch
        )
        set_balance(untouched, "700.00")

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        car.refresh_from_db()
        untouched.refresh_from_db()
        assert car.balance == Decimal("400.00")
        assert untouched.balance == Decimal("700.00")

    @pytest.mark.parametrize(
        "balance_source",
        [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY],
    )
    def test_patch_insufficient_holder_balance_fail(
        self,
        balance_source,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        company,
    ):
        holder = fund_balance_source(
            car, company_branch, company, balance_source, holder_balance="50.00"
        )
        # company cost = 50 * 1.10 = 55 > 50

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_enough_balance"
        other_operation.refresh_from_db()
        holder.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING
        assert holder.balance == Decimal("50.00")
        assert CompanyKhaznaTransaction.objects.count() == 0
        assert StationKhaznaTransaction.objects.count() == 0

    @pytest.mark.parametrize(
        "balance_source",
        [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY],
    )
    def test_patch_ignores_car_balance_when_funded_elsewhere_fail(
        self,
        balance_source,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        company,
    ):
        fund_balance_source(
            car,
            company_branch,
            company,
            balance_source,
            car_balance="5000.00",
            holder_balance="0.00",
        )

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_enough_balance"
        car.refresh_from_db()
        assert car.balance == Decimal("5000.00")
        assert car.is_blocked_balance_update is True

    @pytest.mark.parametrize(
        "balance_source",
        [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY],
    )
    def test_complete_when_holder_balance_equals_company_cost_success(
        self,
        balance_source,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        company,
    ):
        holder = fund_balance_source(
            car, company_branch, company, balance_source, holder_balance="55.00"
        )
        # company cost = 50 * 1.10 = 55

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        holder.refresh_from_db()
        assert holder.balance == Decimal("0.00")
