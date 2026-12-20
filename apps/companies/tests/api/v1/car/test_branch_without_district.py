import pytest
from django.urls import reverse
from rest_framework import status

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestCarListBranchWithoutDistrict:

    def test_list_branch_without_district_success(self, role_client, company_car):
        branch = company_car.branch
        branch.district = None
        branch.save()

        response = role_client("company_owner").get(reverse("cars-list"))

        assert response.status_code == status.HTTP_200_OK, response.data
        row = response.data["results"][0]["branch"]
        assert row["district"] is None
        assert row["city"] is None
