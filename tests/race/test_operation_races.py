"""Two requests spending the same car's money at the same moment."""

from decimal import Decimal

import pytest
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.companies.models.company_models import Car
from apps.companies.models.operation_model import CarOperation
from apps.companies.tests.api.v1.car_operation.helpers import operation_list_url
from apps.companies.tests.helpers import set_balance
from apps.notifications.models import Notification
from apps.stations.tests.helpers import gas_url, image_file, prepare_gas_for_amount

from .harness import race

pytestmark = [pytest.mark.race, pytest.mark.django_db(transaction=True)]

# every money path notifies after it moved the money and before it commits
AFTER_THE_MONEY_MOVED = (Notification.objects, "create")


def stored(instance):
    return type(instance).objects.values_list("balance", flat=True).get(pk=instance.pk)


class TestCompleteTheSameGasOperationTwice:
    """A worker double-taps "finish": the operation must be charged once."""

    def test_second_completion_waits_and_is_refused_success(
        self, auth_client, station_worker, station, branch, car, gas_operation
    ):
        set_balance(branch, "500.00")
        car.balance = Decimal("1000.00")
        car.save(update_fields=["balance"])
        prepare_gas_for_amount(gas_operation)
        first_client = auth_client(station_worker, station_id=station.id)
        second_client = auth_client(station_worker, station_id=station.id)

        def complete(client):
            return lambda: client.patch(
                gas_url(gas_operation.id),
                {"amount": "20", "fuel_image": image_file("fuel.png")},
                format="multipart",
            )

        result = race(
            complete(first_client), complete(second_client), AFTER_THE_MONEY_MOVED
        )

        assert result.second_waited, "the second completion did not wait"
        assert result.first.status_code == status.HTTP_200_OK, result.first.data
        assert result.second.status_code == status.HTTP_400_BAD_REQUEST
        gas_operation.refresh_from_db()
        assert gas_operation.status == CarOperation.OperationStatus.COMPLETED
        # charged once on each side
        assert stored(car) == Decimal("1000.00") - gas_operation.company_cost
        assert stored(branch) == Decimal("500.00") - gas_operation.station_cost
        assert CompanyKhaznaTransaction.objects.count() == 1
        assert StationKhaznaTransaction.objects.count() == 1


class TestTwoOperationsOnOneCar:
    @pytest.fixture(autouse=True)
    def setup(
        self,
        auth_client,
        admin_user,
        company_car,
        branch,
        car_operation_payload_factory,
    ):
        self.car = company_car
        self.branch = branch
        self.build_payload = car_operation_payload_factory
        self.clients = [auth_client(admin_user), auth_client(admin_user)]
        set_balance(branch, "1000.00")

    def create(self, client):
        payload = self.build_payload(status=CarOperation.OperationStatus.COMPLETED)
        return lambda: client.post(operation_list_url(), payload, format="json")

    def test_balance_for_one_operation_pays_for_only_one_success(self):
        # each operation costs the company 100.00 (see car_operation_payload)
        set_balance(self.car, "150.00")

        result = race(
            self.create(self.clients[0]),
            self.create(self.clients[1]),
            AFTER_THE_MONEY_MOVED,
        )

        assert result.second_waited, "the second operation did not wait"
        assert result.first.status_code == status.HTTP_201_CREATED, result.first.data
        # it saw the money the first one spent
        assert result.second.status_code == status.HTTP_400_BAD_REQUEST
        assert CarOperation.objects.count() == 1
        assert stored(self.car) == Decimal("50.00")

    def test_both_charges_land_on_a_shared_branch_balance_success(
        self, company_branch, car_factory
    ):
        """Two cars paid by the same branch: neither charge is lost, and each
        transaction records the balance its own charge left."""
        other_car = car_factory(plate_number="9876")
        for car in (self.car, other_car):
            car.balance_source = Car.BalanceSource.BRANCH
            car.save(update_fields=["balance_source"])
        set_balance(company_branch, "1000.00")
        second_payload = self.build_payload(
            car=other_car.id, status=CarOperation.OperationStatus.COMPLETED
        )

        result = race(
            self.create(self.clients[0]),
            lambda: self.clients[1].post(
                operation_list_url(), second_payload, format="json"
            ),
            AFTER_THE_MONEY_MOVED,
        )

        assert result.first.status_code == status.HTTP_201_CREATED, result.first.data
        assert result.second.status_code == status.HTTP_201_CREATED, result.second.data
        assert stored(company_branch) == Decimal("800.00")
        assert sorted(
            CompanyKhaznaTransaction.objects.values_list("balance_after", flat=True)
        ) == [Decimal("800.00"), Decimal("900.00")]
        # the station side: two charges, two distinct balances after
        assert stored(self.branch) == Decimal("800.00")
        assert sorted(
            StationKhaznaTransaction.objects.values_list("balance_after", flat=True)
        ) == [Decimal("800.00"), Decimal("900.00")]
