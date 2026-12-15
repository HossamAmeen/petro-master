"""The lock helpers only make sense inside a transaction; that they really
block a concurrent request is covered by tests/race on PostgreSQL."""

import pytest
from django.db import transaction

from apps.companies.locks import lock_car_for_spending
from apps.companies.models.company_models import Company
from apps.shared.locks import lock_rows, locked_status

pytestmark = pytest.mark.django_db


# A plain django_db test runs inside a transaction; these need to run outside.
@pytest.mark.django_db(transaction=True)
def test_lock_rows_outside_a_transaction_fail(company):
    with pytest.raises(transaction.TransactionManagementError):
        lock_rows(Company, company.pk)


@pytest.mark.django_db(transaction=True)
def test_locked_status_outside_a_transaction_fail(company_transaction_factory):
    pending = company_transaction_factory(status="pending")

    with pytest.raises(transaction.TransactionManagementError):
        locked_status(pending)


def test_locked_status_reads_the_stored_status_success(company_transaction_factory):
    pending = company_transaction_factory(status="pending")
    pending.status = "approved"  # changed in memory only

    with transaction.atomic():
        assert locked_status(pending) == "pending"


def test_lock_rows_ignores_missing_keys_success(company):
    with transaction.atomic():
        lock_rows(Company, None, company.pk, company.pk)


def test_lock_car_returns_the_stored_car_success(company_car):
    type(company_car).objects.filter(pk=company_car.pk).update(last_meter=777)

    with transaction.atomic():
        car = lock_car_for_spending(company_car.pk)

    assert car.last_meter == 777
    assert car.branch.company_id == company_car.branch.company_id
