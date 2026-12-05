import pytest
from rest_framework import status

from apps.users.models import StationBranchManager, StationOwner, User
from apps.users.tests.helpers import station_branch_managers_list_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationBranchManagerCreate:

    def test_create_without_authentication_fail(
        self, api_client, station_branch_manager_payload_factory
    ):
        response = api_client.post(
            station_branch_managers_list_url(),
            station_branch_manager_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_create_as_company_owner_fail(
        self,
        auth_client,
        company_owner,
        company,
        station_branch_manager_payload_factory,
    ):
        before = StationOwner.objects.filter(
            role=User.UserRoles.StationBranchManager
        ).count()

        response = auth_client(company_owner, company_id=company.id).post(
            station_branch_managers_list_url(),
            station_branch_manager_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert (
            StationOwner.objects.filter(
                role=User.UserRoles.StationBranchManager
            ).count()
            == before
        )

    def test_create_as_dashboard_success(
        self,
        auth_client,
        admin_user,
        station,
        branch,
        station_branch_manager_payload_factory,
    ):
        payload = station_branch_manager_payload_factory()

        response = auth_client(admin_user).post(
            station_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = StationOwner.objects.get(phone_number=payload["phone_number"])
        assert created.role == User.UserRoles.StationBranchManager
        assert created.station_id == station.id
        assert created.check_password("password123")
        assert StationBranchManager.objects.filter(
            user=created, station_branch=branch
        ).exists()

    def test_create_as_station_owner_uses_jwt_station_success(
        self,
        auth_client,
        station_owner,
        station,
        branch,
        station_branch_manager_payload_factory,
    ):
        payload = station_branch_manager_payload_factory()
        payload.pop("station_id")

        response = auth_client(station_owner, station_id=station.id).post(
            station_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = StationOwner.objects.get(phone_number=payload["phone_number"])
        assert created.station_id == station.id

    @pytest.mark.parametrize("role_fixture", ["branch_manager", "station_worker"])
    def test_create_as_branch_manager_or_worker_fail(
        self,
        role_fixture,
        role_client,
        other_station,
        station_branch_manager_payload_factory,
    ):
        client = role_client(role_fixture)
        payload = station_branch_manager_payload_factory(station_id=other_station.id)
        payload.pop("station_branches")

        response = client.post(
            station_branch_managers_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not StationOwner.objects.filter(
            phone_number=payload["phone_number"]
        ).exists()

    def test_create_as_station_owner_ignores_sent_station_success(
        self,
        role_client,
        station,
        other_station,
        station_branch_manager_payload_factory,
    ):
        payload = station_branch_manager_payload_factory(station_id=other_station.id)

        response = role_client("station_owner").post(
            station_branch_managers_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = StationOwner.objects.get(phone_number=payload["phone_number"])
        assert created.station_id == station.id

    def test_create_as_station_owner_with_other_station_branch_fail(
        self,
        role_client,
        other_station_branch,
        station_branch_manager_payload_factory,
    ):
        payload = station_branch_manager_payload_factory(
            station_branches=[other_station_branch.id]
        )
        payload.pop("station_id")

        response = role_client("station_owner").post(
            station_branch_managers_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not StationOwner.objects.filter(
            phone_number=payload["phone_number"]
        ).exists()
        assert not other_station_branch.managers.exists()

    def test_create_dashboard_unknown_station_fail(
        self, auth_client, admin_user, station_branch_manager_payload_factory
    ):
        payload = station_branch_manager_payload_factory(station_id=999999)
        payload.pop("station_branches")

        response = auth_client(admin_user).post(
            station_branch_managers_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not StationOwner.objects.filter(
            phone_number=payload["phone_number"]
        ).exists()

    def test_create_dashboard_without_station_id_fail(
        self, auth_client, admin_user, station_branch_manager_payload_factory
    ):
        payload = station_branch_manager_payload_factory()
        payload.pop("station_id")
        before = StationOwner.objects.filter(
            role=User.UserRoles.StationBranchManager
        ).count()

        response = auth_client(admin_user).post(
            station_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert (
            StationOwner.objects.filter(
                role=User.UserRoles.StationBranchManager
            ).count()
            == before
        )

    def test_create_password_mismatch_fail(
        self, auth_client, admin_user, station_branch_manager_payload_factory
    ):
        payload = station_branch_manager_payload_factory(confirm_password="other-pass")

        response = auth_client(admin_user).post(
            station_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_foreign_station_branches_fail(
        self,
        auth_client,
        admin_user,
        station,
        other_station_branch,
        station_branch_manager_payload_factory,
    ):
        payload = station_branch_manager_payload_factory(
            station_id=station.id,
            station_branches=[other_station_branch.id],
        )

        response = auth_client(admin_user).post(
            station_branch_managers_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
