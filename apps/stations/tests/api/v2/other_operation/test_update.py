from decimal import Decimal

import pytest
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.companies.models.company_models import Car
from apps.companies.models.operation_model import CarOperation
from apps.stations.tests.helpers import (
    fund_balance_source,
    image_file,
    other_costs,
    other_v2_url,
    set_balance,
    worker_client,
)

pytestmark = [pytest.mark.api, pytest.mark.django_db]

HOLDER_SOURCES = [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY]


class TestStationOtherOperationV2Update:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, station_worker, station, company_branch, branch, car):
        self.client = worker_client(auth_client, station_worker, station)
        company_branch.other_service_fees = Decimal("10.00")
        company_branch.save(update_fields=["other_service_fees"])
        branch.other_service_fees = Decimal("5.00")
        branch.save(update_fields=["other_service_fees"])
        set_balance(branch, "500.00")
        car.balance = Decimal("1000.00")
        car.is_blocked_balance_update = True
        car.save(update_fields=["balance", "is_blocked_balance_update"])

    def complete_other(self, operation, service, cost="50", client=None):
        return (client or self.client).patch(
            other_v2_url(operation.id),
            {"service": service.id, "cost": cost, "car_image": image_file("car.png")},
            format="multipart",
        )

    def test_patch_without_authentication_fail(
        self, api_client, other_operation, other_service
    ):
        response = api_client.patch(
            other_v2_url(other_operation.id),
            {"service": other_service.id, "cost": "50"},
            format="multipart",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        other_operation.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING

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

    def test_patch_insufficient_car_balance_fail(
        self, other_operation, other_service, branch_other_service, car
    ):
        car.balance = Decimal("50.00")
        car.save(update_fields=["balance"])
        # company cost = 50 * 1.10 = 55 > 50

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_enough_balance"
        other_operation.refresh_from_db()
        car.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING
        assert car.balance == Decimal("50.00")
        assert not CompanyKhaznaTransaction.objects.exists()

    def test_patch_completes_and_charges_car_success(
        self,
        other_operation,
        other_service,
        branch_other_service,
        car,
        company_branch,
        branch,
    ):
        expected = other_costs("50", company_branch, branch)

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["message"] == "تم اضافة الخدمه بنجاح"
        other_operation.refresh_from_db()
        car.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.COMPLETED
        assert other_operation.service_id == other_service.id
        assert car.balance == Decimal("1000.00") - expected["company_cost"]
        assert car.is_blocked_balance_update is False
        assert StationKhaznaTransaction.objects.get().amount == expected["station_cost"]
        assert CompanyKhaznaTransaction.objects.get().amount == expected["company_cost"]

    @pytest.mark.parametrize("balance_source", HOLDER_SOURCES)
    def test_patch_charges_the_configured_holder_success(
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
        holder = fund_balance_source(
            car, company_branch, company, balance_source, car_balance="400.00"
        )
        untouched = company if holder == company_branch else company_branch
        set_balance(untouched, "700.00")
        expected = other_costs("50", company_branch, branch)

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_200_OK, response.data
        other_operation.refresh_from_db()
        car.refresh_from_db()
        holder.refresh_from_db()
        untouched.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.COMPLETED
        assert holder.balance == Decimal("1000.00") - expected["company_cost"]
        assert car.balance == Decimal("400.00")
        assert untouched.balance == Decimal("700.00")
        assert car.is_blocked_balance_update is False
        company_txn = CompanyKhaznaTransaction.objects.get()
        assert company_txn.company_branch_id == company_branch.id
        assert company_txn.amount == expected["company_cost"]
        assert company_txn.balance_after == holder.balance

    @pytest.mark.parametrize("balance_source", HOLDER_SOURCES)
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
            car,
            company_branch,
            company,
            balance_source,
            car_balance="5000.00",
            holder_balance="50.00",
        )
        # company cost = 50 * 1.10 = 55 > 50; the car's own 5000 is ignored

        response = self.complete_other(other_operation, other_service, "50")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_enough_balance"
        other_operation.refresh_from_db()
        car.refresh_from_db()
        holder.refresh_from_db()
        assert other_operation.status == CarOperation.OperationStatus.PENDING
        assert other_operation.service_id is None
        assert holder.balance == Decimal("50.00")
        assert car.balance == Decimal("5000.00")
        assert car.is_blocked_balance_update is True
        assert not CompanyKhaznaTransaction.objects.exists()
        assert not StationKhaznaTransaction.objects.exists()
