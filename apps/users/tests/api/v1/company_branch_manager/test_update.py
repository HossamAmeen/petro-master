import pytest
from rest_framework import status

from apps.users.models import CompanyBranchManager
from apps.users.tests.helpers import (
    company_branch_managers_detail_url,
    company_branch_managers_list_url,
)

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

    def branch_ids(self, manager):
        return sorted(
            CompanyBranchManager.objects.filter(user=manager).values_list(
                "company_branch_id", flat=True
            )
        )

    def test_update_replaces_branch_assignments_success(
        self,
        auth_client,
        admin_user,
        company_branch_manager,
        company_branch,
        second_company_branch,
    ):
        client = auth_client(admin_user)
        url = company_branch_managers_detail_url(company_branch_manager.id)
        both = sorted([company_branch.id, second_company_branch.id])

        for sent, expected in [
            (both, both),
            (both, both),  # saving again does not repeat a branch
            ([second_company_branch.id], [second_company_branch.id]),
            ([], []),
        ]:
            response = client.patch(url, {"company_branches": sent}, format="json")

            assert response.status_code == status.HTTP_200_OK, response.data
            assert self.branch_ids(company_branch_manager) == expected

    def test_update_without_branches_keeps_them_success(
        self, auth_client, company_owner, company, company_branch_manager
    ):
        before = self.branch_ids(company_branch_manager)

        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"name": "Renamed"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert before
        assert self.branch_ids(company_branch_manager) == before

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
        self, auth_client, admin_user, company, company_branch_manager
    ):
        response = auth_client(admin_user).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"name": "Dashboard Rename"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        company_branch_manager.refresh_from_db()
        assert company_branch_manager.name == "Dashboard Rename"
        assert company_branch_manager.company_id == company.id

    def test_update_cannot_change_role_or_company_success(
        self,
        auth_client,
        company_owner,
        company,
        other_company,
        company_branch_manager,
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            company_branch_managers_detail_url(company_branch_manager.id),
            {"role": "admin", "company_id": other_company.id},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        company_branch_manager.refresh_from_db()
        assert company_branch_manager.role == "company_branch_manager"
        assert company_branch_manager.company_id == company.id

    @pytest.mark.parametrize("method", ["get", "patch", "delete"])
    def test_other_company_manager_as_owner_not_found_fail(
        self, role_client, other_company_branch_manager, method
    ):
        target = other_company_branch_manager
        name, password = target.name, target.password

        response = getattr(role_client("company_owner"), method)(
            company_branch_managers_detail_url(target.id),
            {"name": "Renamed", "password": "stolen-pass-1"},
            format="json",
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND
        target.refresh_from_db()
        assert (target.name, target.password) == (name, password)

    @pytest.mark.parametrize("method", ["get", "patch", "delete"])
    @pytest.mark.parametrize(
        "target_fixture",
        ["company_branch_manager", "other_company_branch_manager"],
    )
    def test_any_manager_as_branch_manager_forbidden_fail(
        self, request, role_client, target_fixture, method
    ):
        target = request.getfixturevalue(target_fixture)
        name, password = target.name, target.password

        response = getattr(role_client("company_branch_manager"), method)(
            company_branch_managers_detail_url(target.id),
            {"name": "Renamed", "password": "stolen-pass-1"},
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        target.refresh_from_db()
        assert (target.name, target.password) == (name, password)

    def test_list_as_branch_manager_forbidden_fail(self, role_client):
        response = role_client("company_branch_manager").get(
            company_branch_managers_list_url()
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
