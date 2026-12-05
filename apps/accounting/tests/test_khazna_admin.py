"""
The khazna admins book money, so a save that happens twice credits a company
twice, and neither admin lets the record be edited or deleted afterwards. These
tests drive the real admin views through the test client, because what is being
checked is exactly what the view does with a second POST.
"""

import re
import uuid
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.shared.mixins.single_submit import DUPLICATE_SUBMIT_ERROR, TOKEN_FIELD

pytestmark = pytest.mark.django_db

TOKEN_INPUT = re.compile(r'name="submit_token"\s+value="([0-9a-f]{32})"')


def add_url(model):
    opts = model._meta
    return reverse(f"admin:{opts.app_label}_{opts.model_name}_add")


def rendered_token(response):
    match = TOKEN_INPUT.search(response.content.decode())
    assert match, "the add form did not render a submit token"
    return match.group(1)


def non_field_errors(response):
    return list(response.context["adminform"].form.non_field_errors())


def stored_balance(instance):
    return type(instance).objects.values_list("balance", flat=True).get(pk=instance.pk)


@pytest.fixture(autouse=True)
def clear_submit_tokens():
    """Spent tokens live in the cache, which outlives a single test."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def admin_browser(client, admin_user):
    client.force_login(admin_user)
    return client


class TestCompanyKhaznaTransactionAdminSave:
    @pytest.fixture(autouse=True)
    def setup(self, admin_browser, company, company_branch):
        self.client = admin_browser
        self.company = company
        self.branch = company_branch
        self.url = add_url(CompanyKhaznaTransaction)

    def payload(self, token="", **overrides):
        data = {
            "is_incoming": "false",
            "amount": "500.00",
            "status": CompanyKhaznaTransaction.TransactionStatus.APPROVED,
            "description": "شحن رصيد الفرع",
            "method": CompanyKhaznaTransaction.TransactionMethod.CASH,
            "approved_at_0": "",
            "approved_at_1": "",
            "company": self.company.id,
            "company_branch": self.branch.id,
            "_save": "Save",
        }
        if token is not None:
            data[TOKEN_FIELD] = token
        data.update(overrides)
        return data

    def save(self, token="", **overrides):
        return self.client.post(self.url, self.payload(token, **overrides))

    # --- the form carries a token -------------------------------------------

    def test_add_form_renders_a_token_success(self):
        response = self.client.get(self.url)

        assert response.status_code == 200
        assert rendered_token(response)

    def test_each_rendering_gets_its_own_token_success(self):
        first = rendered_token(self.client.get(self.url))
        second = rendered_token(self.client.get(self.url))

        assert first != second

    # --- one save per rendered form -----------------------------------------

    def test_one_save_books_one_transaction_and_moves_the_balance_once_success(self):
        response = self.save(uuid.uuid4().hex)

        assert response.status_code == 302
        assert CompanyKhaznaTransaction.objects.count() == 1
        assert stored_balance(self.branch) == Decimal("500.00")

    def test_the_same_form_sent_twice_saves_once_fail(self):
        token = uuid.uuid4().hex

        first = self.save(token)
        second = self.save(token)

        assert first.status_code == 302
        # the replay comes back as a form error, not a second transaction
        assert second.status_code == 200
        assert DUPLICATE_SUBMIT_ERROR in non_field_errors(second)
        assert CompanyKhaznaTransaction.objects.count() == 1
        assert stored_balance(self.branch) == Decimal("500.00")

    def test_a_rejected_replay_keeps_its_token_fail(self):
        """
        Re-rendering with a fresh token would let the operator through on the
        very next click with the save that was just turned away.
        """
        token = uuid.uuid4().hex
        self.save(token)

        second = self.save(token)

        assert rendered_token(second) == token

    def test_two_separately_loaded_forms_both_save_success(self):
        """A second deliberate transaction is typed into a second page load."""
        first = self.save(uuid.uuid4().hex)
        second = self.save(uuid.uuid4().hex)

        assert first.status_code == 302
        assert second.status_code == 302
        assert CompanyKhaznaTransaction.objects.count() == 2
        assert stored_balance(self.branch) == Decimal("1000.00")

    def test_the_guard_is_per_model_success(self, station, branch):
        """A company token must not spend a station one, or the reverse."""
        token = uuid.uuid4().hex
        self.save(token)

        station_response = self.client.post(
            add_url(StationKhaznaTransaction),
            {
                "is_incoming": "false",
                "amount": "70.00",
                "status": StationKhaznaTransaction.TransactionStatus.PENDING,
                "description": "محطة",
                "method": StationKhaznaTransaction.TransactionMethod.CASH,
                "approved_at_0": "",
                "approved_at_1": "",
                "station": station.id,
                "station_branch": branch.id,
                TOKEN_FIELD: token,
                "_save": "Save",
            },
        )

        assert station_response.status_code == 302
        assert StationKhaznaTransaction.objects.count() == 1

    # --- a token is only spent on a save that happened ----------------------

    def test_a_form_fixed_after_an_error_saves_with_the_same_token_success(
        self, other_company_branch
    ):
        """
        The first attempt never booked anything, so the operator who corrects
        it and saves again must not be told it is a duplicate.
        """
        token = uuid.uuid4().hex

        rejected = self.save(token, company_branch=other_company_branch.id)
        accepted = self.save(token)

        assert rejected.status_code == 200
        assert CompanyKhaznaTransaction.objects.count() == 1
        assert accepted.status_code == 302
        assert stored_balance(self.branch) == Decimal("500.00")

    # --- degrading, rather than blocking the finance desk -------------------

    def test_a_post_without_a_token_still_saves_success(self):
        """A page cached from before this guard existed has no token to send."""
        response = self.save(token=None)

        assert response.status_code == 302
        assert CompanyKhaznaTransaction.objects.count() == 1

    @pytest.mark.parametrize("token", ["", "not-a-token", "zz" * 16, "a" * 200])
    def test_an_unusable_token_is_ignored_success(self, token):
        response = self.save(token)

        assert response.status_code == 302
        assert CompanyKhaznaTransaction.objects.count() == 1

    def test_a_broken_cache_lets_the_save_through_success(self):
        """
        A duplicate can be reversed; a finance desk that cannot save anything
        cannot. So losing the cache fails open.
        """
        with patch(
            "apps.shared.mixins.single_submit.cache.add",
            side_effect=RuntimeError("redis is down"),
        ):
            first = self.save(uuid.uuid4().hex)
            second = self.save(uuid.uuid4().hex)

        assert first.status_code == 302
        assert second.status_code == 302
        assert CompanyKhaznaTransaction.objects.count() == 2

    # --- the guard does not change what a single save does ------------------

    def test_a_pending_save_does_not_move_any_balance_success(self):
        response = self.save(
            uuid.uuid4().hex,
            status=CompanyKhaznaTransaction.TransactionStatus.PENDING,
        )

        assert response.status_code == 302
        assert stored_balance(self.branch) == Decimal("0.00")
        assert stored_balance(self.company) == Decimal("0.00")

    def test_a_save_without_a_branch_moves_the_company_balance_success(self):
        response = self.save(uuid.uuid4().hex, company_branch="")

        assert response.status_code == 302
        assert stored_balance(self.company) == Decimal("500.00")
        assert stored_balance(self.branch) == Decimal("0.00")

    def test_an_incoming_save_takes_money_off_the_branch_success(self):
        response = self.save(uuid.uuid4().hex, is_incoming="true")

        assert response.status_code == 302
        assert stored_balance(self.branch) == Decimal("-500.00")

    def test_a_branch_of_another_company_is_refused_fail(self, other_company_branch):
        response = self.save(uuid.uuid4().hex, company_branch=other_company_branch.id)

        assert response.status_code == 200
        assert not CompanyKhaznaTransaction.objects.exists()
        assert stored_balance(self.branch) == Decimal("0.00")

    def test_add_form_preselects_no_direction_success(self):
        response = self.client.get(self.url)

        html = response.content.decode()
        assert '<option value="unknown" selected>---------</option>' in html
        assert '<option value="true">' in html
        assert '<option value="false">' in html

    @pytest.mark.parametrize("direction", ["", "unknown", None])
    def test_a_save_without_a_direction_is_refused_fail(self, direction):
        data = self.payload(uuid.uuid4().hex, is_incoming=direction)
        if direction is None:
            data.pop("is_incoming")

        response = self.client.post(self.url, data)

        assert response.status_code == 200
        assert "is_incoming" in response.context["adminform"].form.errors
        assert not CompanyKhaznaTransaction.objects.exists()
        assert stored_balance(self.branch) == Decimal("0.00")

    @pytest.mark.parametrize("stored, shown", [(True, "true"), (False, "false")])
    def test_editing_shows_the_stored_direction_success(
        self, company_transaction_factory, stored, shown
    ):
        transaction = company_transaction_factory(
            status=CompanyKhaznaTransaction.TransactionStatus.PENDING,
            is_incoming=stored,
        )
        url = reverse(
            "admin:accounting_companykhaznatransaction_change", args=[transaction.pk]
        )

        response = self.client.get(url)

        assert f'<option value="{shown}" selected>' in response.content.decode()

    def test_an_approved_transaction_shows_its_direction_read_only_success(
        self, company_transaction_factory
    ):
        transaction = company_transaction_factory(is_incoming=True)
        url = reverse(
            "admin:accounting_companykhaznatransaction_change", args=[transaction.pk]
        )

        response = self.client.get(url)

        assert response.status_code == 200
        assert 'name="is_incoming"' not in response.content.decode()

    def test_editing_a_pending_transaction_is_not_guarded_success(
        self, company_transaction_factory
    ):
        """
        The token only guards additions. An edit form reopened to make a second
        correction has to stay usable.
        """
        transaction = company_transaction_factory(
            status=CompanyKhaznaTransaction.TransactionStatus.PENDING,
            amount=Decimal("10.00"),
            is_incoming=False,
        )
        url = reverse(
            "admin:accounting_companykhaznatransaction_change", args=[transaction.pk]
        )
        token = uuid.uuid4().hex
        data = self.payload(
            token, status=CompanyKhaznaTransaction.TransactionStatus.PENDING
        )

        first = self.client.post(url, data)
        second = self.client.post(url, data)

        assert first.status_code == 302
        assert second.status_code == 302


class TestStationKhaznaTransactionAdminSave:
    @pytest.fixture(autouse=True)
    def setup(self, admin_browser, station, branch):
        self.client = admin_browser
        self.station = station
        self.branch = branch
        self.url = add_url(StationKhaznaTransaction)

    def save(self, token="", **overrides):
        data = {
            "is_incoming": "false",
            "amount": "300.00",
            "status": StationKhaznaTransaction.TransactionStatus.APPROVED,
            "description": "شحن رصيد المحطة",
            "method": StationKhaznaTransaction.TransactionMethod.CASH,
            "approved_at_0": "",
            "approved_at_1": "",
            "station": self.station.id,
            "station_branch": self.branch.id,
            "_save": "Save",
        }
        if token is not None:
            data[TOKEN_FIELD] = token
        data.update(overrides)
        return self.client.post(self.url, data)

    def test_add_form_renders_a_token_success(self):
        response = self.client.get(self.url)

        assert response.status_code == 200
        assert rendered_token(response)

    def test_one_save_books_one_transaction_and_moves_the_balance_once_success(self):
        response = self.save(uuid.uuid4().hex)

        assert response.status_code == 302
        assert StationKhaznaTransaction.objects.count() == 1
        assert stored_balance(self.branch) == Decimal("300.00")

    def test_the_same_form_sent_twice_saves_once_fail(self):
        token = uuid.uuid4().hex

        first = self.save(token)
        second = self.save(token)

        assert first.status_code == 302
        assert second.status_code == 200
        assert DUPLICATE_SUBMIT_ERROR in non_field_errors(second)
        assert StationKhaznaTransaction.objects.count() == 1
        assert stored_balance(self.branch) == Decimal("300.00")

    def test_two_separately_loaded_forms_both_save_success(self):
        first = self.save(uuid.uuid4().hex)
        second = self.save(uuid.uuid4().hex)

        assert first.status_code == 302
        assert second.status_code == 302
        assert StationKhaznaTransaction.objects.count() == 2
        assert stored_balance(self.branch) == Decimal("600.00")

    def test_a_save_without_a_direction_is_refused_fail(self):
        response = self.save(uuid.uuid4().hex, is_incoming="unknown")

        assert response.status_code == 200
        assert "is_incoming" in response.context["adminform"].form.errors
        assert not StationKhaznaTransaction.objects.exists()
        assert stored_balance(self.branch) == Decimal("0.00")

    def test_an_incoming_save_takes_money_off_the_branch_success(self):
        response = self.save(uuid.uuid4().hex, is_incoming="true")

        assert response.status_code == 302
        assert StationKhaznaTransaction.objects.get().is_incoming is True
        assert stored_balance(self.branch) == Decimal("-300.00")
