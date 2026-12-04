import pytest
from rest_framework import status

from apps.users.models import StationOwner, User
from apps.users.tests.helpers import station_owners_list_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationOwnerCreate:

    def test_create_without_authentication_fail(
        self, api_client, station_owner_payload_factory
    ):
        response = api_client.post(
            station_owners_list_url(),
            station_owner_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_create_as_company_owner_fail(
        self, auth_client, company_owner, company, station_owner_payload_factory
    ):
        before = StationOwner.objects.count()

        response = auth_client(company_owner, company_id=company.id).post(
            station_owners_list_url(),
            station_owner_payload_factory(),
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert StationOwner.objects.count() == before

    def test_create_as_dashboard_success(
        self, auth_client, admin_user, station, station_owner_payload_factory
    ):
        payload = station_owner_payload_factory()

        response = auth_client(admin_user).post(
            station_owners_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = StationOwner.objects.get(phone_number=payload["phone_number"])
        assert created.name == payload["name"]
        assert created.station_id == station.id
        assert created.role == User.UserRoles.StationOwner

    @pytest.mark.parametrize(
        "role_fixture", ["station_owner", "branch_manager", "station_worker"]
    )
    def test_create_as_station_role_fail(
        self, role_fixture, role_client, station_owner_payload_factory
    ):
        client = role_client(role_fixture)
        before = User.objects.count()

        response = client.post(
            station_owners_list_url(),
            station_owner_payload_factory(
                role=User.UserRoles.Admin, is_superuser=True, is_staff=True
            ),
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert User.objects.count() == before

    @pytest.mark.parametrize("role", [User.UserRoles.Admin, None])
    def test_create_always_makes_plain_station_owner_success(
        self, role, auth_client, admin_user, station_owner_payload_factory
    ):
        payload = station_owner_payload_factory(
            role=role, is_superuser=True, is_staff=True, is_active=False
        )
        if role is None:
            payload.pop("role")

        response = auth_client(admin_user).post(
            station_owners_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = StationOwner.objects.get(phone_number=payload["phone_number"])
        assert created.role == User.UserRoles.StationOwner
        assert (created.is_superuser, created.is_staff) == (False, False)
        assert created.is_active is True
        assert response.data["role"] == User.UserRoles.StationOwner
        assert "password" not in response.data

    def test_create_missing_station_fail(
        self, auth_client, admin_user, station_owner_payload_factory
    ):
        payload = station_owner_payload_factory()
        payload.pop("station")
        before = StationOwner.objects.count()

        response = auth_client(admin_user).post(
            station_owners_list_url(),
            payload,
            format="json",
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert StationOwner.objects.count() == before

    def test_create_hashes_password_and_allows_login_success(
        self,
        api_client,
        auth_client,
        admin_user,
        station,
        station_owner_payload_factory,
    ):
        payload = station_owner_payload_factory()

        response = auth_client(admin_user).post(
            station_owners_list_url(), payload, format="json"
        )

        assert response.status_code == status.HTTP_201_CREATED, response.data
        created = StationOwner.objects.get(phone_number=payload["phone_number"])
        assert created.password != payload["password"]
        assert created.check_password(payload["password"])
