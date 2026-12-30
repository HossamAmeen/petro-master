from decimal import Decimal

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def change_url(station_id):
    return reverse("admin:stations_station_change", args=[station_id])


class TestStationBalanceDetails:
    @pytest.fixture(autouse=True)
    def setup(self, admin_session, admin_client, station):
        """`admin_session` comes first: `admin_client` logs in on setup."""
        self.client = admin_client
        self.station = station

    def test_change_page_shows_where_the_balance_is_held_success(
        self, station_factory, station_branch_factory
    ):
        self.station.balance = Decimal("1000.00")
        self.station.save(update_fields=["balance"])
        first = station_branch_factory(balance=Decimal("50.00"))
        second = station_branch_factory(balance=Decimal("50.00"))
        station_branch_factory(station=station_factory(), balance=Decimal("900.00"))

        response = self.client.get(change_url(self.station.id))

        assert response.status_code == 200
        assert response.context["balance_details"] == {
            "own_balance": Decimal("1000.00"),
            "branches_count": 2,
            "branches_balance": Decimal("100.00"),
            "total_balance": Decimal("1100.00"),
            "branches": [
                {"id": first.id, "name": first.name, "balance": Decimal("50.00")},
                {"id": second.id, "name": second.name, "balance": Decimal("50.00")},
            ],
        }
        html = response.content.decode()
        assert "1,100.00" in html
        assert "Cars balance" not in html
        assert reverse("admin:stations_stationbranch_change", args=[first.id]) in html

    def test_station_without_branches_shows_its_own_balance_success(
        self, station_factory
    ):
        station = station_factory(balance=Decimal("75.00"))

        response = self.client.get(change_url(station.id))

        details = response.context["balance_details"]
        assert details["total_balance"] == Decimal("75.00")
        assert "Balance by branch" not in response.content.decode()

    def test_add_page_has_no_balance_details_success(self):
        response = self.client.get(reverse("admin:stations_station_add"))

        assert response.status_code == 200
        assert 'id="balance-details"' not in response.content.decode()
