import pytest
from rest_framework import status

from apps.users.models import StationOwner
from apps.users.tests.helpers import station_branch_managers_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationBranchManagerDelete:

    @pytest.mark.parametrize("role_fixture", ["branch_manager", "station_worker"])
    @pytest.mark.parametrize(
        "target", ["branch_manager", "other_station_branch_manager"]
    )
    def test_delete_as_branch_manager_or_worker_fail(
        self, role_fixture, target, request, role_client
    ):
        client = role_client(role_fixture)
        manager = request.getfixturevalue(target)

        response = client.delete(station_branch_managers_detail_url(manager.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert StationOwner.objects.filter(pk=manager.id).exists()
