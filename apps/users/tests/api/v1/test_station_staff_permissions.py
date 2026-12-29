"""Which station role may read and change the staff of a station."""

import pytest
from rest_framework import status

from apps.stations.models.stations_models import StationBranch
from apps.users.models import StationBranchManager, StationOwner, User, Worker
from apps.users.tests.helpers import (
    station_branch_managers_detail_url,
    station_branch_managers_list_url,
    station_owners_detail_url,
    station_owners_list_url,
    workers_detail_url,
    workers_list_url,
)

pytestmark = [pytest.mark.api, pytest.mark.django_db]

NEW_PASSWORD = {"password": "Hijack!123", "confirm_password": "Hijack!123"}


@pytest.fixture
def other_manager(admin_user, other_station, other_station_branch):
    manager = StationOwner.objects.create(
        name="Other Manager",
        phone_number="01600000077",
        email="other_manager@example.com",
        password="password123",
        role=User.UserRoles.StationBranchManager,
        station=other_station,
    )
    StationBranchManager.objects.create(
        station_branch=other_station_branch, user=manager, created_by=admin_user
    )
    return manager


@pytest.fixture
def unmanaged_branch(admin_user, branch):
    """A branch of the same station that `branch_manager` does not manage."""
    return StationBranch.objects.create(
        name="Unmanaged",
        address="Address",
        lang=31.2,
        lat=30.1,
        district=branch.district,
        station=branch.station,
        created_by=admin_user,
    )


def staff_payload(phone, **extra):
    return {
        "name": "New Staff",
        "phone_number": phone,
        "email": f"{phone}@example.com",
        **NEW_PASSWORD,
        **extra,
    }


def assert_password_kept(user):
    before = user.password
    user.refresh_from_db()
    assert user.password == before


class TestWorkerRole:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, station_worker, station):
        self.client = auth_client(station_worker, station_id=station.id)

    @pytest.mark.parametrize(
        "url", [workers_list_url, station_branch_managers_list_url]
    )
    def test_cannot_list_staff_fail(self, url):
        assert self.client.get(url()).status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.parametrize(
        ("fixture", "url"),
        [
            ("branch_manager", station_branch_managers_detail_url),
            ("station_worker", workers_detail_url),
            ("other_station_worker", workers_detail_url),
            ("station_owner", station_owners_detail_url),
        ],
    )
    def test_cannot_change_or_delete_staff_fail(self, request, fixture, url):
        user = request.getfixturevalue(fixture)

        patched = self.client.patch(url(user.id), NEW_PASSWORD, format="json")
        deleted = self.client.delete(url(user.id))

        assert patched.status_code == status.HTTP_403_FORBIDDEN
        assert deleted.status_code == status.HTTP_403_FORBIDDEN
        assert_password_kept(user)

    def test_cannot_create_staff_fail(self, branch, station):
        phone = "01711111111"
        responses = [
            self.client.post(
                workers_list_url(),
                staff_payload(phone, station_branch=branch.id),
                format="json",
            ),
            self.client.post(
                station_branch_managers_list_url(),
                staff_payload(phone, station_id=station.id),
                format="json",
            ),
            self.client.post(
                station_owners_list_url(),
                staff_payload(phone, station=station.id),
                format="json",
            ),
        ]

        assert {r.status_code for r in responses} == {status.HTTP_403_FORBIDDEN}
        assert not User.objects.filter(phone_number=phone).exists()


class TestBranchManagerRole:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, branch_manager, station):
        self.manager = branch_manager
        self.client = auth_client(branch_manager, station_id=station.id)

    def test_sees_only_managers_of_the_station_success(self, other_manager):
        response = self.client.get(station_branch_managers_list_url())

        assert response.status_code == status.HTTP_200_OK
        assert [row["id"] for row in response.data["results"]] == [self.manager.id]

    def test_cannot_change_managers_or_owners_fail(self, station_owner):
        for user, url in (
            (self.manager, station_branch_managers_detail_url),
            (station_owner, station_owners_detail_url),
        ):
            response = self.client.patch(url(user.id), NEW_PASSWORD, format="json")
            assert response.status_code == status.HTTP_403_FORBIDDEN
            assert_password_kept(user)

    def test_changes_workers_of_managed_branches_only(
        self, station_worker, other_station_worker
    ):
        own = self.client.patch(
            workers_detail_url(station_worker.id), {"name": "Renamed"}, format="json"
        )
        other = self.client.patch(
            workers_detail_url(other_station_worker.id), NEW_PASSWORD, format="json"
        )

        assert own.status_code == status.HTTP_200_OK
        assert other.status_code == status.HTTP_404_NOT_FOUND
        assert_password_kept(other_station_worker)

    def test_adds_workers_to_managed_branches_only(self, branch, unmanaged_branch):
        own, unmanaged = (
            self.client.post(
                workers_list_url(),
                staff_payload(phone, station_branch=target.id),
                format="json",
            )
            for phone, target in (
                ("01722222221", branch),
                ("01722222222", unmanaged_branch),
            )
        )

        assert own.status_code == status.HTTP_201_CREATED, own.data
        assert unmanaged.status_code == status.HTTP_400_BAD_REQUEST
        assert not Worker.objects.filter(phone_number="01722222222").exists()

    def test_moves_workers_to_managed_branches_only(
        self, admin_user, station_worker, branch, unmanaged_branch
    ):
        url = workers_detail_url(station_worker.id)
        payload = {"station_branch": unmanaged_branch.id}

        refused = self.client.patch(url, payload, format="json")
        station_worker.refresh_from_db()
        assert refused.status_code == status.HTTP_400_BAD_REQUEST
        assert station_worker.station_branch_id == branch.id

        StationBranchManager.objects.create(
            station_branch=unmanaged_branch, user=self.manager, created_by=admin_user
        )
        moved = self.client.patch(url, payload, format="json")
        station_worker.refresh_from_db()
        assert moved.status_code == status.HTTP_200_OK
        assert station_worker.station_branch_id == unmanaged_branch.id


class TestStationOwnerRole:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, station_owner, station):
        self.owner = station_owner
        self.client = auth_client(station_owner, station_id=station.id)

    def test_moves_a_worker_inside_the_station_only(
        self, station_worker, unmanaged_branch, other_station_branch
    ):
        url = workers_detail_url(station_worker.id)

        moved = self.client.patch(
            url, {"station_branch": unmanaged_branch.id}, format="json"
        )
        refused = self.client.patch(
            url, {"station_branch": other_station_branch.id}, format="json"
        )

        assert moved.status_code == status.HTTP_200_OK
        assert moved.data["station_branch"]["id"] == unmanaged_branch.id
        assert refused.status_code == status.HTTP_400_BAD_REQUEST
        station_worker.refresh_from_db()
        assert station_worker.station_branch_id == unmanaged_branch.id

    def test_resets_a_manager_password_success(self, branch_manager):
        response = self.client.patch(
            station_branch_managers_detail_url(branch_manager.id),
            NEW_PASSWORD,
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        branch_manager.refresh_from_db()
        assert branch_manager.check_password(NEW_PASSWORD["password"])

    def test_cannot_move_a_manager_to_another_station(
        self, branch_manager, station, other_station, branch, other_station_branch
    ):
        url = station_branch_managers_detail_url(branch_manager.id)

        moved = self.client.patch(url, {"station_id": other_station.id}, format="json")
        assigned = self.client.patch(
            url, {"station_branches": [other_station_branch.id]}, format="json"
        )

        assert moved.status_code == status.HTTP_200_OK
        assert assigned.status_code == status.HTTP_400_BAD_REQUEST
        branch_manager.refresh_from_db()
        assert branch_manager.station_id == station.id
        assert list(
            branch_manager.station_branch_managers.values_list(
                "station_branch_id", flat=True
            )
        ) == [branch.id]

    def test_cannot_raise_their_own_access(self, station, other_station):
        response = self.client.patch(
            station_owners_detail_url(self.owner.id),
            {
                "name": "Renamed",
                "role": User.UserRoles.Admin,
                "is_staff": True,
                "is_superuser": True,
                "station": other_station.id,
            },
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        self.owner.refresh_from_db()
        assert self.owner.name == "Renamed"
        assert self.owner.role == User.UserRoles.StationOwner
        assert not self.owner.is_staff
        assert not self.owner.is_superuser
        assert self.owner.station_id == station.id


def test_admin_assigns_branches_without_sending_the_station_success(
    auth_client, admin_user, branch_manager, branch
):
    response = auth_client(admin_user).patch(
        station_branch_managers_detail_url(branch_manager.id),
        {"station_branches": [branch.id]},
        format="json",
    )

    assert response.status_code == status.HTTP_200_OK, response.data
