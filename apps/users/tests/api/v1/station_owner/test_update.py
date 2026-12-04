import pytest
from rest_framework import status

from apps.users.models import User
from apps.users.tests.helpers import station_owners_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationOwnerUpdate:

    def test_update_without_authentication_fail(self, api_client, station_owner):
        response = api_client.patch(
            station_owners_detail_url(station_owner.id),
            {"name": "Hacker"},
            format="json",
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_update_as_company_owner_fail(
        self, auth_client, company_owner, company, station_owner
    ):
        response = auth_client(company_owner, company_id=company.id).patch(
            station_owners_detail_url(station_owner.id),
            {"name": "Nope"},
            format="json",
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        station_owner.refresh_from_db()
        assert station_owner.name != "Nope"

    @pytest.mark.parametrize(
        "role_fixture", ["station_owner", "branch_manager", "station_worker"]
    )
    @pytest.mark.parametrize(
        "payload",
        [
            {"role": User.UserRoles.Admin, "is_superuser": True, "is_staff": True},
            {"password": "taken-over-1"},
        ],
    )
    def test_update_as_station_role_fail(
        self, role_fixture, payload, role_client, station_owner
    ):
        response = role_client(role_fixture).patch(
            station_owners_detail_url(station_owner.id), payload, format="json"
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        station_owner.refresh_from_db()
        assert station_owner.role == User.UserRoles.StationOwner
        assert not station_owner.is_superuser
        assert not station_owner.check_password("taken-over-1")

    def test_update_ignores_role_and_account_flags_success(
        self, auth_client, admin_user, station_owner
    ):
        response = auth_client(admin_user).patch(
            station_owners_detail_url(station_owner.id),
            {
                "name": "Renamed",
                "role": User.UserRoles.Admin,
                "is_superuser": True,
                "is_staff": True,
                "is_active": False,
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        station_owner.refresh_from_db()
        assert station_owner.name == "Renamed"
        assert station_owner.role == User.UserRoles.StationOwner
        assert (station_owner.is_superuser, station_owner.is_staff) == (False, False)
        assert station_owner.is_active is True

    def test_update_name_success(self, auth_client, admin_user, station_owner):
        response = auth_client(admin_user).patch(
            station_owners_detail_url(station_owner.id),
            {"name": "Updated Station Owner"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        station_owner.refresh_from_db()
        assert station_owner.name == "Updated Station Owner"


class TestStationOwnerPasswordUpdate:

    def test_update_password_is_hashed_success(
        self, auth_client, admin_user, station_owner
    ):
        response = auth_client(admin_user).patch(
            station_owners_detail_url(station_owner.id),
            {"password": "New!Pass123"},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        station_owner.refresh_from_db()
        assert station_owner.password != "New!Pass123"
        assert station_owner.check_password("New!Pass123")
