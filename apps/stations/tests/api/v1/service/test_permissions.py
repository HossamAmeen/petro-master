import pytest
from django.urls import reverse
from rest_framework import status

from apps.stations.models.service_models import Service

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestServiceCatalogueWritePermissions:

    @pytest.mark.parametrize(
        "role_fixture",
        [
            "station_owner",
            "branch_manager",
            "station_worker",
            "company_owner",
            "company_branch_manager",
        ],
    )
    @pytest.mark.parametrize("method", ["post", "patch", "delete"])
    def test_write_forbidden_role_fail(
        self, role_client, role_fixture, method, service
    ):
        url = (
            reverse("services-list")
            if method == "post"
            else reverse("services-detail", kwargs={"pk": service.id})
        )
        before = Service.objects.count()

        response = getattr(role_client(role_fixture), method)(
            url, {"name": "Changed"}, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert Service.objects.count() == before
        assert Service.objects.get(pk=service.pk).name == service.name
