import pytest
from django.urls import reverse
from rest_framework import status

from apps.stations.models.stations_models import StationBranch, StationBranchService

pytestmark = [pytest.mark.api, pytest.mark.django_db]

OUTSIDERS = ["station_worker", "company_owner", "company_branch_manager"]


class TestStationBranchWritePermissions:

    @pytest.mark.parametrize("role_fixture", OUTSIDERS)
    @pytest.mark.parametrize(
        "method, url_name",
        [
            ("post", "station-branches-assign-services"),
            ("post", "station-branches-add-service"),
            ("post", "station-branches-delete-service"),
            ("post", "station-branches-assign-managers"),
            ("patch", "station-branches-detail"),
            ("put", "station-branches-detail"),
            ("delete", "station-branches-detail"),
        ],
    )
    def test_write_forbidden_role_fail(
        self,
        role_client,
        role_fixture,
        method,
        url_name,
        branch,
        branch_petrol_service,
    ):
        client = role_client(role_fixture)

        response = getattr(client, method)(
            reverse(url_name, kwargs={"pk": branch.id}),
            {"services": [], "managers": [], "name": "Changed"},
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert StationBranch.objects.get(pk=branch.pk).name == branch.name
        assert StationBranchService.objects.filter(station_branch=branch).exists()

    def test_add_service_as_own_branch_manager_success(
        self, role_client, branch_manager, branch, other_service
    ):
        response = role_client("branch_manager").post(
            reverse("station-branches-add-service", kwargs={"pk": branch.id}),
            {"services": [other_service.id]},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
