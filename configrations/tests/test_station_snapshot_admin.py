from decimal import Decimal

import pytest
from django.contrib import admin
from django.urls import reverse

from apps.companies.tests.helpers import set_balance
from configrations.models import StationSnapshot
from configrations.station_snapshots import (
    station_snapshot_figures,
    take_station_snapshot,
)

pytestmark = pytest.mark.django_db


def snapshot_changelist_url():
    return reverse("admin:configrations_stationsnapshot_changelist")


def snapshot_add_url():
    return reverse("admin:configrations_stationsnapshot_add")


def snapshot_change_url(snapshot):
    return reverse("admin:configrations_stationsnapshot_change", args=[snapshot.pk])


def snapshot_with_difference(station, difference):
    snapshot = take_station_snapshot(station)
    StationSnapshot.objects.filter(pk=snapshot.pk).update(
        difference=Decimal(difference)
    )
    return snapshot


class TestStationSnapshotAdmin:
    @pytest.fixture(autouse=True)
    def setup(self, rf, admin_user, station, other_station):
        self.rf = rf
        self.user = admin_user
        self.model_admin = admin.site._registry[StationSnapshot]
        self.short = snapshot_with_difference(station, "-500.00")
        self.even = snapshot_with_difference(station, "0.00")
        self.over = snapshot_with_difference(other_station, "250.00")

    def listed(self, params):
        request = self.rf.get(snapshot_changelist_url(), params)
        request.user = self.user
        return set(self.model_admin.get_changelist_instance(request).queryset)

    def test_snapshots_can_be_added_but_never_changed_success(self):
        request = self.rf.get(snapshot_changelist_url())
        request.user = self.user

        assert self.model_admin.has_view_permission(request, self.short)
        assert self.model_admin.has_add_permission(request)
        assert not self.model_admin.has_change_permission(request, self.short)
        assert not self.model_admin.has_delete_permission(request, self.short)

    def test_changelist_page_lists_snapshots_success(
        self, admin_session, client, station
    ):
        client.force_login(self.user)

        response = client.get(snapshot_changelist_url())

        assert response.status_code == 200
        assert station.name in response.content.decode()
        assert 'name="difference_min"' in response.content.decode()

    def test_difference_between_bounds_success(self):
        listed = self.listed({"difference_min": "-500", "difference_max": "0"})

        assert listed == {self.short, self.even}

    def test_search_by_station_name_success(self, other_station):
        assert self.listed({"q": other_station.name}) == {self.over}


class TestAddStationSnapshotFromAdmin:
    """The add form takes only a station; the figures come from its live data."""

    @pytest.fixture(autouse=True)
    def setup(self, admin_session, client, admin_user, station, branch):
        self.client = client
        self.station = station
        self.branch = branch
        client.force_login(admin_user)

    def test_add_form_asks_only_for_the_station_success(self):
        response = self.client.get(snapshot_add_url())

        html = response.content.decode()
        assert response.status_code == 200
        assert 'name="station"' in html
        assert 'name="difference"' not in html

    def test_add_stores_the_station_live_figures_success(self):
        set_balance(self.station, "100.00")
        set_balance(self.branch, "200.00")
        expected = station_snapshot_figures(self.station)

        response = self.client.post(snapshot_add_url(), {"station": self.station.pk})

        assert response.status_code == 302
        snapshot = StationSnapshot.objects.get()
        assert snapshot.station == self.station
        assert snapshot.total_balance == Decimal("300.00")
        stored = {field: getattr(snapshot, field) for field in expected}
        assert stored == expected

    def test_add_subtracts_the_previous_snapshots_success(self):
        set_balance(self.station, "100.00")
        self.client.post(snapshot_add_url(), {"station": self.station.pk})

        response = self.client.post(snapshot_add_url(), {"station": self.station.pk})

        assert response.status_code == 302
        first, second = StationSnapshot.objects.order_by("id")
        assert first.difference == Decimal("-100.00")
        assert second.difference == Decimal("0.00")

    def test_add_without_station_fail(self):
        response = self.client.post(snapshot_add_url(), {})

        assert response.status_code == 200
        assert not StationSnapshot.objects.exists()

    def test_changing_snapshot_fail(self):
        snapshot = snapshot_with_difference(self.station, "-500.00")

        response = self.client.post(
            snapshot_change_url(snapshot),
            {"station": self.station.pk, "difference": "0.00"},
        )

        assert response.status_code == 403
        snapshot.refresh_from_db()
        assert snapshot.difference == Decimal("-500.00")
