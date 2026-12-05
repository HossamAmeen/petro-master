from decimal import Decimal

import pytest
from rest_framework import status

from apps.accounting.models import KhaznaTransaction

from .helpers import COMPANY_AND_STATION_USERS, DASHBOARD_USERS, transaction_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestKhaznaTransactionUpdate:
    """The base endpoint is read-only: a transaction is approved or changed
    through the company and station endpoints, which guard the status and
    move the balance."""

    @pytest.fixture(autouse=True)
    def setup(self, khazna_transaction_factory):
        self.tx = khazna_transaction_factory(
            amount=Decimal("500.00"),
            status=KhaznaTransaction.TransactionStatus.PENDING,
        )
        self.url = transaction_detail_url(self.tx.id)
        self.payload = {
            "amount": "1.00",
            "status": KhaznaTransaction.TransactionStatus.APPROVED,
            "created_by": self.tx.created_by_id,
        }

    def assert_unchanged(self):
        self.tx.refresh_from_db()
        assert self.tx.amount == Decimal("500.00")
        assert self.tx.status == KhaznaTransaction.TransactionStatus.PENDING

    @pytest.mark.parametrize("method", ["patch", "put"])
    def test_update_unauthenticated_fail(self, api_client, method):
        response = getattr(api_client, method)(self.url, self.payload, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        self.assert_unchanged()

    @pytest.mark.parametrize("method", ["patch", "put"])
    @pytest.mark.parametrize("user", DASHBOARD_USERS)
    def test_update_dashboard_user_not_allowed_fail(self, role_client, user, method):
        client = role_client(user)

        response = getattr(client, method)(self.url, self.payload, format="json")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        self.assert_unchanged()

    @pytest.mark.parametrize("method", ["patch", "put"])
    @pytest.mark.parametrize("user", COMPANY_AND_STATION_USERS)
    def test_update_company_or_station_user_fail(self, role_client, user, method):
        client = role_client(user)

        response = getattr(client, method)(self.url, self.payload, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        self.assert_unchanged()
