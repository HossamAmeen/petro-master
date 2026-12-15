from decimal import Decimal

import pytest
from django.contrib import admin
from django.contrib.admin.templatetags.admin_list import admin_list_filter
from django.urls import reverse

from apps.companies.tests.helpers import set_balance
from configrations.admin import DifferenceRangeFilter
from configrations.company_snapshots import (
    company_snapshot_figures,
    take_company_snapshot,
)
from configrations.models import CompanySnapshot

pytestmark = pytest.mark.django_db


def snapshot_changelist_url():
    return reverse("admin:configrations_companysnapshot_changelist")


def snapshot_add_url():
    return reverse("admin:configrations_companysnapshot_add")


def snapshot_change_url(snapshot):
    return reverse("admin:configrations_companysnapshot_change", args=[snapshot.pk])


def snapshot_with_difference(company, difference):
    snapshot = take_company_snapshot(company)
    CompanySnapshot.objects.filter(pk=snapshot.pk).update(
        difference=Decimal(difference)
    )
    return snapshot


class TestCompanySnapshotAdmin:
    """
    Filters are checked through `get_changelist_instance`, which applies every
    list filter exactly as the changelist view does, without rendering the page.
    """

    @pytest.fixture(autouse=True)
    def setup(self, rf, admin_user, company, other_company):
        self.rf = rf
        self.user = admin_user
        self.model_admin = admin.site._registry[CompanySnapshot]
        self.short = snapshot_with_difference(company, "-500.00")
        self.even = snapshot_with_difference(company, "0.00")
        self.over = snapshot_with_difference(other_company, "250.00")

    def changelist(self, params):
        request = self.rf.get(snapshot_changelist_url(), params)
        request.user = self.user
        return self.model_admin.get_changelist_instance(request)

    def listed(self, params):
        return set(self.changelist(params).queryset)

    def test_snapshots_can_be_added_but_never_changed_success(self):
        request = self.rf.get(snapshot_changelist_url())
        request.user = self.user

        assert self.model_admin.has_view_permission(request, self.short)
        assert self.model_admin.has_add_permission(request)
        assert not self.model_admin.has_change_permission(request, self.short)
        assert not self.model_admin.has_delete_permission(request, self.short)

    def test_changelist_page_lists_snapshots_success(
        self, admin_session, client, company
    ):
        client.force_login(self.user)

        response = client.get(snapshot_changelist_url())

        assert response.status_code == 200
        assert company.name in response.content.decode()
        assert 'name="difference_min"' in response.content.decode()

    def test_without_bounds_lists_every_snapshot_success(self):
        assert self.listed({}) == {self.short, self.even, self.over}

    def test_minimum_is_inclusive_success(self):
        assert self.listed({"difference_min": "0"}) == {self.even, self.over}

    def test_maximum_is_inclusive_success(self):
        assert self.listed({"difference_max": "0.00"}) == {self.short, self.even}

    def test_difference_between_bounds_success(self):
        listed = self.listed({"difference_min": "-500", "difference_max": "-0.01"})

        assert listed == {self.short}

    @pytest.mark.parametrize("bound", ["abc", "nan", "inf"])
    def test_unusable_bound_is_ignored_success(self, bound):
        listed = self.listed({"difference_min": bound, "difference_max": "0"})

        assert listed == {self.short, self.even}

    def test_filter_renders_the_submitted_bounds_success(self):
        changelist = self.changelist(
            {"difference_min": "-100", "difference_max": "50.5"}
        )
        spec = next(
            spec
            for spec in changelist.filter_specs
            if isinstance(spec, DifferenceRangeFilter)
        )

        html = admin_list_filter(changelist, spec)

        assert 'name="difference_min"' in html
        assert 'value="-100"' in html
        assert 'name="difference_max"' in html
        assert 'value="50.5"' in html

    def test_search_by_company_name_success(self, other_company):
        assert self.listed({"q": other_company.name}) == {self.over}


class TestAddCompanySnapshotFromAdmin:
    """The add form takes only a company; the figures come from its live data."""

    @pytest.fixture(autouse=True)
    def setup(self, admin_session, client, admin_user, company, company_branch):
        self.client = client
        self.company = company
        self.branch = company_branch
        client.force_login(admin_user)

    def test_add_form_asks_only_for_the_company_success(self):
        response = self.client.get(snapshot_add_url())

        html = response.content.decode()
        assert response.status_code == 200
        assert 'name="company"' in html
        assert 'name="difference"' not in html
        assert 'name="total_balance"' not in html

    def test_add_stores_the_company_live_figures_success(self, car_factory):
        set_balance(self.company, "100.00")
        set_balance(self.branch, "200.00")
        car_factory(balance=Decimal("50.00"))

        expected = company_snapshot_figures(self.company)

        response = self.client.post(snapshot_add_url(), {"company": self.company.pk})

        assert response.status_code == 302
        snapshot = CompanySnapshot.objects.get()
        assert snapshot.company == self.company
        assert snapshot.company_balance == Decimal("100.00")
        assert snapshot.branches_balance == Decimal("200.00")
        assert snapshot.cars_balance == Decimal("50.00")
        assert snapshot.total_balance == Decimal("350.00")
        stored = {field: getattr(snapshot, field) for field in expected}
        assert stored == expected

    def test_add_subtracts_the_previous_snapshots_success(self):
        set_balance(self.company, "100.00")
        self.client.post(snapshot_add_url(), {"company": self.company.pk})

        response = self.client.post(snapshot_add_url(), {"company": self.company.pk})

        assert response.status_code == 302
        first, second = CompanySnapshot.objects.order_by("id")
        assert first.difference == Decimal("-100.00")
        assert second.difference == Decimal("0.00")

    def test_add_without_company_fail(self):
        response = self.client.post(snapshot_add_url(), {})

        assert response.status_code == 200
        assert not CompanySnapshot.objects.exists()

    def test_add_with_unknown_company_fail(self):
        response = self.client.post(snapshot_add_url(), {"company": 999999})

        assert response.status_code == 200
        assert not CompanySnapshot.objects.exists()

    def test_snapshot_page_shows_every_figure_read_only_success(self):
        snapshot = snapshot_with_difference(self.company, "-500.00")

        response = self.client.get(snapshot_change_url(snapshot))

        html = response.content.decode()
        assert response.status_code == 200
        assert "-500.00" in html
        assert 'name="difference"' not in html

    def test_changing_snapshot_fail(self):
        snapshot = snapshot_with_difference(self.company, "-500.00")

        response = self.client.post(
            snapshot_change_url(snapshot),
            {"company": self.company.pk, "difference": "0.00"},
        )

        assert response.status_code == 403
        snapshot.refresh_from_db()
        assert snapshot.difference == Decimal("-500.00")
