import pytest
from rest_framework import status

from apps.users.models import StationBranchManager
from apps.users.tests.helpers import station_branch_managers_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]

NEW_PASSWORD = {"password": "taken-over-1", "confirm_password": "taken-over-1"}


class TestStationBranchManagerUpdate:

    @pytest.mark.parametrize("role_fixture", ["branch_manager", "station_worker"])
    @pytest.mark.parametrize(
        "target", ["branch_manager", "other_station_branch_manager"]
    )
    def test_update_as_branch_manager_or_worker_fail(
        self, role_fixture, target, request, role_client
    ):
        client = role_client(role_fixture)
        manager = request.getfixturevalue(target)

        response = client.patch(
            station_branch_managers_detail_url(manager.id), NEW_PASSWORD, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        manager.refresh_from_db()
        assert not manager.check_password("taken-over-1")

    def test_update_as_station_owner_keeps_station_success(
        self, role_client, branch_manager, station, other_station
    ):
        response = role_client("station_owner").patch(
            station_branch_managers_detail_url(branch_manager.id),
            {"name": "Renamed", "station_id": other_station.id},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        branch_manager.refresh_from_db()
        assert branch_manager.name == "Renamed"
        # A manager stays in the station it was created in.
        assert branch_manager.station_id == station.id

    def test_update_as_station_owner_with_other_station_branch_fail(
        self, role_client, branch_manager, branch, other_station_branch
    ):
        response = role_client("station_owner").patch(
            station_branch_managers_detail_url(branch_manager.id),
            {"station_branches": [other_station_branch.id]},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(
            StationBranchManager.objects.filter(user=branch_manager).values_list(
                "station_branch_id", flat=True
            )
        ) == [branch.id]
