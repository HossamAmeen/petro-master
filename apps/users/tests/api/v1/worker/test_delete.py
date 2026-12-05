import pytest
from rest_framework import status

from apps.users.models import Worker
from apps.users.tests.helpers import workers_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestWorkerDelete:

    @pytest.mark.parametrize("target", ["station_worker", "other_station_worker"])
    def test_delete_as_worker_fail(self, target, request, role_client):
        client = role_client("station_worker")
        worker = request.getfixturevalue(target)

        response = client.delete(workers_detail_url(worker.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert Worker.objects.filter(pk=worker.id).exists()

    def test_delete_unmanaged_branch_worker_as_branch_manager_fail(
        self, role_client, second_station_worker
    ):
        response = role_client("branch_manager").delete(
            workers_detail_url(second_station_worker.id)
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert Worker.objects.filter(pk=second_station_worker.id).exists()

    def test_delete_managed_branch_worker_as_branch_manager_success(
        self, role_client, station_worker
    ):
        response = role_client("branch_manager").delete(
            workers_detail_url(station_worker.id)
        )

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Worker.objects.filter(pk=station_worker.id).exists()
