import pytest
from rest_framework import status

from apps.users.models import CompanyBranchManager, CompanyUser, User
from apps.users.tests.helpers import company_branch_managers_list_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestCompanyBranchManagerCreate:

    def test_create_without_authentication_fail(
        self, api_client, company_branch_manager_payload_factory
    ):
        response = api_client.post(
            company_branch_managers_list_url(),
            company_branch_manager_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_create_as_station_owner_fail(
        self,
        auth_client,
        station_owner,
        station,
        company_branch_manager_payload_factory,
    ):
        before = CompanyUser.objects.count()

        response = auth_client(station_owner, station_id=station.id).post(
            company_branch_managers_list_url(),
            company_branch_manager_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert CompanyUser.objects.count() == before

    def test_create_as_dashboard_success(
        self, auth_client, admin_user, company, company_branch_manager_payload_factory
    ):
        payload = company_branch_manager_payload_factory()
        payload.pop("company_branches")

        response = auth_client(admin_user).post(
            company_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = CompanyUser.objects.get(phone_number=payload["phone_number"])
        assert created.company_id == company.id
        assert created.check_password("password123")
        assert created.role == User.UserRoles.CompanyBranchManager

    def test_create_as_company_owner_success(
        self,
        auth_client,
        company_owner,
        company,
        company_branch_manager_payload_factory,
    ):
        payload = company_branch_manager_payload_factory()
        payload.pop("company_branches")

        response = auth_client(company_owner, company_id=company.id).post(
            company_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = CompanyUser.objects.get(phone_number=payload["phone_number"])
        assert created.company_id == company.id
        assert created.role == User.UserRoles.CompanyBranchManager

    def test_create_dashboard_without_company_id_fail(
        self, auth_client, admin_user, company_branch_manager_payload_factory
    ):
        payload = company_branch_manager_payload_factory()
        payload.pop("company_id")
        payload.pop("company_branches")
        before = CompanyUser.objects.count()

        response = auth_client(admin_user).post(
            company_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert CompanyUser.objects.count() == before

    def test_create_as_company_owner_without_company_id_success(
        self,
        auth_client,
        company_owner,
        company,
        company_branch,
        company_branch_manager_payload_factory,
    ):
        """The mobile app sends neither company_id nor role."""
        payload = company_branch_manager_payload_factory()
        payload.pop("company_id")
        payload["company_branches"] = [company_branch.id]

        response = auth_client(company_owner, company_id=company.id).post(
            company_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["company_id"] == company.id
        assert response.data["role"] == User.UserRoles.CompanyBranchManager
        assert CompanyBranchManager.objects.filter(
            user_id=response.data["id"], company_branch=company_branch
        ).exists()

    def test_create_ignores_role_and_other_company_success(
        self,
        auth_client,
        company_owner,
        company,
        other_company,
        company_branch_manager_payload_factory,
    ):
        payload = company_branch_manager_payload_factory()
        payload.pop("company_branches")
        payload.update(role=User.UserRoles.Admin, company_id=other_company.id)

        response = auth_client(company_owner, company_id=company.id).post(
            company_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = CompanyUser.objects.get(id=response.data["id"])
        assert created.role == User.UserRoles.CompanyBranchManager
        assert created.company_id == company.id

    def test_create_with_other_company_branch_fail(
        self,
        auth_client,
        company_owner,
        company,
        other_company_branch,
        company_branch_manager_payload_factory,
    ):
        payload = company_branch_manager_payload_factory()
        payload["company_branches"] = [other_company_branch.id]
        before = CompanyUser.objects.count()

        response = auth_client(company_owner, company_id=company.id).post(
            company_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert CompanyUser.objects.count() == before

    def test_create_as_branch_manager_fail(
        self,
        auth_client,
        company_branch_manager,
        company,
        company_branch_manager_payload_factory,
    ):
        before = CompanyUser.objects.count()

        response = auth_client(company_branch_manager, company_id=company.id).post(
            company_branch_managers_list_url(),
            company_branch_manager_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert CompanyUser.objects.count() == before
