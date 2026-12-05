import pytest
from rest_framework import status

from apps.users.tests.helpers import workers_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]

NEW_PASSWORD = {"password": "taken-over-1", "confirm_password": "taken-over-1"}


class TestWorkerUpdate:

    def test_full_update_not_allowed_fail(
        self, auth_client, admin_user, station_worker
    ):
        response = auth_client(admin_user).put(
            workers_detail_url(station_worker.id),
            {"name": "Replaced Worker"},
            format="json",
        )

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        station_worker.refresh_from_db()
        assert station_worker.name != "Replaced Worker"

    @pytest.mark.parametrize("target", ["station_worker", "other_station_worker"])
    def test_update_as_worker_fail(self, target, request, role_client):
        client = role_client("station_worker")
        worker = request.getfixturevalue(target)

        response = client.patch(
            workers_detail_url(worker.id), NEW_PASSWORD, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        worker.refresh_from_db()
        assert not worker.check_password("taken-over-1")

    def test_update_unmanaged_branch_worker_as_branch_manager_fail(
        self, role_client, second_station_worker
    ):
        response = role_client("branch_manager").patch(
            workers_detail_url(second_station_worker.id), NEW_PASSWORD, format="json"
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        second_station_worker.refresh_from_db()
        assert not second_station_worker.check_password("taken-over-1")

    def test_update_managed_branch_worker_as_branch_manager_success(
        self, role_client, station_worker
    ):
        response = role_client("branch_manager").patch(
            workers_detail_url(station_worker.id), NEW_PASSWORD, format="json"
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        station_worker.refresh_from_db()
        assert station_worker.check_password("taken-over-1")
