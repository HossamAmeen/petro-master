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

    def test_create_as_company_owner_ignores_company_and_role_success(
        self,
        auth_client,
        company_owner,
        company,
        other_company,
        company_branch,
        company_branch_manager_payload_factory,
    ):
        payload = company_branch_manager_payload_factory(
            company_id=other_company.id, role=User.UserRoles.Admin
        )
        payload.pop("email")

        response = auth_client(company_owner, company_id=company.id).post(
            company_branch_managers_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = CompanyUser.objects.get(phone_number=payload["phone_number"])
        assert created.company_id == company.id
        assert created.role == User.UserRoles.CompanyBranchManager
        assert created.email == f"{payload['phone_number']}@petro.com"
        assert list(
            CompanyBranchManager.objects.filter(user=created).values_list(
                "company_branch_id", flat=True
            )
        ) == [company_branch.id]

    def test_create_as_branch_manager_fail(
        self,
        role_client,
        other_company,
        company_branch_manager_payload_factory,
    ):
        client = role_client("company_branch_manager")
        before = CompanyUser.objects.count()

        response = client.post(
            company_branch_managers_list_url(),
            company_branch_manager_payload_factory(company_id=other_company.id),
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert CompanyUser.objects.count() == before

    def test_create_with_other_company_branch_fail(
        self,
        auth_client,
        company_owner,
        company,
        other_company_branch,
        company_branch_manager_payload_factory,
    ):
        payload = company_branch_manager_payload_factory(
            company_branches=[other_company_branch.id]
        )
        before = CompanyUser.objects.count()

        response = auth_client(company_owner, company_id=company.id).post(
            company_branch_managers_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert CompanyUser.objects.count() == before
        assert not other_company_branch.managers.exists()

    @pytest.mark.parametrize("company_id", [None, 999999])
    def test_create_dashboard_without_company_id_fail(
        self,
        company_id,
        auth_client,
        admin_user,
        company_branch_manager_payload_factory,
    ):
        payload = company_branch_manager_payload_factory(company_id=company_id)
        if company_id is None:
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
