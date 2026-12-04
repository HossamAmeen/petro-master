import pytest
from rest_framework import status

from apps.users.models import CompanyBranchManager, User
from apps.users.tests.helpers import company_branch_managers_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestCompanyBranchManagerUpdate:

    def test_update_without_authentication_fail(
        self, api_client, company_branch_manager
    ):
        response = api_client.patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"name": "Hacker"},
            format="json",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_update_as_station_worker_fail(
        self, auth_client, station_worker, station, company_branch_manager
    ):
        response = auth_client(station_worker, station_id=station.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"name": "Nope"},
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_update_name_as_company_owner_success(
        self, auth_client, company_owner, company, company_branch_manager
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"name": "Updated Manager"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        company_branch_manager.refresh_from_db()
        assert company_branch_manager.name == "Updated Manager"
        assert company_branch_manager.company_id == company.id

    def test_update_adds_branch_assignments_success(
        self,
        auth_client,
        company_owner,
        company,
        company_branch_manager,
        second_company_branch,
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"company_branches": [second_company_branch.id]},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assigned = set(
            CompanyBranchManager.objects.filter(
                user=company_branch_manager
            ).values_list("company_branch_id", flat=True)
        )
        assert second_company_branch.id in assigned

    def test_update_password_success(
        self, auth_client, company_owner, company, company_branch_manager
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"password": "manager-pass-1"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        company_branch_manager.refresh_from_db()
        assert company_branch_manager.check_password("manager-pass-1")

    def test_update_as_dashboard_success(
        self, auth_client, admin_user, company, other_company, company_branch_manager
    ):
        response = auth_client(admin_user).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"name": "Dashboard Rename", "company_id": other_company.id},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        company_branch_manager.refresh_from_db()
        assert company_branch_manager.name == "Dashboard Rename"
        # A manager stays in the company it was created in.
        assert company_branch_manager.company_id == company.id

    def test_update_role_is_read_only_success(
        self, auth_client, company_owner, company, company_branch_manager
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"role": User.UserRoles.Admin},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        company_branch_manager.refresh_from_db()
        assert company_branch_manager.role == User.UserRoles.CompanyBranchManager

    def test_update_with_other_company_branch_fail(
        self,
        auth_client,
        company_owner,
        company,
        company_branch_manager,
        other_company_branch,
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"company_branches": [other_company_branch.id]},
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not other_company_branch.managers.exists()

    @pytest.mark.parametrize(
        "target, payload",
        [
            ("company_branch_manager", {"role": User.UserRoles.Admin}),
            ("other_company_branch_manager", {"password": "taken-over-1"}),
            ("other_company_branch_manager", {"name": "Renamed Across Companies"}),
        ],
    )
    def test_update_as_branch_manager_fail(self, target, payload, request, role_client):
        client = role_client("company_branch_manager")
        manager = request.getfixturevalue(target)
        name = manager.name

        response = client.patch(
            company_branch_managers_detail_url(manager.id), payload, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        manager.refresh_from_db()
        assert manager.role == User.UserRoles.CompanyBranchManager
        assert manager.name == name
        assert not manager.check_password("taken-over-1")
