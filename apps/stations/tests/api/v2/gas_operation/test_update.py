from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.companies.models.company_models import Car
from apps.companies.models.operation_model import CarOperation
from apps.stations.tests.helpers import (
    fund_balance_source,
    gas_costs,
    gas_v2_url,
    image_file,
    set_balance,
    worker_client,
)

HOLDER_SOURCES = [Car.BalanceSource.BRANCH, Car.BalanceSource.COMPANY]

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationGasOperationV2Update:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, station_worker, station, branch, car):
        self.client = worker_client(auth_client, station_worker, station)
        set_balance(branch, "500.00")
        car.balance = Decimal("1000.00")
        car.is_blocked_balance_update = True
        car.save(update_fields=["balance", "is_blocked_balance_update"])

    def complete_amount(self, operation, amount="20"):
        return self.client.patch(
            gas_v2_url(operation.id),
            {"amount": amount, "fuel_image": image_file("fuel.png")},
            format="multipart",
        )

    def start(self, operation, **ago):
        operation.start_time = timezone.localtime() - timedelta(**ago)
        operation.car_meter = Decimal("10100")
        operation.save(update_fields=["start_time", "car_meter"])

    def test_patch_without_authentication_fail(self, api_client, gas_operation):
        response = api_client.patch(gas_v2_url(gas_operation.id), {}, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize("ago", [{"seconds": 61}, {"hours": 3}])
    def test_patch_amount_after_sixty_seconds_success(
        self, gas_operation, car, branch, company_branch, service, ago
    ):
        self.start(gas_operation, **ago)
        costs = gas_costs("20", service, company_branch, branch)

        response = self.complete_amount(gas_operation)

        assert response.status_code == status.HTTP_200_OK, response.data
        gas_operation.refresh_from_db()
        car.refresh_from_db()
        branch.refresh_from_db()
        assert gas_operation.status == CarOperation.OperationStatus.COMPLETED
        assert gas_operation.end_time is not None
        assert gas_operation.company_cost == costs["company_cost"]
        assert car.is_blocked_balance_update is False
        assert car.balance == Decimal("1000.00") - costs["company_cost"]
        assert branch.balance == Decimal("500.00") - costs["station_cost"]
        assert CompanyKhaznaTransaction.objects.count() == 1
        assert StationKhaznaTransaction.objects.count() == 1

    def test_patch_amount_without_start_time_fail(self, gas_operation):
        response = self.complete_amount(gas_operation)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        gas_operation.refresh_from_db()
        assert gas_operation.status == CarOperation.OperationStatus.PENDING

    def test_patch_amount_above_available_liters_fail(self, gas_operation, car):
        self.start(gas_operation, hours=3)

        response = self.complete_amount(gas_operation, "51")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        car.refresh_from_db()
        assert car.balance == Decimal("1000.00")
        assert not CompanyKhaznaTransaction.objects.exists()

    @pytest.mark.parametrize("balance_source", HOLDER_SOURCES)
    def test_complete_after_sixty_seconds_charges_the_configured_holder_success(
        self, balance_source, gas_operation, car, company_branch, branch, company
    ):
        holder = fund_balance_source(
            car, company_branch, company, balance_source, car_balance="300.00"
        )
        untouched = company if holder == company_branch else company_branch
        set_balance(untouched, "700.00")
        self.start(gas_operation, hours=3)
        costs = gas_costs("20", gas_operation.service, company_branch, branch)

        response = self.complete_amount(gas_operation)

        assert response.status_code == status.HTTP_200_OK, response.data
        gas_operation.refresh_from_db()
        car.refresh_from_db()
        holder.refresh_from_db()
        untouched.refresh_from_db()
        assert gas_operation.status == CarOperation.OperationStatus.COMPLETED
        assert gas_operation.company_cost == costs["company_cost"]
        assert holder.balance == Decimal("1000.00") - costs["company_cost"]
        assert car.balance == Decimal("300.00")
        assert untouched.balance == Decimal("700.00")
        assert car.is_blocked_balance_update is False
        company_txn = CompanyKhaznaTransaction.objects.get()
        assert company_txn.company_branch_id == company_branch.id
        assert company_txn.amount == costs["company_cost"]
        assert company_txn.balance_after == holder.balance

    @pytest.mark.parametrize("balance_source", HOLDER_SOURCES)
    def test_patch_amount_above_holder_balance_fail(
        self, balance_source, gas_operation, car, company_branch, company
    ):
        holder = fund_balance_source(
            car,
            company_branch,
            company,
            balance_source,
            car_balance="5000.00",
            holder_balance="100.00",
        )
        self.start(gas_operation, hours=3)
        # company liter cost = 10 (no fees), floor(100/10) = 10 liters;
        # the car's own 5000 is ignored

        response = self.complete_amount(gas_operation, "11")

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"
        gas_operation.refresh_from_db()
        car.refresh_from_db()
        holder.refresh_from_db()
        assert gas_operation.status == CarOperation.OperationStatus.PENDING
        assert holder.balance == Decimal("100.00")
        assert car.balance == Decimal("5000.00")
        assert not CompanyKhaznaTransaction.objects.exists()
