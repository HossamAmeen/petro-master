import pytest
from rest_framework import status

from apps.companies.models.operation_model import CarOperation
from apps.stations.tests.helpers import other_v2_url, worker_client

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationOtherOperationV2Delete:
    def test_delete_without_authentication_fail(self, api_client, other_operation):
        response = api_client.delete(other_v2_url(other_operation.id))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert CarOperation.objects.filter(id=other_operation.id).exists()

    def test_delete_pending_unblocks_car_success(
        self, auth_client, station_worker, station, other_operation, car
    ):
        car.is_blocked_balance_update = True
        car.save(update_fields=["is_blocked_balance_update"])

        response = worker_client(auth_client, station_worker, station).delete(
            other_v2_url(other_operation.id)
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not CarOperation.objects.filter(id=other_operation.id).exists()
        car.refresh_from_db()
        assert car.is_blocked_balance_update is False

    def test_delete_wrong_worker_fail(
        self, auth_client, second_station_worker, station, other_operation
    ):
        response = auth_client(second_station_worker, station_id=station.id).delete(
            other_v2_url(other_operation.id)
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "not_found"
        assert CarOperation.objects.filter(id=other_operation.id).exists()
