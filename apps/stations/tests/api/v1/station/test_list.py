from decimal import Decimal

import pytest
from rest_framework import status

from apps.stations.models.stations_models import StationBranchService
from apps.stations.tests.helpers import returned_ids, stations_list_url
from apps.users.models import StationBranchManager, StationOwner, User, Worker

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestStationList:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, station):
        self.auth_client = auth_client
        self.station = station
        self.url = stations_list_url()

    def test_list_without_authentication_fail(self, api_client):
        response = api_client.get(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize(
        "role_fixture",
        ["company_owner", "station_owner", "station_worker", "branch_manager"],
    )
    def test_list_forbidden_role_fail(self, role_fixture, request, company):
        user = request.getfixturevalue(role_fixture)
        client_kwargs = {}
        if role_fixture == "company_owner":
            client_kwargs["company_id"] = company.id
        if role_fixture in {"station_owner", "station_worker", "branch_manager"}:
            client_kwargs["station_id"] = self.station.id

        response = self.auth_client(user, **client_kwargs).get(self.url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.parametrize("role_fixture", ["admin_user", "finance_user"])
    def test_list_dashboard_success(self, role_fixture, request, other_station):
        user = request.getfixturevalue(role_fixture)

        response = self.auth_client(user).get(self.url, {"no_paginate": "true"})

        assert response.status_code == status.HTTP_200_OK
        assert {self.station.id, other_station.id}.issubset(returned_ids(response))

    def test_list_includes_annotated_counts_success(
        self,
        admin_user,
        branch,
        station_owner,
        branch_manager,
        station_worker,
        branch_petrol_service,
        other_station,
    ):
        response = self.auth_client(admin_user).get(self.url, {"no_paginate": "true"})

        assert response.status_code == status.HTTP_200_OK
        listed = {item["id"]: item for item in response.data["results"]}
        row = listed[self.station.id]
        assert row["name"] == self.station.name
        assert row["branches_count"] >= 1
        assert row["workers_count"] >= 1
        assert "total_balance" in row
        assert "district" in row
        assert listed[other_station.id]["name"] == other_station.name

    def test_list_totals_not_multiplied_by_joins_success(
        self, admin_user, station_branch_factory, service, other_service
    ):
        self.station.balance = Decimal("100.00")
        self.station.save(update_fields=["balance"])
        # Two branches with equal balances, each with 2 services, 2 workers and
        # 1 manager, plus an empty branch.
        for n in range(2):
            branch = station_branch_factory(balance=Decimal("50.00"))
            for branch_service in (service, other_service):
                StationBranchService.objects.create(
                    service=branch_service,
                    station_branch=branch,
                    created_by=admin_user,
                )
            for w in range(2):
                Worker.objects.create(
                    name=f"Worker {n}{w}",
                    phone_number=f"015550000{n}{w}",
                    email=f"list-worker-{n}{w}@example.com",
                    password="password123",
                    role=User.UserRoles.StationWorker,
                    station_branch=branch,
                    created_by=admin_user,
                )
            manager = StationOwner.objects.create(
                name=f"Manager {n}",
                phone_number=f"0155500010{n}",
                email=f"list-manager-{n}@example.com",
                password="password123",
                role=User.UserRoles.StationBranchManager,
                station=self.station,
                created_by=admin_user,
            )
            StationBranchManager.objects.create(
                station_branch=branch, user=manager, created_by=admin_user
            )
        station_branch_factory(balance=Decimal("25.00"))

        response = self.auth_client(admin_user).get(self.url, {"no_paginate": "true"})

        assert response.status_code == status.HTTP_200_OK
        row = {item["id"]: item for item in response.data["results"]}[self.station.id]
        assert {
            key: row[key]
            for key in (
                "total_balance",
                "branches_count",
                "services_count",
                "managers_count",
                "workers_count",
            )
        } == {
            "total_balance": "225.00",
            "branches_count": 3,
            "services_count": 4,
            "managers_count": 2,
            "workers_count": 4,
        }

    def test_list_station_without_branches_shows_own_balance_success(
        self, admin_user, station_factory
    ):
        station = station_factory(balance=Decimal("75.00"))

        response = self.auth_client(admin_user).get(self.url, {"no_paginate": "true"})

        row = {item["id"]: item for item in response.data["results"]}[station.id]
        assert row["total_balance"] == "75.00"
        assert row["branches_count"] == 0

    def test_list_search_by_name_success(self, admin_user, other_station):
        self.station.name = "UniqueAlphaStation"
        self.station.save(update_fields=["name"])

        response = self.auth_client(admin_user).get(
            self.url, {"search": "UniqueAlphaStation", "no_paginate": "true"}
        )

        assert response.status_code == status.HTTP_200_OK
        ids = returned_ids(response)
        assert self.station.id in ids
        assert other_station.id not in ids

    def test_list_search_by_address_success(self, admin_user, other_station):
        self.station.address = "UniqueStationStreet"
        self.station.save(update_fields=["address"])

        response = self.auth_client(admin_user).get(
            self.url, {"search": "UniqueStationStreet", "no_paginate": "true"}
        )

        assert response.status_code == status.HTTP_200_OK
        ids = returned_ids(response)
        assert self.station.id in ids
        assert other_station.id not in ids

    def test_list_filter_by_name_success(self, admin_user, other_station):
        response = self.auth_client(admin_user).get(
            self.url, {"name": self.station.name, "no_paginate": "true"}
        )

        assert response.status_code == status.HTTP_200_OK
        ids = returned_ids(response)
        assert self.station.id in ids
        assert other_station.id not in ids

    def test_list_filter_by_district_success(
        self, admin_user, geo_data, station_factory
    ):
        from apps.geo.models import City, District

        city = City.objects.create(name="Giza", country=geo_data["country"])
        district = District.objects.create(name="Dokki", city=city)
        other = station_factory(name="Giza Station", district=district)

        response = self.auth_client(admin_user).get(
            self.url, {"district": geo_data["district"].id, "no_paginate": "true"}
        )

        assert response.status_code == status.HTTP_200_OK
        ids = returned_ids(response)
        assert self.station.id in ids
        assert other.id not in ids
