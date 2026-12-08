from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from rest_framework import status

from apps.companies.tests.helpers import set_balance
from configrations.company_snapshots import take_company_snapshot
from configrations.models import CompanySnapshot

pytestmark = [pytest.mark.api, pytest.mark.django_db]

DAY = date(2026, 3, 10)


def snapshots_url(**params):
    url = reverse("company-snapshots")
    return f"{url}?{urlencode(params)}" if params else url


def taken_on(snapshot, day):
    """Move a snapshot to Cairo noon of ``day`` so date filters are stable."""
    moment = datetime.combine(day, time(12), tzinfo=ZoneInfo("Africa/Cairo"))
    CompanySnapshot.objects.filter(pk=snapshot.pk).update(created=moment)


def listed_ids(response):
    return [row["id"] for row in response.json()["results"]]


class TestCompanySnapshotList:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, admin_user, company, other_company):
        self.client = auth_client(admin_user)
        self.company = company
        self.other_company = other_company
        self.older = take_company_snapshot(company)
        self.newer = take_company_snapshot(other_company)
        taken_on(self.older, DAY - timedelta(days=1))
        taken_on(self.newer, DAY)

    def test_without_authentication_fail(self, api_client):
        response = api_client.get(snapshots_url())

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize("user_fixture", ["company_owner", "station_owner"])
    def test_non_dashboard_roles_fail(self, role_client, user_fixture):
        response = role_client(user_fixture).get(snapshots_url())

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.parametrize(
        "user_fixture", ["admin_user", "finance_user", "customer_support_user"]
    )
    def test_dashboard_roles_success(self, role_client, user_fixture):
        response = role_client(user_fixture).get(snapshots_url())

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["count"] == 2

    def test_list_returns_the_stored_figures_success(self):
        set_balance(self.company, "75.50")
        snapshot = take_company_snapshot(self.company)

        response = self.client.get(snapshots_url(company=self.company.id))

        assert response.status_code == status.HTTP_200_OK
        row = response.json()["results"][0]
        created = row.pop("created")
        assert datetime.fromisoformat(created) == snapshot.created
        assert row == {
            "id": snapshot.id,
            "company": {"id": self.company.id, "name": self.company.name},
            "branches_count": 0,
            "cars_count": 0,
            "company_balance": "75.50",
            "branches_balance": "0.00",
            "cars_balance": "0.00",
            "total_balance": "75.50",
            "net_transactions": "0.00",
            "total_company_cost": "0.00",
            "cash_requests_cost": "0.00",
            "difference": "-75.50",
        }

    def test_newest_snapshot_first_success(self):
        response = self.client.get(snapshots_url())

        assert listed_ids(response) == [self.newer.id, self.older.id]

    def test_filter_by_company_success(self):
        response = self.client.get(snapshots_url(company=self.company.id))

        assert listed_ids(response) == [self.older.id]

    def test_search_by_company_name_success(self):
        response = self.client.get(snapshots_url(search=self.other_company.name))

        assert listed_ids(response) == [self.newer.id]

    def test_filter_by_date_range_success(self):
        only_older = self.client.get(
            snapshots_url(date_to=(DAY - timedelta(days=1)).isoformat())
        )
        only_newer = self.client.get(snapshots_url(date_from=DAY.isoformat()))

        assert listed_ids(only_older) == [self.older.id]
        assert listed_ids(only_newer) == [self.newer.id]

    def test_is_paginated_success(self):
        response = self.client.get(snapshots_url(limit=1))

        body = response.json()
        assert body["count"] == 2
        assert listed_ids(response) == [self.newer.id]
        assert body["next"]

    def test_post_not_allowed_fail(self):
        response = self.client.post(snapshots_url(), {"company": self.company.id})

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert CompanySnapshot.objects.count() == 2
