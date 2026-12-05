import pytest
from rest_framework import status

from apps.accounting.models import KhaznaTransaction

from .helpers import COMPANY_AND_STATION_USERS, DASHBOARD_USERS, transaction_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestKhaznaTransactionDestroy:
    """The base endpoint is read-only, so nobody deletes a transaction
    through it."""

    @pytest.fixture(autouse=True)
    def setup(self, khazna_transaction_factory):
        self.tx = khazna_transaction_factory()
        self.url = transaction_detail_url(self.tx.id)

    def test_destroy_unauthenticated_fail(self, api_client):
        response = api_client.delete(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert KhaznaTransaction.objects.filter(id=self.tx.id).exists()

    @pytest.mark.parametrize("user", DASHBOARD_USERS)
    def test_destroy_dashboard_user_not_allowed_fail(self, role_client, user):
        response = role_client(user).delete(self.url)

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert KhaznaTransaction.objects.filter(id=self.tx.id).exists()

    @pytest.mark.parametrize("user", COMPANY_AND_STATION_USERS)
    def test_destroy_company_or_station_user_fail(self, role_client, user):
        response = role_client(user).delete(self.url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert KhaznaTransaction.objects.filter(id=self.tx.id).exists()
