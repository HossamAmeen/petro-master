import pytest
from django.urls import reverse
from rest_framework import status

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestDriverListBranchWithoutDistrict:

    def test_list_branch_without_district_success(self, role_client, company_driver):
        branch = company_driver.branch
        branch.district = None
        branch.save()

        response = role_client("company_owner").get(reverse("drivers-list"))

        assert response.status_code == status.HTTP_200_OK, response.data
        row = response.data["results"][0]["branch"]
        assert row["district"] is None
        assert row["city"] is None
